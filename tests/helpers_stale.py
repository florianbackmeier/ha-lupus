"""Helpers for the stale-device tests: drop and restore devices, count polls."""

from contextlib import AbstractContextManager
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.identifiers import device_identifier
from lupus.testing import FakePanel

from .helpers import FULL, fixture_json

LISTS = (
    ("deviceListGet", "senrows", "sid"),
    ("deviceListPSSGet", "pssrows", "id"),
    ("deviceListUPICGet", "upicrows", "id"),
)
THRESHOLD = 3


def drop_device(panel: FakePanel, *sids: str) -> None:
    """Serve every device list without the given devices."""
    for endpoint, rows, id_key in LISTS:
        document = fixture_json(FULL, endpoint)
        document[rows] = [r for r in document[rows] if r.get(id_key) not in sids]
        panel.set_response(endpoint, document)


def restore_devices(panel: FakePanel) -> None:
    """Serve the fixture's complete device lists again."""
    for endpoint, _, _ in LISTS:
        panel.set_response(endpoint, fixture_json(FULL, endpoint))


def empty_lists(panel: FakePanel) -> None:
    """The panel answers with no devices at all."""
    for endpoint, rows, _ in LISTS:
        panel.set_response(endpoint, {rows: []})


async def poll(hass: HomeAssistant, entry: MockConfigEntry, times: int = 1) -> None:
    """Run fast polls one after another (no clock needed)."""
    for _ in range(times):
        await entry.runtime_data.fast.async_refresh()
    await hass.async_block_till_done()


def threshold() -> AbstractContextManager[Any]:
    """Patch the number of absent polls after which a device is removed."""
    return patch("custom_components.lupus.stale.STALE_POLLS", THRESHOLD)


def device_of(
    hass: HomeAssistant, entry: MockConfigEntry, sid: str
) -> dr.DeviceEntry | None:
    return dr.async_get(hass).async_get_device_by_identifier(
        device_identifier(entry.entry_id, sid), entry.entry_id
    )


def entity_ids_of(hass: HomeAssistant, entry: MockConfigEntry, sid: str) -> list[str]:
    device = device_of(hass, entry, sid)
    return (
        []
        if device is None
        else [
            e.entity_id
            for e in er.async_entries_for_device(er.async_get(hass), device.id)
        ]
    )
