"""Tests for the BedJet helper functions."""

from __future__ import annotations

import pytest

from custom_components.bedjet.pybedjet import (
    celsius_to_display_fahrenheit,
    display_fahrenheit_to_celsius,
)


@pytest.mark.parametrize(
    ("celsius", "fahrenheit"),
    [
        (19.0, 66),  # 66.2 °F
        (22.5, 72),  # 72.5 °F
        (25.0, 77),  # 77.0 °F, exact
        (26.0, 78),  # 78.8 °F, shown as 78 on the remote (issue #80)
        (27.0, 80),  # 80.6 °F, shown as 80 on the remote (issue #80)
        (43.0, 109),  # 109.4 °F
    ],
)
def test_celsius_to_display_fahrenheit(celsius: float, fahrenheit: int) -> None:
    """Test Celsius converts to the Fahrenheit the remote shows."""
    assert celsius_to_display_fahrenheit(celsius) == fahrenheit


@pytest.mark.parametrize(
    ("fahrenheit", "celsius"),
    [(66, 19.0), (72, 22.5), (77, 25.0), (78, 26.0), (79, 26.5), (81, 27.5)],
)
def test_display_fahrenheit_to_celsius(fahrenheit: int, celsius: float) -> None:
    """Test Fahrenheit converts to the half degree the remote shows as it."""
    assert display_fahrenheit_to_celsius(fahrenheit) == celsius


@pytest.mark.parametrize("fahrenheit", range(66, 110))
def test_fahrenheit_round_trip(fahrenheit: int) -> None:
    """Test every whole degree Fahrenheit in range is shown as set."""
    celsius = display_fahrenheit_to_celsius(fahrenheit)
    assert (celsius * 2).is_integer()
    assert celsius_to_display_fahrenheit(celsius) == fahrenheit
