"""Screenshot camera for Dangbei projectors."""
from __future__ import annotations

import logging

import aiohttp
from homeassistant.components.camera import Camera
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DangbeiRuntimeData
from .client import CannotConnect, DangbeiClient
from .const import DOMAIN
from .coordinators import ProjectorPowerCoordinator
from .device_info import projector_device_info

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the projector screenshot camera."""
    runtime: DangbeiRuntimeData = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            DangbeiScreenshotCamera(
                entry, runtime.client, runtime.projector_coordinator
            )
        ]
    )


class DangbeiScreenshotCamera(Camera):
    """Expose an on-demand projector screenshot as a Camera entity."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "screenshot"
    _attr_icon = "mdi:monitor-screenshot"
    _attr_content_type = "image/jpeg"

    def __init__(
        self,
        entry: ConfigEntry,
        client: DangbeiClient,
        power_coordinator: ProjectorPowerCoordinator,
    ) -> None:
        """Initialize the screenshot camera."""
        super().__init__()
        self._client = client
        self._power_coordinator = power_coordinator
        self._attr_unique_id = f"{entry.entry_id}_screenshot"
        self._attr_device_info = projector_device_info(entry)

    @property
    def available(self) -> bool:
        """Only expose the Camera when the projector is on or still connected."""
        return self._power_coordinator.effective_state or self._client.connected

    async def async_added_to_hass(self) -> None:
        """Subscribe to projector power updates after the Camera is added."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._power_coordinator.async_add_listener(
                self._handle_power_update
            )
        )

    @callback
    def _handle_power_update(self) -> None:
        """Publish availability changes as soon as the power state refreshes."""
        self.async_write_ha_state()

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a newly requested projector screenshot."""
        del width, height
        if not self._power_coordinator.effective_state:
            # The coordinator may still hold its initial/stale "off" value
            # after HA starts. Refresh before deciding not to request an image;
            # otherwise HA would never try the Camera while the projector is on.
            await self._power_coordinator.async_request_refresh()
            if (
                not self._power_coordinator.effective_state
                and not self._client.connected
            ):
                return None
        try:
            return await self._client.async_screenshot()
        except (TimeoutError, CannotConnect, aiohttp.ClientError, OSError) as err:
            _LOGGER.warning("Unable to retrieve projector screenshot: %s", err)
            return None
