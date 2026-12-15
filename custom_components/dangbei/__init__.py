"""The DangbeiLink integration."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import DangbeiClient
from .const import (
    CONF_DEVICE_ID,
    CONF_FROM_ID,
    CONF_MSG_TYPE,
    CONF_POWER_OFF_CONFIRM,
    CONF_POWER_OFF_CONFIRM_DELAY,
    CONF_STATUS_POLL_INTERVAL,
    CONF_TO_ID,
    CONF_WOL_ACTION_START,
    CONF_WOL_ACTION_STOP,
    CONF_WOL_BROADCAST_DURATION,
    CONF_WOL_ESPHOME_DEVICE,
    CONF_WOL_MAC_ARG,
    DEFAULT_FROM_ID,
    DEFAULT_MSG_TYPE,
    DEFAULT_PORT,
    DEFAULT_POWER_OFF_CONFIRM,
    DEFAULT_POWER_OFF_CONFIRM_DELAY,
    DEFAULT_STATUS_POLL_INTERVAL,
    DEFAULT_TO_ID,
    DEFAULT_WOL_ACTION_START,
    DEFAULT_WOL_ACTION_STOP,
    DEFAULT_WOL_BROADCAST_DURATION,
    DEFAULT_WOL_MAC_ARG,
    DOMAIN,
    PLATFORMS,
)
from .coordinators import EspHomeOnlineCoordinator, ProjectorPowerCoordinator
from .wake import EspHomeWakeController

_LOGGER = logging.getLogger(__name__)

ENTRY_VERSION = 4
# Legacy keys from the old HTTP-based ESP32 wake firmware that must be dropped
# when an entry is migrated to the ESPHome-based wake backend.
LEGACY_WOL_KEYS = ("wol_host", "wol_port", "wol_token", "wol_id")


@dataclass
class DangbeiRuntimeData:
    """Holds per-entry runtime objects."""

    client: DangbeiClient
    wake_controller: EspHomeWakeController | None
    projector_coordinator: ProjectorPowerCoordinator
    esphome_coordinator: EspHomeOnlineCoordinator | None


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries to the current schema.

    Version 3 used a standalone HTTP-based ESP32 wake firmware. Version 4
    replaces it with an ESPHome-driven BLE broadcast, so the legacy WOL fields
    are dropped; the user then selects an ESPHome device in the options flow.
    """
    if entry.version >= ENTRY_VERSION:
        return True

    old_version = entry.version
    new_data = {
        key: value
        for key, value in entry.data.items()
        if key not in LEGACY_WOL_KEYS
    }
    new_options = {
        key: value
        for key, value in entry.options.items()
        if key not in LEGACY_WOL_KEYS
    }
    hass.config_entries.async_update_entry(
        entry, data=new_data, options=new_options, version=ENTRY_VERSION
    )
    _LOGGER.info(
        "Migrated Dangbei config entry %s from version %s to %s "
        "(removed legacy HTTP-ESP32 wake fields)",
        entry.entry_id,
        old_version,
        ENTRY_VERSION,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up DangbeiLink from a config entry."""
    if entry.version < ENTRY_VERSION:
        _LOGGER.warning(
            "Dangbei config entry version %s is outdated (need %s). "
            "Please delete and re-add the integration.",
            entry.version,
            ENTRY_VERSION,
        )
        return False

    data = {**entry.data, **entry.options}
    session = async_get_clientsession(hass)

    client = DangbeiClient(
        session=session,
        host=data[CONF_HOST],
        port=data.get(CONF_PORT, DEFAULT_PORT),
        device_id=data[CONF_DEVICE_ID],
        to_id=data.get(CONF_TO_ID, DEFAULT_TO_ID),
        from_id=data.get(CONF_FROM_ID, DEFAULT_FROM_ID),
        msg_type=data.get(CONF_MSG_TYPE, DEFAULT_MSG_TYPE),
        power_off_confirm=data.get(CONF_POWER_OFF_CONFIRM, DEFAULT_POWER_OFF_CONFIRM),
        power_off_confirm_delay=data.get(
            CONF_POWER_OFF_CONFIRM_DELAY, DEFAULT_POWER_OFF_CONFIRM_DELAY
        ),
    )

    wake_controller: EspHomeWakeController | None = None
    if data.get(CONF_WOL_ESPHOME_DEVICE):
        wake_controller = EspHomeWakeController(
            hass=hass,
            device_id=data[CONF_WOL_ESPHOME_DEVICE],
            start_action=data.get(CONF_WOL_ACTION_START, DEFAULT_WOL_ACTION_START),
            stop_action=data.get(CONF_WOL_ACTION_STOP, DEFAULT_WOL_ACTION_STOP),
            mac_arg=data.get(CONF_WOL_MAC_ARG, DEFAULT_WOL_MAC_ARG),
            broadcast_duration=float(
                data.get(CONF_WOL_BROADCAST_DURATION, DEFAULT_WOL_BROADCAST_DURATION)
            ),
        )

    try:
        await client.async_connect()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug(
            "Dangbei WebSocket not reachable at %s on setup (%s); "
            "projector is probably off. Will retry on demand.",
            client.url,
            err,
        )

    poll_interval = int(
        data.get(CONF_STATUS_POLL_INTERVAL, DEFAULT_STATUS_POLL_INTERVAL)
    )
    projector_coordinator = ProjectorPowerCoordinator(
        hass, entry, client, poll_interval
    )
    await projector_coordinator.async_config_entry_first_refresh()

    esphome_coordinator: EspHomeOnlineCoordinator | None = None
    if wake_controller is not None:
        esphome_coordinator = EspHomeOnlineCoordinator(
            hass, entry, wake_controller, poll_interval
        )
        await esphome_coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = DangbeiRuntimeData(
        client=client,
        wake_controller=wake_controller,
        projector_coordinator=projector_coordinator,
        esphome_coordinator=esphome_coordinator,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        runtime: DangbeiRuntimeData = hass.data[DOMAIN].pop(entry.entry_id)
        await runtime.projector_coordinator.async_shutdown()
        if runtime.wake_controller is not None:
            await runtime.wake_controller.async_shutdown()
        await runtime.client.async_close()
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload entry on options change."""
    await hass.config_entries.async_reload(entry.entry_id)
