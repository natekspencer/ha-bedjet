"""Tests for the BedJet climate entity."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import AsyncMock, patch

from custom_components.bedjet.pybedjet import BedJet
from custom_components.bedjet.pybedjet.bedjet import BedJetState
from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_PRESET_MODES,
    ATTR_TARGET_TEMP_STEP,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_TEMPERATURE,
    HVACMode,
)
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from . import MockConfigEntry, setup_integration


def _climate_state(hass: HomeAssistant, entry: MockConfigEntry) -> State:
    """Return the state of the climate entity."""
    entity = next(
        entity
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.domain == "climate"
    )
    state = hass.states.get(entity.entity_id)
    assert state is not None
    return state


async def test_state_reflects_device(hass: HomeAssistant, bedjet: BedJet) -> None:
    """Test the climate entity reports the state read from the device."""
    entry = await setup_integration(hass, bedjet)

    state = _climate_state(hass, entry)

    assert state.state == HVACMode.HEAT
    assert state.attributes[ATTR_CURRENT_TEMPERATURE] == 30
    assert state.attributes[ATTR_TEMPERATURE] == 32


async def test_named_presets(hass: HomeAssistant, bedjet: BedJet) -> None:
    """Test only the memory and biorhythm slots with a name become presets."""
    bedjet._memory_names = ["Nap", "", ""]
    bedjet._biorhythm_names = ["Sleep", "", ""]

    entry = await setup_integration(hass, bedjet)

    presets = _climate_state(hass, entry).attributes[ATTR_PRESET_MODES]

    assert bedjet.m1_name in presets
    assert bedjet.biorhythm1_name in presets
    assert bedjet.m2_name is None
    assert bedjet.biorhythm2_name is None
    assert None not in presets


async def test_fahrenheit_matches_remote(
    hass: HomeAssistant, bedjet: BedJet, bedjet_state: BedJetState
) -> None:
    """Test Fahrenheit temperatures truncate like the BedJet remote (issue #80)."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = await setup_integration(hass, bedjet)

    # 27.0 °C is 80.6 °F and 26.0 °C is 78.8 °F, which the remote truncates
    bedjet._state = replace(
        bedjet_state, current_temperature=27.0, target_temperature=26.0
    )
    bedjet._fire_callbacks()
    await hass.async_block_till_done()

    state = _climate_state(hass, entry)

    assert state.attributes[ATTR_CURRENT_TEMPERATURE] == 80
    assert state.attributes[ATTR_TEMPERATURE] == 78
    assert state.attributes[ATTR_MIN_TEMP] == 66
    assert state.attributes[ATTR_MAX_TEMP] == 109
    assert state.attributes[ATTR_TARGET_TEMP_STEP] == 1


async def test_set_temperature_fahrenheit(hass: HomeAssistant, bedjet: BedJet) -> None:
    """Test setting Fahrenheit sends the half degree the remote shows as it."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = await setup_integration(hass, bedjet)
    entity_id = _climate_state(hass, entry).entity_id

    with patch.object(bedjet, "set_temperature", AsyncMock()) as set_temperature:
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_TEMPERATURE,
            {ATTR_ENTITY_ID: entity_id, ATTR_TEMPERATURE: 79},
            blocking=True,
        )

    set_temperature.assert_awaited_once_with(26.5)


async def test_set_temperature_celsius(hass: HomeAssistant, bedjet: BedJet) -> None:
    """Test setting Celsius passes the value through unchanged."""
    entry = await setup_integration(hass, bedjet)
    state = _climate_state(hass, entry)

    assert state.attributes[ATTR_TARGET_TEMP_STEP] == 0.5

    with patch.object(bedjet, "set_temperature", AsyncMock()) as set_temperature:
        await hass.services.async_call(
            CLIMATE_DOMAIN,
            SERVICE_SET_TEMPERATURE,
            {ATTR_ENTITY_ID: state.entity_id, ATTR_TEMPERATURE: 25.5},
            blocking=True,
        )

    set_temperature.assert_awaited_once_with(25.5)


async def test_v2_set_temperature_does_not_set_mute_bit(bedjet: BedJet) -> None:
    """Test V2 set_temperature (0x07) does not OR bit 7 when beeps are muted."""
    bedjet._is_v2 = True
    bedjet._beeps_muted = True

    with patch.object(bedjet, "_send_command", AsyncMock()) as send_command:
        await bedjet.set_temperature(35.5)

    send_command.assert_awaited_once_with(bytearray([0x02, 0x07, 71]))
