"""Sensor platform for Aura Frames."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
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
    """Set up Aura frame sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            AuraNumAssetsSensor(coordinator),
            AuraWifiSensor(coordinator),
        ]
    )


class AuraNumAssetsSensor(AuraFrameEntity, SensorEntity):
    """Sensor showing the number of photos on the frame."""

    _attr_translation_key = "num_assets"
    _attr_icon = "mdi:image-multiple"

    @property
    def native_value(self) -> int | None:
        """Return the number of assets."""
        value = self.coordinator.data.get("num_assets")
        return int(value) if value is not None else None


class AuraWifiSensor(AuraFrameEntity, SensorEntity):
    """Sensor showing the Wi-Fi network name.

    Diagnostic: it says something about the frame's connection, not about
    what it shows, so it belongs on the device page rather than on a
    dashboard Home Assistant builds by itself.
    """

    _attr_translation_key = "wifi_network"
    _attr_icon = "mdi:wifi"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        """Return the Wi-Fi network name."""
        return self.coordinator.data.get("wifi_network")
