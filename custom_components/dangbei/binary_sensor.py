"""Binary sensors for projector and ESPHome wake-node availability."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DangbeiRuntimeData
from .const import DOMAIN
from .device_info import projector_device_info


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up connectivity sensors for the projector and optional ESPHome node."""
    runtime: DangbeiRuntimeData = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = [DangbeiOnlineSensor(entry, runtime)]

    if runtime.esphome_coordinator is not None:
        entities.append(DangbeiEspHomeOnlineSensor(entry, runtime))

    async_add_entities(entities)


class DangbeiOnlineSensor(CoordinatorEntity[bool], BinarySensorEntity):
    """True when the projector WebSocket port accepts connections."""

    _attr_has_entity_name = True
    _attr_translation_key = "online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, entry: ConfigEntry, runtime: DangbeiRuntimeData) -> None:
        super().__init__(runtime.projector_coordinator)
        self._projector_coordinator = runtime.projector_coordinator
        self._attr_unique_id = f"{entry.entry_id}_online"
        self._attr_device_info = projector_device_info(entry)

    @property
    def is_on(self) -> bool:
        """Reflect the last probed projector state."""
        return self._projector_coordinator.actual_state


class DangbeiEspHomeOnlineSensor(CoordinatorEntity[bool], BinarySensorEntity):
    """True when the configured ESPHome wake node is connected to HA."""

    _attr_has_entity_name = True
    _attr_translation_key = "esphome_online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, entry: ConfigEntry, runtime: DangbeiRuntimeData) -> None:
        assert runtime.esphome_coordinator is not None
        super().__init__(runtime.esphome_coordinator)
        self._esphome_coordinator = runtime.esphome_coordinator
        self._attr_unique_id = f"{entry.entry_id}_esphome_online"
        self._attr_device_info = projector_device_info(entry)

    @property
    def is_on(self) -> bool:
        """Reflect whether the ESPHome wake service is registered."""
        return bool(self._esphome_coordinator.data)
