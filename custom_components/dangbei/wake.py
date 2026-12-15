"""BLE wake-up driven by an ESPHome node's user-defined API actions.

The ESPHome integration exposes every ``api: actions`` entry as a Home Assistant
service named ``esphome.<node_name>_<action>`` (``-`` in the node name is
replaced with ``_``). This module resolves that service name from a selected
ESPHome device and calls it to start / stop the BLE manufacturer-data broadcast
that wakes a Dangbei projector.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import (
    DEFAULT_WOL_ACTION_START,
    DEFAULT_WOL_ACTION_STOP,
    DEFAULT_WOL_BROADCAST_DURATION,
    DEFAULT_WOL_MAC_ARG,
)

_LOGGER = logging.getLogger(__name__)

ESPHOME_DOMAIN = "esphome"
# The esphome integration persists the original node name under this key in
# entry.data (see homeassistant.components.esphome.config_flow).
CONF_ESPHOME_DEVICE_NAME = "device_name"


class EspHomeWakeError(Exception):
    """Raised when the ESPHome wake action cannot be invoked."""


def resolve_esphome_service_name(
    hass: HomeAssistant, device_id: str, action: str
) -> str:
    """Return the HA service name for an ESPHome user-defined ``action``.

    Looks up the device registry entry for ``device_id``, finds its ESPHome
    config entry, and derives the registered service name from the persisted
    node name.
    """
    device_registry = dr.async_get(hass)
    device_entry = device_registry.async_get(device_id)
    if device_entry is None:
        raise EspHomeWakeError(
            f"Configured ESPHome device {device_id!r} was not found"
        )

    node_name: str | None = None
    for entry_id in device_entry.config_entries:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != ESPHOME_DOMAIN:
            continue
        if entry.data.get(CONF_ESPHOME_DEVICE_NAME):
            node_name = entry.data[CONF_ESPHOME_DEVICE_NAME]
            break
        runtime_data = getattr(entry, "runtime_data", None)
        device_info = getattr(runtime_data, "device_info", None)
        if device_info is not None and getattr(device_info, "name", None):
            node_name = device_info.name
            break

    if not node_name:
        node_name = device_entry.name or device_entry.name_by_user
    if not node_name:
        raise EspHomeWakeError(
            f"Could not determine the ESPHome node name for device {device_id!r}"
        )

    slug = node_name.replace("-", "_")
    return f"{slug}_{action}"


class EspHomeWakeController:
    """Start/stop BLE advertising on an ESPHome node via its HA API services."""

    def __init__(
        self,
        hass: HomeAssistant,
        device_id: str,
        start_action: str = DEFAULT_WOL_ACTION_START,
        stop_action: str = DEFAULT_WOL_ACTION_STOP,
        mac_arg: str = DEFAULT_WOL_MAC_ARG,
        broadcast_duration: float = DEFAULT_WOL_BROADCAST_DURATION,
    ) -> None:
        self._hass = hass
        self._device_id = device_id
        self._start_action = start_action
        self._stop_action = stop_action
        self._mac_arg = mac_arg
        self._broadcast_duration = broadcast_duration
        self._stop_task: asyncio.Task | None = None

    @property
    def configured(self) -> bool:
        """Whether an ESPHome wake device has been selected."""
        return bool(self._device_id)

    @property
    def device_id(self) -> str:
        return self._device_id

    def is_online(self) -> bool:
        """Return True when the ESPHome node is connected and its action is registered."""
        try:
            service_name = resolve_esphome_service_name(
                self._hass, self._device_id, self._start_action
            )
        except EspHomeWakeError:
            return False
        return self._hass.services.has_service(ESPHOME_DOMAIN, service_name)

    async def _call_action(
        self, action: str, service_data: Mapping[str, Any]
    ) -> None:
        service_name = resolve_esphome_service_name(
            self._hass, self._device_id, action
        )
        if not self._hass.services.has_service(ESPHOME_DOMAIN, service_name):
            raise EspHomeWakeError(
                f"ESPHome service esphome.{service_name} is not registered; "
                "the node is offline or the action is not defined"
            )
        _LOGGER.debug("Calling esphome.%s with %s", service_name, dict(service_data))
        await self._hass.services.async_call(
            ESPHOME_DOMAIN, service_name, dict(service_data), blocking=True
        )

    async def async_wakeup(self, mac: str) -> None:
        """Start the BLE broadcast and schedule an automatic stop.

        The broadcast is left running for ``broadcast_duration`` seconds (long
        enough for the projector to react), then the stop action is invoked so
        the node returns to its normal bluetooth_proxy behaviour.
        """
        if not self._device_id:
            raise EspHomeWakeError("No ESPHome wake device is configured")
        if not mac:
            raise EspHomeWakeError(
                "Projector MAC is missing; set it in the integration options"
            )

        if self._stop_task is not None and not self._stop_task.done():
            self._stop_task.cancel()

        await self._call_action(self._start_action, {self._mac_arg: mac})
        self._stop_task = self._hass.async_create_task(
            self._async_stop_after(self._broadcast_duration)
        )

    async def _async_stop_after(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        try:
            await self._call_action(self._stop_action, {})
        except EspHomeWakeError as err:
            _LOGGER.debug("Could not stop ESPHome advertising: %s", err)

    async def async_shutdown(self) -> None:
        """Cancel any pending auto-stop task; does not stop an active broadcast."""
        if self._stop_task is not None and not self._stop_task.done():
            self._stop_task.cancel()
            try:
                await self._stop_task
            except (asyncio.CancelledError, EspHomeWakeError):
                pass
        self._stop_task = None
