"""The BedJet integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import logging

from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS as BLEAK_EXCEPTIONS

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth.match import ADDRESS, BluetoothCallbackMatcher
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DEVICE_TIMEOUT, SETUP_TIMEOUT, UPDATE_SECONDS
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


type BedJetConfigEntry = ConfigEntry[BedJetData]


async def async_setup_entry(hass: HomeAssistant, entry: BedJetConfigEntry) -> bool:
    """Set up BedJet from a config entry."""
    address: str = entry.data[CONF_ADDRESS]
    service_info = bluetooth.async_last_service_info(hass, address.upper(), True)
    if not service_info or not (ble_device := service_info.device):
        raise ConfigEntryNotReady(
            f"Could not find BedJet device with address {address}"
        )

    # A BedJet no adapter can hear can leave this connect retrying for minutes,
    # with the entry stuck in "setup in progress"; a missed deadline is a retry.
    try:
        async with asyncio.timeout(SETUP_TIMEOUT):
            bedjet = await determine_device(ble_device)
    except (*BLEAK_EXCEPTIONS, TimeoutError) as ex:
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

    async def _async_stop(event: Event) -> None:
        """Close the connection."""
        await bedjet.disconnect()

    # Listen for the stop from the start, and let go of the BedJet when setup
    # fails or a shutdown cuts it short. Disconnecting only once setup finished
    # left an adapter holding a link the BedJet kept answering on, and a BedJet
    # holding a link stops advertising, so no later setup could find it.
    cancel_stop = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    try:
        try:
            async with asyncio.timeout(SETUP_TIMEOUT):
                await coordinator.async_config_entry_first_refresh()
        except ConfigEntryNotReady:
            cancel_first_update()
            raise
        except TimeoutError as ex:
            cancel_first_update()
            raise ConfigEntryNotReady(
                f"Timed out connecting to {bedjet.name_and_address}"
            ) from ex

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
    except BaseException:
        # Once the stop event has fired its listener is spent and removing it
        # raises, so only a setup failing while Home Assistant runs removes it.
        if not hass.is_stopping:
            cancel_stop()
        try:
            await bedjet.disconnect()
        except BLEAK_EXCEPTIONS:
            _LOGGER.debug(
                "%s: Failed to disconnect after setup failed",
                bedjet.name_and_address,
                exc_info=True,
            )
        raise

    entry.runtime_data = BedJetData(entry.title, bedjet, coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(cancel_stop)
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
        bluetooth.async_rediscover_address(hass, entry.data[CONF_ADDRESS])
    return unload_ok
