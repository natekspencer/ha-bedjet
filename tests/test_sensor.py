"""Tests for the BedJet sensors."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.bedjet.pybedjet import BedJet
from custom_components.bedjet.pybedjet.const import BedJetNotification
from homeassistant.components.sensor import ATTR_OPTIONS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import setup_integration


def _connect(device: BedJet, notification_code: int) -> None:
    """Connect a device whose status reports the given notification code."""
    status = bytearray(11)
    status[9] = notification_code
    device._client = SimpleNamespace(
        is_connected=True, read_gatt_char=AsyncMock(return_value=status)
    )


async def _notification_entity_id(hass: HomeAssistant, bedjet: BedJet) -> str:
    """Set up the integration and return the notification sensor's entity id."""
    entry = await setup_integration(hass, bedjet)
    return next(
        entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.translation_key == "notification"
    )


@pytest.mark.parametrize("notification", list(BedJetNotification))
async def test_known_notification(
    hass: HomeAssistant, bedjet: BedJet, notification: BedJetNotification
) -> None:
    """Test a known notification code shows its name."""
    entity_id = await _notification_entity_id(hass, bedjet)

    _connect(bedjet, notification.value)
    await bedjet._read_device_status()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == notification.name.lower()


async def test_unknown_notification(hass: HomeAssistant, bedjet: BedJet) -> None:
    """Test an unknown notification code shows as code_<n> until it clears."""
    entity_id = await _notification_entity_id(hass, bedjet)
    state = hass.states.get(entity_id)
    assert state is not None
    known_options = state.attributes[ATTR_OPTIONS]

    _connect(bedjet, 42)
    await bedjet._read_device_status()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "code_42"
    assert state.attributes[ATTR_OPTIONS] == [*known_options, "code_42"]

    _connect(bedjet, BedJetNotification.NONE.value)
    await bedjet._read_device_status()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "none"
    assert state.attributes[ATTR_OPTIONS] == known_options
