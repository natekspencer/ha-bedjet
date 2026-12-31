"""The BedJet integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import Any

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS as BLEAK_EXCEPTIONS

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth.match import ADDRESS, BluetoothCallbackMatcher
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DEVICE_TIMEOUT, UPDATE_SECONDS
from .filter import FilterTracker, async_remove_filter_data
from .pybedjet import BedJet, PowerLayer, determine_device

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.FAN,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]

_LOGGER = logging.getLogger(__name__)


@dataclass
class BedJetData:
    """Data for the BedJet integration."""

    title: str
    device: BedJet | PowerLayer
    coordinator: DataUpdateCoordinator[None]
    filter: FilterTracker | None


type BedJetConfigEntry = ConfigEntry[BedJetData]


async def async_setup_entry(hass: HomeAssistant, entry: BedJetConfigEntry) -> bool:
    """Set up BedJet from a config entry."""
    address: str = entry.data[CONF_ADDRESS]
    service_info = bluetooth.async_last_service_info(hass, address.upper(), True)
    if not service_info or not (ble_device := service_info.device):
        raise ConfigEntryNotReady(
            f"Could not find BedJet device with address {address}"
        )

    try:
        bedjet = await determine_device(ble_device)
    except BLEAK_EXCEPTIONS as ex:
        raise ConfigEntryNotReady(
            f"Could not connect to BedJet device with address {address}"
        ) from ex
    if bedjet is None:
        raise ConfigEntryNotReady(
            f"Could not determine BedJet type for device with address {address}"
        )

    @callback
    def _async_update_ble(
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Update from a ble callback."""
        bedjet.set_ble_device_and_advertisement_data(
            service_info.device, service_info.advertisement
        )

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _async_update_ble,
            BluetoothCallbackMatcher({ADDRESS: address}),
            bluetooth.BluetoothScanningMode.PASSIVE,
        )
    )

    async def _async_update() -> None:
        """Update the device state."""
        try:
            await bedjet.update()
        except BLEAK_EXCEPTIONS as ex:
            # Drop the connection so the next update reconnects instead of reusing
            # a link that still reports connected but no longer responds
            try:
                await bedjet.disconnect()
            except BLEAK_EXCEPTIONS:
                _LOGGER.debug(
                    "%s: Failed to disconnect after update error",
                    bedjet.name_and_address,
                    exc_info=True,
                )
            if bedjet.is_data_stale:
                raise UpdateFailed(str(ex)) from ex
            _LOGGER.debug(
                "%s: Update failed but data is fresh, ignoring: %s",
                bedjet.name_and_address,
                ex,
            )

    startup_event = asyncio.Event()
    cancel_first_update = bedjet.register_callback(lambda *_: startup_event.set())
    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        config_entry=entry,
        name=f"{entry.title} ({entry.unique_id})",
        update_method=_async_update,
        update_interval=timedelta(seconds=UPDATE_SECONDS),
    )

    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        cancel_first_update()
        raise

    try:
        async with asyncio.timeout(DEVICE_TIMEOUT):
            await startup_event.wait()
    except TimeoutError as ex:
        raise ConfigEntryNotReady(
            "Unable to communicate with the device; "
            f"Try moving the Bluetooth adapter closer to {bedjet.name_and_address}"
        ) from ex
    finally:
        cancel_first_update()

    filter_tracker: FilterTracker | None = None
    if isinstance(bedjet, BedJet) and not bedjet.is_v2:
        filter_tracker = FilterTracker(hass, entry.entry_id, bedjet)
        await filter_tracker.async_load()

        @callback
        def _async_update_filter(*_: Any) -> None:
            """Count the fan's run time."""
            if filter_tracker.async_update():
                entry.async_create_task(hass, filter_tracker.async_save())

        entry.async_on_unload(bedjet.register_callback(_async_update_filter))

    entry.runtime_data = BedJetData(entry.title, bedjet, coordinator, filter_tracker)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_stop(event: Event) -> None:
        """Close the connection and save the filter run time."""
        try:
            await bedjet.disconnect()
        finally:
            if filter_tracker:
                await filter_tracker.async_save()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BedJetConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        device = entry.runtime_data.device
        try:
            await device.disconnect()
        except BLEAK_EXCEPTIONS:
            _LOGGER.debug(
                "%s: Failed to disconnect during unload",
                device.name_and_address,
                exc_info=True,
            )
        if entry.runtime_data.filter:
            await entry.runtime_data.filter.async_save()
        bluetooth.async_rediscover_address(hass, entry.data[CONF_ADDRESS])
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: BedJetConfigEntry) -> None:
    """Remove the saved filter run time with its config entry."""
    await async_remove_filter_data(hass, entry.entry_id)
