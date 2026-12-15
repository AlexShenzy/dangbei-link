"""Config flow for the DangbeiLink integration."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from zeroconf import ServiceStateChange

from homeassistant.components import zeroconf
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import CannotDiscover, discover_device
from .const import (
    CONF_BLUETOOTH_MAC,
    CONF_DEVICE_ID,
    CONF_DEVICE_MODEL,
    CONF_DEVICE_NAME,
    CONF_FROM_ID,
    CONF_HOST_NAME,
    CONF_MAC,
    CONF_MSG_TYPE,
    CONF_POWER_OFF_CONFIRM,
    CONF_POWER_OFF_CONFIRM_DELAY,
    CONF_ROM_VERSION,
    CONF_SN,
    CONF_STATUS_POLL_INTERVAL,
    CONF_TO_ID,
    CONF_WIFI_MAC,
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
    MAX_STATUS_POLL_INTERVAL,
    MAX_WOL_BROADCAST_DURATION,
    MIN_STATUS_POLL_INTERVAL,
    MIN_WOL_BROADCAST_DURATION,
)

_LOGGER = logging.getLogger(__name__)


class DangbeiConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup via UI."""

    VERSION = 4

    def __init__(self) -> None:
        self._discovered_info: dict[str, Any] | None = None
        self._discovered_projector: dict[str, Any] | None = None
        self._discovered_projectors: list[dict[str, Any]] = []

    async def _scan_projectors(self) -> list[dict[str, Any]]:
        """Actively scan the LAN for projectors via mDNS (_db_controller._tcp)."""
        import socket as _socket
        from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

        results: dict[str, dict[str, Any]] = {}
        pending: set[asyncio.Task] = set()
        aiozc = await zeroconf.async_get_async_instance(self.hass)

        async def _handle_service(service_type: str, name: str) -> None:
            info = AsyncServiceInfo(service_type, name)
            if not await info.async_request(aiozc.zeroconf, 3000):
                _LOGGER.debug("mDNS: no info returned for %s", name)
                return

            props: dict[str, str] = {}
            for key, val in (info.properties or {}).items():
                k = key.decode("utf-8", errors="ignore") if isinstance(key, bytes) else str(key)
                v = val.decode("utf-8", errors="ignore") if isinstance(val, bytes) else str(val)
                props[k] = v

            device_id = props.get("deviceId") or props.get("dId") or ""
            if not device_id:
                return

            host = ""
            if info.server:
                host = info.server.rstrip(".")
            if not host and info.addresses:
                for addr in info.addresses:
                    if len(addr) == 4:
                        host = _socket.inet_ntoa(addr)
                        break

            port = info.port or DEFAULT_PORT
            model = props.get("deviceModel") or props.get("dModel") or ""
            dev_name = props.get("deviceName") or props.get("dName") or ""

            if device_id not in results:
                results[device_id] = {
                    "device_id": device_id,
                    "host": host,
                    "port": port,
                    "model": model,
                    "name": dev_name,
                }
                _LOGGER.warning(
                    "mDNS scan found projector %s (%s) at %s:%s",
                    dev_name, model, host, port,
                )

        # Signal.fire() is synchronous — handler must be a plain function.
        # Schedule async work via ensure_future so it runs on the event loop.
        def on_service_change(
            zeroconf: Any,  # noqa: ARG001
            service_type: str,
            name: str,
            state_change: ServiceStateChange,
        ) -> None:
            if state_change not in (ServiceStateChange.Added, ServiceStateChange.Updated):
                return
            task = asyncio.ensure_future(_handle_service(service_type, name))
            pending.add(task)
            task.add_done_callback(pending.discard)

        _LOGGER.warning("mDNS scan: starting scan for _db_controller._tcp")
        browser = AsyncServiceBrowser(
            aiozc.zeroconf,
            "_db_controller._tcp.local.",
            handlers=[on_service_change],
        )
        try:
            await asyncio.sleep(4)
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        finally:
            await browser.async_cancel()

        _LOGGER.warning("mDNS scan: finished, found %d projector(s)", len(results))
        return list(results.values())

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        # Scan for projectors on first show
        if not self._discovered_projectors and user_input is None:
            self._discovered_projectors = await self._scan_projectors()

        if user_input is not None:
            selected = user_input.get("projector_select", "manual")
            port = user_input.get(CONF_PORT, DEFAULT_PORT)

            if selected != "manual":
                # User selected a discovered projector
                proj = next(
                    (p for p in self._discovered_projectors if p["device_id"] == selected),
                    None,
                )
                if proj:
                    host = proj["host"]
                    port = proj["port"]
                else:
                    errors["base"] = "cannot_connect"
            else:
                host = user_input.get(CONF_HOST, "").strip()
                if not host:
                    errors["base"] = "host_required"

            if not errors:
                try:
                    info = await discover_device(
                        async_get_clientsession(self.hass), host, port
                    )
                except CannotDiscover as err:
                    _LOGGER.info("Dangbei 112 discovery failed for %s:%s: %s", host, port, err)
                    errors["base"] = "cannot_connect"
                except Exception as err:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error during Dangbei discovery")
                    errors["base"] = "cannot_connect"

            if not errors:
                device_id = info.get("device_id", "")
                if device_id:
                    await self.async_set_unique_id(device_id)
                    self._abort_if_unique_id_configured()

                info["_host"] = host
                info["_port"] = port
                self._discovered_info = info
                self.context["title_placeholders"] = {
                    "device_name": info.get("device_name") or host,
                    "device_model": info.get("device_model") or "",
                }
                return await self.async_step_confirm()

        # Build select options
        options: dict[str, str] = {}
        for proj in self._discovered_projectors:
            label = f"{proj['host']} - {proj['model'] or proj['name'] or proj['device_id'][:8]}"
            options[proj["device_id"]] = label
        options["manual"] = "Manual input (type IP below)"

        previous = user_input or {}
        schema: dict[Any, Any] = {
            vol.Required(
                "projector_select",
                default=previous.get("projector_select", "manual"),
            ): vol.In(options),
            vol.Optional(
                CONF_HOST,
                default=previous.get(CONF_HOST, ""),
            ): str,
            vol.Optional(
                CONF_PORT,
                default=previous.get(CONF_PORT, DEFAULT_PORT),
            ): int,
        }

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show discovered device info and ask for confirmation."""
        if user_input is not None:
            return await self.async_step_setup()

        info = self._discovered_info or {}
        desc = (
            f"**{info.get('device_name', '')}** ({info.get('device_model', '')})\n"
            f"- Device ID: `{info.get('device_id', '')}`\n"
            f"- MAC: `{info.get('mac', '')}`\n"
            f"- ROM: `{info.get('rom_version', '')}`"
        )
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"info": desc},
        )

    async def async_step_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Optional ESPHome wake configuration before entry creation."""
        errors: dict[str, str] = {}

        if user_input is not None:
            power_off_confirm = user_input.get(
                CONF_POWER_OFF_CONFIRM, DEFAULT_POWER_OFF_CONFIRM
            )
            power_off_confirm_delay = user_input.get(
                CONF_POWER_OFF_CONFIRM_DELAY, DEFAULT_POWER_OFF_CONFIRM_DELAY
            )

            info = self._discovered_info or {}
            data: dict[str, Any] = {
                CONF_HOST: info.get("_host", ""),
                CONF_PORT: info.get("_port", DEFAULT_PORT),
                CONF_DEVICE_ID: info["device_id"],
                CONF_MAC: (user_input.get(CONF_MAC) or "").strip() or info.get("mac", ""),
                CONF_DEVICE_NAME: info.get("device_name", ""),
                CONF_DEVICE_MODEL: info.get("device_model", ""),
                CONF_HOST_NAME: info.get("host_name", ""),
                CONF_BLUETOOTH_MAC: info.get("bluetooth_mac", ""),
                CONF_WIFI_MAC: info.get("wifi_mac", ""),
                CONF_ROM_VERSION: info.get("rom_version", ""),
                CONF_SN: info.get("sn", ""),
                CONF_TO_ID: DEFAULT_TO_ID,
                CONF_FROM_ID: DEFAULT_FROM_ID,
                CONF_MSG_TYPE: DEFAULT_MSG_TYPE,
                CONF_POWER_OFF_CONFIRM: power_off_confirm,
                CONF_POWER_OFF_CONFIRM_DELAY: power_off_confirm_delay,
            }

            esphome_device = user_input.get(CONF_WOL_ESPHOME_DEVICE)
            if esphome_device:
                data[CONF_WOL_ESPHOME_DEVICE] = esphome_device
                data[CONF_WOL_ACTION_START] = user_input.get(
                    CONF_WOL_ACTION_START, DEFAULT_WOL_ACTION_START
                )
                data[CONF_WOL_ACTION_STOP] = user_input.get(
                    CONF_WOL_ACTION_STOP, DEFAULT_WOL_ACTION_STOP
                )
                data[CONF_WOL_MAC_ARG] = user_input.get(
                    CONF_WOL_MAC_ARG, DEFAULT_WOL_MAC_ARG
                )
                data[CONF_WOL_BROADCAST_DURATION] = user_input.get(
                    CONF_WOL_BROADCAST_DURATION, DEFAULT_WOL_BROADCAST_DURATION
                )

            if not errors:
                return self.async_create_entry(
                    title=f"Dangbei ({data[CONF_HOST]})",
                    data=data,
                )

        return self.async_show_form(
            step_id="setup",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_MAC,
                        default=(user_input or {}).get(CONF_MAC)
                        or (self._discovered_info or {}).get("mac", ""),
                    ): str,
                    vol.Optional(CONF_WOL_ESPHOME_DEVICE): selector.DeviceSelector(
                        {"integration": "esphome"}
                    ),
                    vol.Optional(
                        CONF_WOL_ACTION_START,
                        default=(user_input or {}).get(
                            CONF_WOL_ACTION_START, DEFAULT_WOL_ACTION_START
                        ),
                    ): str,
                    vol.Optional(
                        CONF_WOL_ACTION_STOP,
                        default=(user_input or {}).get(
                            CONF_WOL_ACTION_STOP, DEFAULT_WOL_ACTION_STOP
                        ),
                    ): str,
                    vol.Optional(
                        CONF_WOL_MAC_ARG,
                        default=(user_input or {}).get(
                            CONF_WOL_MAC_ARG, DEFAULT_WOL_MAC_ARG
                        ),
                    ): str,
                    vol.Optional(
                        CONF_WOL_BROADCAST_DURATION,
                        default=(user_input or {}).get(
                            CONF_WOL_BROADCAST_DURATION,
                            DEFAULT_WOL_BROADCAST_DURATION,
                        ),
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(
                            min=MIN_WOL_BROADCAST_DURATION,
                            max=MAX_WOL_BROADCAST_DURATION,
                        ),
                    ),
                    vol.Optional(
                        CONF_POWER_OFF_CONFIRM,
                        default=(
                            (user_input or {}).get(
                                CONF_POWER_OFF_CONFIRM, DEFAULT_POWER_OFF_CONFIRM
                            )
                        ),
                    ): bool,
                    vol.Optional(
                        CONF_POWER_OFF_CONFIRM_DELAY,
                        default=(
                            (user_input or {}).get(
                                CONF_POWER_OFF_CONFIRM_DELAY,
                                DEFAULT_POWER_OFF_CONFIRM_DELAY,
                            )
                        ),
                    ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=10.0)),
                }
            ),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: zeroconf.ZeroconfServiceInfo
    ) -> FlowResult:
        """Handle mDNS discovery for Dangbei projectors."""
        svc_type = (discovery_info.type or "").lower()
        if "_db_controller._tcp" in svc_type:
            return await self._async_zeroconf_projector(discovery_info)
        return self.async_abort(reason="not_dangbei_device")

    async def _async_zeroconf_projector(
        self, discovery_info: zeroconf.ZeroconfServiceInfo
    ) -> FlowResult:
        """Handle projector discovered via mDNS (_db_controller._tcp)."""
        host = discovery_info.host or ""
        port = discovery_info.port or DEFAULT_PORT
        properties = discovery_info.properties or {}

        device_id = (
            _decode_discovery_value(properties.get("dId"))
            or _decode_discovery_value(properties.get(b"dId"))
            or _decode_discovery_value(properties.get("deviceId"))
            or _decode_discovery_value(properties.get(b"deviceId"))
        )

        if not device_id:
            _LOGGER.debug("mDNS projector at %s:%s missing deviceId, ignoring", host, port)
            return self.async_abort(reason="incomplete_device_info")

        # Check if already configured
        existing = self._find_entry_by_device_id(device_id)
        if existing is not None:
            # Update host/port in case they changed
            updated_data = {**existing.data}
            updated_data[CONF_HOST] = host
            updated_data[CONF_PORT] = port
            self.hass.config_entries.async_update_entry(existing, data=updated_data)
            return self.async_abort(reason="already_configured")

        device_name = (
            _decode_discovery_value(properties.get("dName"))
            or _decode_discovery_value(properties.get(b"dName"))
            or _decode_discovery_value(properties.get("deviceName"))
            or _decode_discovery_value(properties.get(b"deviceName"))
            or host
        )
        device_model = (
            _decode_discovery_value(properties.get("dModel"))
            or _decode_discovery_value(properties.get(b"dModel"))
            or _decode_discovery_value(properties.get("deviceModel"))
            or _decode_discovery_value(properties.get(b"deviceModel"))
        )
        mac = (
            _decode_discovery_value(properties.get("mac"))
            or _decode_discovery_value(properties.get(b"mac"))
        )
        rom_version = (
            _decode_discovery_value(properties.get("romV"))
            or _decode_discovery_value(properties.get(b"romV"))
            or _decode_discovery_value(properties.get("romVersion"))
            or _decode_discovery_value(properties.get(b"romVersion"))
        )
        sn = (
            _decode_discovery_value(properties.get("sn"))
            or _decode_discovery_value(properties.get(b"sn"))
        )

        self._discovered_projector = {
            "_host": host,
            "_port": port,
            "device_id": device_id,
            "device_name": device_name,
            "device_model": device_model,
            "mac": mac,
            "rom_version": rom_version,
            "sn": sn,
        }

        _LOGGER.info(
            "Discovered Dangbei projector %s (%s) at %s:%s, deviceId=%s",
            device_name, device_model, host, port, device_id,
        )

        self.context["title_placeholders"] = {
            "device_name": device_name,
            "device_model": device_model,
            "host": host,
        }
        return await self.async_step_projector_confirm()

    async def async_step_projector_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm discovered projector, then run 112 handshake for full info."""
        if user_input is not None:
            info = self._discovered_projector or {}
            host = info.get("_host", "")
            port = info.get("_port", DEFAULT_PORT)

            # Run 112 handshake to get full device info (bluetoothMac, etc.)
            try:
                full_info = await discover_device(
                    async_get_clientsession(self.hass), host, port
                )
                # Merge: mDNS info as base, 112 handshake overrides/enriches
                info.update(full_info)
                info["_host"] = host
                info["_port"] = port
            except CannotDiscover as err:
                _LOGGER.warning(
                    "112 handshake failed after mDNS discovery for %s: %s", host, err
                )
                # Continue with mDNS-only info (no bluetoothMac)
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "Unexpected error during 112 handshake for %s", host
                )

            self._discovered_info = info
            device_id = info.get("device_id", "")
            if device_id:
                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured()
            return await self.async_step_setup()

        info = self._discovered_projector or {}
        desc = (
            f"**{info.get('device_name', '')}** ({info.get('device_model', '')})\n"
            f"- IP: `{info.get('_host', '')}:{info.get('_port', '')}`\n"
            f"- Device ID: `{info.get('device_id', '')}`\n"
            f"- MAC: `{info.get('mac', '')}`\n"
            f"- ROM: `{info.get('rom_version', '')}`"
        )
        return self.async_show_form(
            step_id="projector_confirm",
            data_schema=vol.Schema({}),
            description_placeholders={"info": desc},
        )

    def _find_entry_by_device_id(self, device_id: str) -> ConfigEntry | None:
        if not device_id:
            return None
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            data = {**entry.data, **entry.options}
            if data.get(CONF_DEVICE_ID) == device_id:
                return entry
        return None

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return DangbeiOptionsFlow()


class DangbeiOptionsFlow(OptionsFlow):
    """Allow editing runtime options after setup."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        defaults = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            power_off_confirm = user_input.get(
                CONF_POWER_OFF_CONFIRM, DEFAULT_POWER_OFF_CONFIRM
            )
            power_off_confirm_delay = user_input.get(
                CONF_POWER_OFF_CONFIRM_DELAY, DEFAULT_POWER_OFF_CONFIRM_DELAY
            )
            poll_interval = user_input.get(
                CONF_STATUS_POLL_INTERVAL, DEFAULT_STATUS_POLL_INTERVAL
            )

            # Advanced overrides
            to_id = (user_input.get(CONF_TO_ID) or "").strip() or DEFAULT_TO_ID
            from_id = (user_input.get(CONF_FROM_ID) or "").strip() or DEFAULT_FROM_ID
            msg_type = (user_input.get(CONF_MSG_TYPE) or "").strip() or DEFAULT_MSG_TYPE
            device_id_override = (user_input.get(CONF_DEVICE_ID) or "").strip()
            mac_override = (user_input.get(CONF_MAC) or "").strip()

            result_data: dict[str, Any] = {
                **self.config_entry.data,
                CONF_POWER_OFF_CONFIRM: power_off_confirm,
                CONF_POWER_OFF_CONFIRM_DELAY: power_off_confirm_delay,
                CONF_STATUS_POLL_INTERVAL: poll_interval,
                CONF_TO_ID: to_id,
                CONF_FROM_ID: from_id,
                CONF_MSG_TYPE: msg_type,
            }

            if device_id_override:
                result_data[CONF_DEVICE_ID] = device_id_override

            if mac_override:
                result_data[CONF_MAC] = mac_override

            esphome_device = user_input.get(CONF_WOL_ESPHOME_DEVICE)
            if esphome_device:
                result_data[CONF_WOL_ESPHOME_DEVICE] = esphome_device
                result_data[CONF_WOL_ACTION_START] = user_input.get(
                    CONF_WOL_ACTION_START, DEFAULT_WOL_ACTION_START
                )
                result_data[CONF_WOL_ACTION_STOP] = user_input.get(
                    CONF_WOL_ACTION_STOP, DEFAULT_WOL_ACTION_STOP
                )
                result_data[CONF_WOL_MAC_ARG] = user_input.get(
                    CONF_WOL_MAC_ARG, DEFAULT_WOL_MAC_ARG
                )
                result_data[CONF_WOL_BROADCAST_DURATION] = user_input.get(
                    CONF_WOL_BROADCAST_DURATION, DEFAULT_WOL_BROADCAST_DURATION
                )
            else:
                for key in (
                    CONF_WOL_ESPHOME_DEVICE,
                    CONF_WOL_ACTION_START,
                    CONF_WOL_ACTION_STOP,
                    CONF_WOL_MAC_ARG,
                    CONF_WOL_BROADCAST_DURATION,
                ):
                    result_data.pop(key, None)

            if not errors:
                return self.async_create_entry(title="", data=result_data)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_MAC,
                        default=defaults.get(CONF_MAC, ""),
                    ): str,
                    vol.Optional(
                        CONF_WOL_ESPHOME_DEVICE,
                        default=defaults.get(CONF_WOL_ESPHOME_DEVICE),
                    ): selector.DeviceSelector({"integration": "esphome"}),
                    vol.Optional(
                        CONF_WOL_ACTION_START,
                        default=defaults.get(
                            CONF_WOL_ACTION_START, DEFAULT_WOL_ACTION_START
                        ),
                    ): str,
                    vol.Optional(
                        CONF_WOL_ACTION_STOP,
                        default=defaults.get(
                            CONF_WOL_ACTION_STOP, DEFAULT_WOL_ACTION_STOP
                        ),
                    ): str,
                    vol.Optional(
                        CONF_WOL_MAC_ARG,
                        default=defaults.get(CONF_WOL_MAC_ARG, DEFAULT_WOL_MAC_ARG),
                    ): str,
                    vol.Optional(
                        CONF_WOL_BROADCAST_DURATION,
                        default=defaults.get(
                            CONF_WOL_BROADCAST_DURATION,
                            DEFAULT_WOL_BROADCAST_DURATION,
                        ),
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(
                            min=MIN_WOL_BROADCAST_DURATION,
                            max=MAX_WOL_BROADCAST_DURATION,
                        ),
                    ),
                    vol.Optional(
                        CONF_POWER_OFF_CONFIRM,
                        default=defaults.get(
                            CONF_POWER_OFF_CONFIRM, DEFAULT_POWER_OFF_CONFIRM
                        ),
                    ): bool,
                    vol.Optional(
                        CONF_POWER_OFF_CONFIRM_DELAY,
                        default=defaults.get(
                            CONF_POWER_OFF_CONFIRM_DELAY,
                            DEFAULT_POWER_OFF_CONFIRM_DELAY,
                        ),
                    ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=10.0)),
                    vol.Optional(
                        CONF_STATUS_POLL_INTERVAL,
                        default=defaults.get(
                            CONF_STATUS_POLL_INTERVAL, DEFAULT_STATUS_POLL_INTERVAL
                        ),
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(
                            min=MIN_STATUS_POLL_INTERVAL,
                            max=MAX_STATUS_POLL_INTERVAL,
                        ),
                    ),
                    vol.Optional(
                        CONF_DEVICE_ID,
                        default=defaults.get(CONF_DEVICE_ID, ""),
                    ): str,
                    vol.Optional(
                        CONF_TO_ID,
                        default=defaults.get(CONF_TO_ID, DEFAULT_TO_ID),
                    ): str,
                    vol.Optional(
                        CONF_FROM_ID,
                        default=defaults.get(CONF_FROM_ID, DEFAULT_FROM_ID),
                    ): str,
                    vol.Optional(
                        CONF_MSG_TYPE,
                        default=defaults.get(CONF_MSG_TYPE, DEFAULT_MSG_TYPE),
                    ): str,
                }
            ),
            errors=errors,
        )


def _decode_discovery_value(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="ignore").strip()
    if isinstance(value, str):
        return value.strip()
    return ""
