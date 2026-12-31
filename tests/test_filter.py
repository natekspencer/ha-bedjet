"""Tests for the BedJet filter reminder."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.bedjet.const import DOMAIN
from custom_components.bedjet.filter import MAX_GAP_SECONDS
from custom_components.bedjet.pybedjet import BedJet, OperatingMode, PowerLayer
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.number import (
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.const import ATTR_ENTITY_ID, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import MockConfigEntry, service_info, setup_integration


class Clock:
    """A clock the tests move by hand."""

    now = 1000.0

    def __call__(self) -> float:
        """Return the current time."""
        return self.now


@pytest.fixture
def clock() -> Generator[Clock]:
    """Replace the clock used to count the run time."""
    with patch("custom_components.bedjet.filter.monotonic", Clock()) as mock_clock:
        yield mock_clock


def _entity_ids(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """Return the entity ids of the filter entities by translation key."""
    return {
        entity.translation_key: entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.translation_key and entity.translation_key.startswith("filter_")
    }


def _states(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """Return the states of the filter entities by translation key."""
    return {
        key: state.state
        for key, entity_id in _entity_ids(hass, entry).items()
        if (state := hass.states.get(entity_id))
    }


def _run(bedjet: BedJet, clock: Clock, seconds: float, step: float = 30) -> None:
    """Report the current state every step seconds."""
    bedjet._fire_callbacks()
    for _ in range(int(seconds / step)):
        clock.now += step
        bedjet._fire_callbacks()


def _saved(hass_storage: dict[str, Any], entry: MockConfigEntry) -> dict[str, Any]:
    """Return the saved data."""
    return hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]


async def test_counts_run_time(
    hass: HomeAssistant, bedjet: BedJet, clock: Clock
) -> None:
    """Test only time with the fan running is counted."""
    entry = await setup_integration(hass, bedjet)
    assert _states(hass, entry) == {
        "filter_run_time": "0.0",
        "filter_due": "off",
        "filter_interval": "400",
        "filter_cleaned": "unknown",
    }

    _run(bedjet, clock, 3600)
    assert _states(hass, entry)["filter_run_time"] == "1.0"

    running = bedjet.state
    for mode in (OperatingMode.STANDBY, OperatingMode.WAIT):
        bedjet._state = replace(running, operating_mode=mode)
        _run(bedjet, clock, 3600)
    bedjet._state = running
    _run(bedjet, clock, 3600)
    assert _states(hass, entry)["filter_run_time"] == "2.0"


async def test_gap_is_not_counted(
    hass: HomeAssistant, bedjet: BedJet, clock: Clock
) -> None:
    """Test time without updates isn't counted."""
    entry = await setup_integration(hass, bedjet)
    _run(bedjet, clock, 7200, step=MAX_GAP_SECONDS + 1)
    assert _states(hass, entry)["filter_run_time"] == "0.0"


async def test_due_until_cleaned(
    hass: HomeAssistant,
    bedjet: BedJet,
    clock: Clock,
    hass_storage: dict[str, Any],
) -> None:
    """Test the filter is due at the interval, until the button is pressed."""
    entry = await setup_integration(hass, bedjet)
    entity_ids = _entity_ids(hass, entry)
    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: entity_ids["filter_interval"], ATTR_VALUE: 50},
        blocking=True,
    )

    _run(bedjet, clock, 49 * 3600)
    assert _states(hass, entry)["filter_due"] == "off"
    _run(bedjet, clock, 3600)
    assert _states(hass, entry)["filter_due"] == "on"

    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: entity_ids["filter_cleaned"]},
        blocking=True,
    )
    states = _states(hass, entry)
    assert states["filter_due"] == "off"
    assert states["filter_run_time"] == "0.0"
    await hass.async_block_till_done()
    assert _saved(hass_storage, entry) == {"seconds": 0, "interval_hours": 50}


async def test_saved_while_running_and_at_stop(
    hass: HomeAssistant,
    bedjet: BedJet,
    clock: Clock,
    hass_storage: dict[str, Any],
) -> None:
    """Test the run time is saved now and then, and when Home Assistant stops."""
    entry = await setup_integration(hass, bedjet)

    _run(bedjet, clock, 660)
    await hass.async_block_till_done()
    assert _saved(hass_storage, entry)["seconds"] == 600

    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert _saved(hass_storage, entry)["seconds"] == 660


async def test_restored_and_removed(
    hass: HomeAssistant,
    bedjet: BedJet,
    clock: Clock,
    hass_storage: dict[str, Any],
) -> None:
    """Test the run time survives a reload and is removed with the entry."""
    entry = await setup_integration(hass, bedjet)
    _run(bedjet, clock, 3660)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert _saved(hass_storage, entry) == {"seconds": 3660, "interval_hours": 400}

    with (
        patch(
            "custom_components.bedjet.bluetooth.async_last_service_info",
            return_value=service_info(),
        ),
        patch("custom_components.bedjet.determine_device", return_value=bedjet),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert _states(hass, entry)["filter_run_time"] == "1.0"

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


async def test_available_without_connection(
    hass: HomeAssistant, bedjet: BedJet, clock: Clock
) -> None:
    """Test the count stays available while the BedJet can't be reached."""
    entry = await setup_integration(hass, bedjet)
    _run(bedjet, clock, 3600)

    entry.runtime_data.coordinator.async_set_update_error(TimeoutError())
    await hass.async_block_till_done()
    assert _states(hass, entry) == {
        "filter_run_time": "1.0",
        "filter_due": "off",
        "filter_interval": "400",
        "filter_cleaned": "unknown",
    }


async def test_not_for_v2(hass: HomeAssistant, bedjet: BedJet) -> None:
    """Test a BedJet V2 has no filter entities."""
    bedjet._is_v2 = True
    entry = await setup_integration(hass, bedjet)
    assert _entity_ids(hass, entry) == {}


async def test_not_for_powerlayer(hass: HomeAssistant, powerlayer: PowerLayer) -> None:
    """Test a PowerLayer has no filter entities."""
    entry = await setup_integration(hass, powerlayer)
    assert _entity_ids(hass, entry) == {}
