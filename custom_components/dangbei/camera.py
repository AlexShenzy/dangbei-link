"""Screenshot camera for Dangbei projectors."""
from __future__ import annotations

import asyncio
import logging

import aiohttp
from homeassistant.components.camera import Camera
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DangbeiRuntimeData
from .client import CannotConnect, DangbeiClient
from .const import DOMAIN
from .device_info import projector_device_info

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the projector screenshot camera."""
    runtime: DangbeiRuntimeData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DangbeiScreenshotCamera(entry, runtime.client)])


class DangbeiScreenshotCamera(Camera):
    """Expose an on-demand projector screenshot as a Camera entity."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "screenshot"
    _attr_icon = "mdi:monitor-screenshot"
    _attr_content_type = "image/jpeg"

    def __init__(self, entry: ConfigEntry, client: DangbeiClient) -> None:
        """Initialize the screenshot camera."""
        super().__init__()
        self._client = client
        self._attr_unique_id = f"{entry.entry_id}_screenshot"
        self._attr_device_info = projector_device_info(entry)

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a newly requested projector screenshot."""
        del width, height
        try:
            return await self._client.async_screenshot()
        except (
            CannotConnect,
            aiohttp.ClientError,
            asyncio.TimeoutError,
            OSError,
        ) as err:
            _LOGGER.warning("Unable to retrieve projector screenshot: %s", err)
            return None
