"""WebSocket client for the Dangbei projector."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import aiohttp

from .const import (
    CMD_OK,
    CMD_POWER_OFF,
    CMD_SCREENSHOT,
    COMMAND_FROM,
    COMMANDS,
    CommandSpec,
)

_LOGGER = logging.getLogger(__name__)

RECONNECT_BACKOFF_INITIAL = 1.0
RECONNECT_BACKOFF_MAX = 30.0
CONNECT_TIMEOUT = 5.0
SEND_TIMEOUT = 5.0
SCREENSHOT_TIMEOUT = 15.0

DISCOVER_TIMEOUT = 5.0


class CannotConnect(Exception):
    """Raised when the projector WebSocket is unreachable."""


class CannotDiscover(Exception):
    """Raised when the 112 handshake fails."""


async def discover_device(
    session: aiohttp.ClientSession, host: str, port: int = 6689
) -> dict[str, Any]:
    """Connect to the projector and discover device info via the 112 handshake.

    Returns a dict with keys: device_id, bluetooth_mac, device_name,
    device_model, host_name, mac, wifi_mac, rom_version, sn.
    Raises CannotDiscover on failure.
    """
    url = f"ws://{host}:{port}"
    try:
        ws = await asyncio.wait_for(
            session.ws_connect(url, heartbeat=None),
            timeout=DISCOVER_TIMEOUT,
        )
    except (TimeoutError, aiohttp.ClientError, OSError) as err:
        raise CannotDiscover(f"Cannot connect to {url}: {err}") from err

    try:
        # The projector requires the full wrapped envelope format
        handshake = {
            "sn": "",
            "data": {
                "command": {
                    "value": "112",
                    "params": "",
                    "command": "Tool",
                    "from": 900,
                },
                "toDeviceId": "",
            },
            "toId": "",
            "fromId": "",
            "type": "",
        }
        await asyncio.wait_for(ws.send_json(handshake), timeout=SEND_TIMEOUT)

        msg = await asyncio.wait_for(ws.receive(), timeout=DISCOVER_TIMEOUT)
        if msg.type == aiohttp.WSMsgType.TEXT:
            try:
                data = json.loads(msg.data)
            except ValueError as err:
                raise CannotDiscover(
                    f"Invalid JSON in 112 response: {err}"
                ) from err
        elif msg.type == aiohttp.WSMsgType.ERROR:
            raise CannotDiscover(f"WebSocket error during handshake: {ws.exception()}")
        else:
            raise CannotDiscover(f"Unexpected message type: {msg.type}")
    finally:
        try:
            await ws.close()
        except Exception:
            _LOGGER.debug("Ignoring error while closing discovery websocket", exc_info=True)

    # Response structure: {"data": {"deviceInfo": {HardDeviceModel fields}}}
    # or sometimes {"sn":"","data":{"deviceInfo":{...}},"type":...}
    device_info = None
    if isinstance(data, dict):
        inner = data.get("data", data)
        if isinstance(inner, dict):
            device_info = inner.get("deviceInfo") or inner.get("device_info")

    if not device_info or not isinstance(device_info, dict):
        raise CannotDiscover(
            f"No deviceInfo in 112 response: {json.dumps(data)[:200]}"
        )

    device_id = str(
        device_info.get("deviceId") or device_info.get("device_id") or ""
    ).strip()
    if not device_id:
        raise CannotDiscover("112 response missing deviceId")

    return {
        "device_id": device_id,
        "bluetooth_mac": str(device_info.get("bluetoothMac") or "").strip(),
        "device_name": str(device_info.get("deviceName") or "").strip(),
        "device_model": str(device_info.get("deviceModel") or "").strip(),
        "host_name": str(device_info.get("hostName") or "").strip(),
        "mac": str(device_info.get("mac") or "").strip(),
        "wifi_mac": str(device_info.get("wifiMac") or "").strip(),
        "rom_version": str(device_info.get("romVersion") or "").strip(),
        "sn": str(device_info.get("sn") or "").strip(),
    }


class DangbeiClient:
    """Maintain a WebSocket connection to the projector and send remote commands."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        device_id: str,
        to_id: str,
        from_id: str,
        msg_type: str,
        power_off_confirm: bool,
        power_off_confirm_delay: float,
    ) -> None:
        self._session = session
        self._host = host
        self._port = port
        self._device_id = device_id
        self._to_id = to_id
        self._from_id = from_id
        self._msg_type = msg_type
        self._power_off_confirm = power_off_confirm
        self._power_off_confirm_delay = power_off_confirm_delay

        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._send_lock = asyncio.Lock()
        self._connect_lock = asyncio.Lock()
        self._closed = False

    @property
    def url(self) -> str:
        return f"ws://{self._host}:{self._port}"

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    async def async_connect(self) -> None:
        """Open the WebSocket. Raises aiohttp/asyncio errors on failure."""
        async with self._connect_lock:
            if self.connected:
                return
            _LOGGER.debug("Connecting to Dangbei WebSocket at %s", self.url)
            self._ws = await asyncio.wait_for(
                self._session.ws_connect(self.url, heartbeat=30),
                timeout=CONNECT_TIMEOUT,
            )
            _LOGGER.info("Connected to Dangbei projector at %s", self.url)

    async def async_close(self) -> None:
        """Close the WebSocket permanently."""
        self._closed = True
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        self._ws = None

    async def async_disconnect(self) -> None:
        """Close the active WebSocket while allowing a later reconnect."""
        async with self._send_lock:
            await self._reset_connection()

    def _build_payload(self, spec: CommandSpec) -> dict[str, Any]:
        return {
            "sn": "",
            "data": {
                "command": {
                    "value": spec.value,
                    "params": spec.params,
                    "command": spec.command_type,
                    "from": COMMAND_FROM,
                },
                "toDeviceId": self._device_id,
            },
            "toId": self._to_id,
            "fromId": self._from_id,
            "type": self._msg_type,
        }

    async def _ensure_connected(self) -> None:
        if self.connected:
            return
        backoff = RECONNECT_BACKOFF_INITIAL
        attempt = 0
        while not self.connected and not self._closed:
            attempt += 1
            try:
                await self.async_connect()
                return
            except (TimeoutError, aiohttp.ClientError, OSError) as err:
                if attempt >= 3:
                    raise
                _LOGGER.warning(
                    "Reconnect attempt %s to %s failed: %s; retrying in %.1fs",
                    attempt,
                    self.url,
                    err,
                    backoff,
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, RECONNECT_BACKOFF_MAX)

    async def _send_spec(self, spec: CommandSpec) -> None:
        async with self._send_lock:
            await self._async_send_spec_locked(spec)

    async def _async_send_spec_locked(self, spec: CommandSpec) -> None:
        """Send a command while holding ``_send_lock``."""
        await self._ensure_connected()
        assert self._ws is not None
        payload = self._build_payload(spec)
        try:
            await asyncio.wait_for(self._ws.send_json(payload), timeout=SEND_TIMEOUT)
        except (TimeoutError, aiohttp.ClientError, ConnectionResetError) as err:
            _LOGGER.warning("Send failed (%s); reconnecting and retrying once", err)
            await self._reset_connection()
            await self._ensure_connected()
            assert self._ws is not None
            await asyncio.wait_for(self._ws.send_json(payload), timeout=SEND_TIMEOUT)
        _LOGGER.debug(
            "Sent command value=%s type=%s payload=%s",
            spec.value,
            spec.command_type,
            json.dumps(payload),
        )

    async def _reset_connection(self) -> None:
        if self._ws is not None and not self._ws.closed:
            try:
                await self._ws.close()
            except Exception:
                _LOGGER.debug("Ignoring error while resetting websocket", exc_info=True)
        self._ws = None

    async def async_send_command(self, command: str) -> None:
        """Send a named command (e.g. "up", "ok", "power_off")."""
        spec = COMMANDS.get(command)
        if spec is None:
            raise ValueError(f"Unknown Dangbei command: {command}")

        # A screenshot command always returns a URL. Consume it here too when
        # called from the button/remote platform, otherwise it would remain in
        # the shared WebSocket receive queue and could be mistaken for a later
        # Camera request.
        if command == CMD_SCREENSHOT:
            await self.async_screenshot_url()
            return

        await self._send_spec(spec)

        if command == CMD_POWER_OFF and self._power_off_confirm:
            await asyncio.sleep(self._power_off_confirm_delay)
            await self._send_spec(COMMANDS[CMD_OK])

    async def async_screenshot_url(self) -> str:
        """Request a screenshot and return the temporary JPEG URL.

        The projector returns a short-lived HTTP URL in the WebSocket response.
        The WebSocket receive is kept under the send lock so another command
        cannot consume this response.
        """
        async with self._send_lock:
            await self._async_send_spec_locked(COMMANDS[CMD_SCREENSHOT])
            assert self._ws is not None

            loop = asyncio.get_running_loop()
            deadline = loop.time() + SCREENSHOT_TIMEOUT
            screenshot_url: str | None = None

            while (remaining := deadline - loop.time()) > 0:
                message = await asyncio.wait_for(
                    self._ws.receive(), timeout=remaining
                )
                if message.type == aiohttp.WSMsgType.TEXT:
                    try:
                        response = json.loads(message.data)
                    except ValueError:
                        _LOGGER.debug("Ignoring non-JSON screenshot response")
                        continue

                    data = response.get("data") if isinstance(response, dict) else None
                    screenshot = data.get("screenshot") if isinstance(data, dict) else None
                    url = screenshot.get("url") if isinstance(screenshot, dict) else None
                    if isinstance(url, str) and url.startswith(("http://", "https://")):
                        screenshot_url = url
                        break
                    continue

                if message.type == aiohttp.WSMsgType.ERROR:
                    raise CannotConnect(
                        f"WebSocket error while waiting for screenshot: "
                        f"{self._ws.exception()}"
                    )
                if message.type in {
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.CLOSE,
                }:
                    raise CannotConnect("WebSocket closed while waiting for screenshot")

            if screenshot_url is None:
                raise TimeoutError("Timed out waiting for projector screenshot URL")

        return screenshot_url

    async def async_screenshot(self) -> bytes:
        """Request a screenshot and return its JPEG bytes."""
        screenshot_url = await self.async_screenshot_url()
        timeout = aiohttp.ClientTimeout(total=SCREENSHOT_TIMEOUT)
        async with self._session.get(screenshot_url, timeout=timeout) as response:
            response.raise_for_status()
            return await response.read()

    async def async_test_connection(self) -> None:
        """Used by the config flow to verify the WebSocket is reachable."""
        ws = await asyncio.wait_for(
            self._session.ws_connect(self.url, heartbeat=None),
            timeout=CONNECT_TIMEOUT,
        )
        await ws.close()

    async def async_probe_alive(self, timeout: float = 2.0) -> bool:
        """Return True if the projector's WebSocket port accepts connections.

        The projector only listens on port 6689 when powered on, so a successful
        handshake is treated as "projector is on".
        """
        try:
            ws = await asyncio.wait_for(
                self._session.ws_connect(self.url, heartbeat=None),
                timeout=timeout,
            )
        except (TimeoutError, aiohttp.ClientError, OSError):
            return False
        try:
            await ws.close()
        except Exception:
            _LOGGER.debug("Ignoring error while closing probe websocket", exc_info=True)
        return True
