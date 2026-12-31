"""BedJet number entity."""

from __future__ import annotations

import logging
from math import ceil

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import BedJetConfigEntry
from .entity import BedJetEntity, BedJetFilterEntity
from .pybedjet import BedJet

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BedJetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the number platform for BedJet."""
    data = entry.runtime_data
    if not isinstance(data.device, BedJet):
        return
    # Currently only for v3, until logic is figured out for v2. For now, users can use HA automations to stop early.
    if not data.device.is_v2:
        async_add_entities(
            [BedJetNumberEntity(data.coordinator, data.device, entry.title)]
        )
    if data.filter:
        async_add_entities(
            [
                BedJetFilterIntervalNumber(
                    data.coordinator, data.device, entry.title, data.filter
                )
            ]
        )


class BedJetNumberEntity(BedJetEntity, NumberEntity):
    """Representation of BedJet device."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_translation_key = "runtime_remaining"

    def __init__(
        self, coordinator: DataUpdateCoordinator[None], device: BedJet, name: str
    ) -> None:
        """Initialize a BedJet fan entity."""
        self._attr_unique_id = f"{device.address}_runtime_remaining"
        super().__init__(coordinator, device, name)

    @callback
    def _async_update_attrs(self) -> None:
        """Handle updating _attr values."""
        device = self._device
        state = device.state
        self._attr_native_max_value = state.maximum_runtime.total_seconds() / 60
        self._attr_native_value = ceil(state.runtime_remaining.total_seconds() / 60)

    async def async_set_native_value(self, value: float) -> None:
        """Set new value."""
        await self._device.set_runtime_remaining(minutes=int(value))


class BedJetFilterIntervalNumber(BedJetFilterEntity, NumberEntity):
    """Representation of the hours the fan runs between filter cleanings."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_max_value = 2000
    _attr_native_min_value = 50
    _attr_native_step = 10
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_translation_key = "filter_interval"

    @callback
    def _async_update_attrs(self) -> None:
        """Handle updating _attr values."""
        self._attr_native_value = self._filter.interval_hours

    async def async_set_native_value(self, value: float) -> None:
        """Set new value."""
        await self._filter.async_set_interval(int(value))
        self.coordinator.async_update_listeners()
