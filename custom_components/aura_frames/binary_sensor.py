"""Binary sensor platform for Aura Frames."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import AuraFramesConfigEntry
from .entity import AuraFrameEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuraFramesConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Aura frame binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities([AuraFrameOnlineSensor(coordinator)])


class AuraFrameOnlineSensor(AuraFrameEntity, BinarySensorEntity):
    """Binary sensor for frame online status.

    Diagnostic, like the Wi-Fi network: it tells about the connection, not
    about what the frame shows, so it lives on the device page rather than
    on the dashboard Home Assistant builds by itself. Automations can use it
    all the same.
    """

    _attr_translation_key = "online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        """Return True if the frame is online."""
        return self.coordinator.is_online()
