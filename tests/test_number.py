"""Tests for the slideshow interval number."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.aura_frames.coordinator import AuraFramesCoordinator
from custom_components.aura_frames.const import (
    UPDATE_INTERVAL_FLOOR_SECONDS,
    UPDATE_INTERVAL_SECONDS,
)
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util


def number_entity_id(hass: HomeAssistant) -> str:
    """Return the entity id of the frame's slideshow interval."""
    entity_ids = hass.states.async_entity_ids("number")
    assert len(entity_ids) == 1
    return entity_ids[0]


async def set_interval(hass: HomeAssistant, minutes: float) -> None:
    """Set the interval the way a user or an automation would."""
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": number_entity_id(hass), "value": minutes},
        blocking=True,
    )
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("slideshow", "expected"),
    [
        (600, "10"),
        # Set below a minute in the Aura app: shown, as a fraction.
        (30, "0.5"),
        (None, STATE_UNKNOWN),
        (0, STATE_UNKNOWN),
        (True, STATE_UNKNOWN),
    ],
)
async def test_the_interval_is_shown_in_minutes(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
    slideshow: object,
    expected: str,
) -> None:
    """The frame counts in seconds, the entity in minutes."""
    frame["slideshow_interval"] = slideshow

    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(number_entity_id(hass))
    assert state.state == expected
    assert state.attributes["unit_of_measurement"] == "min"


async def test_a_new_interval_is_written_in_seconds(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """Only the one field goes out, and the frame is read right after."""
    mock_client.update_frame.reset_mock()
    mock_client.get_frame.reset_mock()

    await set_interval(hass, 15)

    mock_client.update_frame.assert_called_once()
    assert mock_client.update_frame.call_args.args[1] == {"slideshow_interval": 900}
    assert mock_client.get_frame.called


async def test_a_quicker_slideshow_quickens_the_poll_at_once(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """The pace follows the frame's answer, not the next scheduled poll."""
    coordinator: AuraFramesCoordinator = init_integration.runtime_data
    assert coordinator.update_interval == timedelta(seconds=UPDATE_INTERVAL_SECONDS)

    # The frame as the API holds it, apart from the record the coordinator
    # already has: a reading equal to the one held notifies nobody, and the
    # very same dict always is equal.
    reported = dict(frame)

    def accept(frame_id: str, fields: dict) -> dict:
        reported.update(fields)
        return {"frame": dict(reported)}

    mock_client.update_frame.side_effect = accept
    mock_client.get_frame.side_effect = lambda *args, **kwargs: dict(reported)

    await set_interval(hass, 1)

    assert coordinator.update_interval == timedelta(
        seconds=UPDATE_INTERVAL_FLOOR_SECONDS
    )
    assert hass.states.get(number_entity_id(hass)).state == "1"


async def test_a_change_in_the_app_turns_up_with_the_next_poll(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: AsyncMock,
    frame: dict,
) -> None:
    """What is shown is what the frame reports, not what was last sent."""
    mock_client.get_frame.side_effect = lambda *args, **kwargs: {
        **frame,
        "slideshow_interval": 300,
    }
    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=UPDATE_INTERVAL_SECONDS + 1)
    )
    await hass.async_block_till_done()

    assert hass.states.get(number_entity_id(hass)).state == "5"


@pytest.mark.parametrize("minutes", [0, 1441])
async def test_an_interval_out_of_range_is_refused(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: AsyncMock,
    minutes: int,
) -> None:
    """Home Assistant refuses it before anything reaches the frame."""
    mock_client.update_frame.reset_mock()

    with pytest.raises(ServiceValidationError):
        await set_interval(hass, minutes)

    mock_client.update_frame.assert_not_called()


async def test_the_interval_is_on_the_dashboard_and_the_connection_is_not(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
) -> None:
    """Home Assistant's own dashboard leaves out entities with a category.

    The slideshow pace is something to change day to day, so it carries
    none; the online status and the Wi-Fi network only tell about the
    connection, so they are diagnostic and stay on the device page.
    """
    registry = er.async_get(hass)
    interval = registry.async_get(number_entity_id(hass))
    assert interval.entity_category is None

    categories = {
        entry.translation_key: entry.entity_category
        for entry in er.async_entries_for_config_entry(
            registry, init_integration.entry_id
        )
    }
    assert categories["online"] is er.EntityCategory.DIAGNOSTIC
    assert categories["wifi_network"] is er.EntityCategory.DIAGNOSTIC


async def test_a_recategorised_entity_keeps_its_registry_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: AsyncMock,
) -> None:
    """An installation from before keeps one entry per entity, updated.

    Only the category moved, not the unique id, so Home Assistant rewrites
    the entry it has instead of adding a second one -- nothing is left
    behind for anybody to delete by hand.
    """
    registry = er.async_get(hass)
    config_entry.add_to_hass(hass)
    old = registry.async_get_or_create(
        "sensor",
        "aura_frames",
        f"{config_entry.unique_id}_wifi_network",
        config_entry=config_entry,
        suggested_object_id="aura_frame_wlan_netzwerk",
    )
    assert old.entity_category is None

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    wifi = [
        entry
        for entry in er.async_entries_for_config_entry(
            registry, config_entry.entry_id
        )
        if entry.unique_id.endswith("_wifi_network")
    ]
    assert [entry.entity_id for entry in wifi] == [old.entity_id]
    assert wifi[0].entity_category is er.EntityCategory.DIAGNOSTIC
