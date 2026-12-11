"""Tests for the BedJet V2 command path in pybedjet."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from custom_components.bedjet.pybedjet import BedJet
from custom_components.bedjet.pybedjet.bedjet import BEDJET2_COMMAND_UUID


async def test_v2_command_is_written_with_response() -> None:
    """A V2 command goes out as a write request, which the V2 acts on."""
    device = BedJet(SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="BEDJET"))
    client = MagicMock(is_connected=True, write_gatt_char=AsyncMock())
    device._client = client
    device._is_v2 = True

    assert await device._send_command(bytearray([0x02, 0x01, 0x02]))

    client.write_gatt_char.assert_awaited_once_with(
        BEDJET2_COMMAND_UUID, bytearray([0x58, 0x02, 0x01, 0x02, 0xA2]), response=True
    )
