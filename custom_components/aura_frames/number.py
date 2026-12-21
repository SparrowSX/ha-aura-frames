"""Number platform for Aura Frames."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SLIDESHOW_INTERVAL_MAX_MINUTES, SLIDESHOW_INTERVAL_MIN_MINUTES
from .coordinator import AuraFramesConfigEntry, slideshow_seconds
from .entity import AuraFrameEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AuraFramesConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Aura frame numbers."""
    coordinator = entry.runtime_data
    async_add_entities([AuraFrameSlideshowIntervalNumber(coordinator)])


class AuraFrameSlideshowIntervalNumber(AuraFrameEntity, NumberEntity):
    """How long the frame shows each photo before moving on, in minutes.

    The frame keeps this in seconds, as ``slideshow_interval``, and the Aura
    app writes it there. Minutes are what the setting is thought of in, so
    that is the unit here; a value the app set below a minute still shows,
    as a fraction.

    What is shown is what the frame reports, never what was last sent: a
    change made in the Aura app turns up here with the next poll.

    No entity category: the pace of the slideshow is something to look at
    and change day to day, like the photo buttons, so it stays on the
    dashboard Home Assistant builds by itself instead of being tucked away
    under the device's configuration.
    """

    _attr_translation_key = "slideshow_interval"
    _attr_icon = "mdi:timer-sync-outline"
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = SLIDESHOW_INTERVAL_MIN_MINUTES
    _attr_native_max_value = SLIDESHOW_INTERVAL_MAX_MINUTES
    _attr_native_step = 1
    # A slider from one minute to a day cannot be set to anything precise.
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self) -> float | None:
        """Return the frame's slideshow interval in minutes."""
        seconds = slideshow_seconds(self.coordinator.data or {})
        if seconds is None:
            return None
        minutes = seconds / 60
        return int(minutes) if minutes.is_integer() else round(minutes, 2)

    async def async_set_native_value(self, value: float) -> None:
        """Send the new interval to the frame, in seconds."""
        await self.coordinator.async_set_slideshow_interval(round(value * 60))
