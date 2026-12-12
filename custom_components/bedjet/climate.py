"""BedJet climate entity."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    PRECISION_HALVES,
    PRECISION_WHOLE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import BedJetConfigEntry
from .entity import BedJetEntity
from .pybedjet import (
    BedJet,
    BedJetButton,
    BedJetCommand,
    OperatingMode,
    celsius_to_display_fahrenheit,
    display_fahrenheit_to_celsius,
)

_LOGGER = logging.getLogger(__name__)

DISCOVERY_INTERVAL = 60  # seconds

OPERATING_MODE_MAP = {
    OperatingMode.COOL: HVACMode.COOL,
    OperatingMode.DRY: HVACMode.DRY,
    OperatingMode.HEAT: HVACMode.HEAT,
    OperatingMode.EXTENDED_HEAT: HVACMode.HEAT,
    OperatingMode.STANDBY: HVACMode.OFF,
    OperatingMode.TURBO: HVACMode.HEAT,
    OperatingMode.WAIT: HVACMode.OFF,
}
OPERATING_MODE_PRESET_MAP = {
    OperatingMode.EXTENDED_HEAT: "Extended Heat",
    OperatingMode.TURBO: "Turbo",
}

HVAC_MODE_MAP = {
    # HVACMode.AUTO
    HVACMode.COOL: OperatingMode.COOL,
    HVACMode.DRY: OperatingMode.DRY,
    HVACMode.FAN_ONLY: OperatingMode.COOL,
    HVACMode.HEAT: OperatingMode.HEAT,
    # HVACMode.HEAT_COOL:OperatingMode.
    HVACMode.OFF: OperatingMode.STANDBY,
}

PRESET_MODE_MAP = {
    "None": BedJetButton.HEAT,
    "Turbo": BedJetButton.TURBO,
    "Extended Heat": BedJetButton.EXTENDED_HEAT,
    # "M1": BedJetButton.M1,
    # "M2": BedJetButton.M2,
    # "M3": BedJetButton.M3,
    # "Biorhythm 1": BedJetButton.BIORHYTHM_1,
    # "Biorhythm 2": BedJetButton.BIORHYTHM_2,
    # "Biorhythm 3": BedJetButton.BIORHYTHM_3,
}

MEMORY_PRESETS = (BedJetButton.M1, BedJetButton.M2, BedJetButton.M3)
BIORHYTHM_PRESETS = (
    BedJetButton.BIORHYTHM_1,
    BedJetButton.BIORHYTHM_2,
    BedJetButton.BIORHYTHM_3,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BedJetConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the climate platform for BedJet."""
    data = entry.runtime_data
    if not isinstance(data.device, BedJet):
        return
    async_add_entities(
        [BedJetClimateEntity(data.coordinator, data.device, entry.title)]
    )


