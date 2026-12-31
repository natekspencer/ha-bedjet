"""Filter reminder based on how long the fan has run.

The BedJet sends a clean filter notification from its own timer, but not the hours
it counted, so the run time is counted here. Time while the BedJet can't be reached
isn't counted.
"""

from __future__ import annotations

from time import monotonic
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .pybedjet import BedJet, OperatingMode

DEFAULT_INTERVAL_HOURS = 400  # the BedJet's own clean filter timer
MAX_GAP_SECONDS = 30  # longer than this between two updates isn't counted
SAVE_EVERY_SECONDS = 600  # of run time
STORAGE_VERSION = 1


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the store that keeps the run time across restarts."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


async def async_remove_filter_data(hass: HomeAssistant, entry_id: str) -> None:
    """Remove the saved run time."""
    await _store(hass, entry_id).async_remove()


class FilterTracker:
    """Count the fan's run time since the filter was last cleaned."""

    def __init__(self, hass: HomeAssistant, entry_id: str, device: BedJet) -> None:
        """Initialize the tracker."""
        self._store = _store(hass, entry_id)
        self._device = device
        self._seconds = 0.0
        self._saved_seconds = 0.0
        self._last_running: float | None = None
        self.interval_hours = DEFAULT_INTERVAL_HOURS

    @property
    def hours(self) -> float:
        """Return the hours the fan has run since the filter was last cleaned."""
        return self._seconds / 3600

    @property
    def is_due(self) -> bool:
        """Return `True` if the filter is due for cleaning."""
        return self.hours >= self.interval_hours

    async def async_load(self) -> None:
        """Load the saved run time and interval."""
        if data := await self._store.async_load():
            self._seconds = self._saved_seconds = data["seconds"]
            self.interval_hours = data["interval_hours"]

    async def async_save(self) -> None:
        """Save the run time and interval."""
        self._saved_seconds = self._seconds
        await self._store.async_save(
            {"seconds": round(self._seconds), "interval_hours": self.interval_hours}
        )

    @callback
    def async_update(self) -> bool:
        """Count the time since the last update, return `True` if a save is due."""
        now = monotonic()
        running = self._device.state.operating_mode not in (
            OperatingMode.STANDBY,
            OperatingMode.WAIT,
        )
        if (
            running
            and self._last_running is not None
            and now - self._last_running <= MAX_GAP_SECONDS
        ):
            self._seconds += now - self._last_running
        self._last_running = now if running else None
        return self._seconds - self._saved_seconds >= SAVE_EVERY_SECONDS

    async def async_reset(self) -> None:
        """Start over after the filter was cleaned."""
        self._seconds = 0.0
        await self.async_save()

    async def async_set_interval(self, hours: int) -> None:
        """Set the hours the fan runs between cleanings."""
        self.interval_hours = hours
        await self.async_save()