class BedJetClimateEntity(BedJetEntity, ClimateEntity):
    """Representation of BedJet device."""

    _attr_name = None
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_OFF
        | ClimateEntityFeature.TURN_ON
    )

    def __init__(
        self, coordinator: DataUpdateCoordinator[None], device: BedJet, name: str
    ) -> None:
        """Initialize a BedJet climate entity."""
        self._attr_unique_id = device.address

        self._attr_fan_modes = [f"{speed}%" for speed in range(5, 101, 5)]
        self._attr_hvac_modes = [
            HVACMode.OFF,
            HVACMode.COOL,
            HVACMode.HEAT,
        ]
        if not device.is_v2:
            self._attr_hvac_modes.append(HVACMode.DRY)

        super().__init__(coordinator, device, name)

    @callback
    def _async_update_attrs(self) -> None:
        """Handle updating _attr values."""
        device = self._device
        state = device.state
        self._async_update_temperatures()
        self._attr_fan_mode = f"{state.fan_speed}%"
        self._attr_hvac_mode = OPERATING_MODE_MAP[state.operating_mode]

        # DYNAMIC V2 PRESETS: Filter out unsupported items
        base_presets = list(PRESET_MODE_MAP.keys())
        if device.is_v2:
            if "Extended Heat" in base_presets:
                base_presets.remove("Extended Heat")
        else:
            if "None" in base_presets:
                base_presets.remove("None")

        self._attr_preset_mode = OPERATING_MODE_PRESET_MAP.get(state.operating_mode)

        # "None" included to revert from Turbo to Heat mode
        if device.is_v2 and self._attr_preset_mode is None:
            self._attr_preset_mode = "None"

        self._attr_preset_modes = (
            base_presets
            + [
                name
                for name in (device.m1_name, device.m2_name, device.m3_name)
                if name
            ]
            + [
                name
                for name in (
                    device.biorhythm1_name,
                    device.biorhythm2_name,
                    device.biorhythm3_name,
                )
                if name
            ]
        )

    @property
    def _use_fahrenheit(self) -> bool:
        """Return True if Home Assistant displays temperatures in Fahrenheit."""
        return (
            self.coordinator.hass.config.units.temperature_unit
            == UnitOfTemperature.FAHRENHEIT
        )

    @callback
    def _async_update_temperatures(self) -> None:
        """Update temperatures, matching the BedJet remote when in Fahrenheit.

        The BedJet works in half degrees Celsius and its remote truncates the
        Fahrenheit conversion, while Home Assistant would round it. Reporting the
        remote's whole degrees Fahrenheit natively keeps the two in agreement.
        """
        state = self._device.state
        temperatures = (
            state.current_temperature,
            state.target_temperature,
            state.minimum_temperature,
            state.maximum_temperature,
        )
        if self._use_fahrenheit:
            self._attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
            self._attr_precision = PRECISION_WHOLE
            self._attr_target_temperature_step = PRECISION_WHOLE
            temperatures = tuple(
                celsius_to_display_fahrenheit(temperature)
                for temperature in temperatures
            )
        else:
            self._attr_native_temperature_unit = UnitOfTemperature.CELSIUS
            self._attr_precision = PRECISION_HALVES
            self._attr_target_temperature_step = PRECISION_HALVES
        (
            self._attr_native_current_temperature,
            self._attr_native_target_temperature,
            self._attr_min_temp,
            self._attr_max_temp,
        ) = temperatures

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set new target fan mode."""
        await self._device.set_fan_speed(int(fan_mode.replace("%", "")))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target hvac mode."""
        if self._device.is_v2 and hvac_mode == HVACMode.DRY:
            _LOGGER.warning("Dry Mode is not supported on BedJet V2")
            return
        await self._device.set_operating_mode(HVAC_MODE_MAP[hvac_mode])

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode."""
        device = self._device

        if device.is_v2:
            if preset_mode == "Extended Heat":
                _LOGGER.warning("Extended Heat is not supported on BedJet V2")
                return

            if preset_mode == "Turbo":
                await device.set_operating_mode(OperatingMode.TURBO)
                return

            if preset_mode == "None":
                if device.state.operating_mode == OperatingMode.TURBO:
                    await device.set_operating_mode(OperatingMode.HEAT)
                return

        if not (button := PRESET_MODE_MAP.get(preset_mode)):
            if preset_mode == device.m1_name:
                button = BedJetButton.M1
            elif preset_mode == device.m2_name:
                button = BedJetButton.M2
            elif preset_mode == device.m3_name:
                button = BedJetButton.M3
            elif preset_mode == device.biorhythm1_name:
                button = BedJetButton.BIORHYTHM_1
            elif preset_mode == device.biorhythm2_name:
                button = BedJetButton.BIORHYTHM_2
            elif preset_mode == device.biorhythm3_name:
                button = BedJetButton.BIORHYTHM_3
            else:
                raise ValueError(f"{preset_mode} is not a valid preset for {self.name}")

        await self._device._send_command(bytearray((BedJetCommand.BUTTON, button)))

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        if ATTR_HVAC_MODE in kwargs:
            _LOGGER.warning(
                "Changing HVAC mode while setting temperature for %s is not supported. "
                "Please call `climate.set_hvac_mode` first",
                self.entity_id,
            )
        temperature = kwargs[ATTR_TEMPERATURE]
        if self.native_temperature_unit == UnitOfTemperature.FAHRENHEIT:
            temperature = display_fahrenheit_to_celsius(temperature)
        await self._device.set_temperature(temperature)
