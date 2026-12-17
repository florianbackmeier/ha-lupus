"""Identifier helpers and availability of the base entity."""

import dataclasses
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.coordinator import (
    LupusFastCoordinator,
    PanelSnapshot,
)
from custom_components.lupus.entity import (
    LupusEntity,
    device_identifier,
    panel_identifier,
    unique_id,
)
from lupus import LupusConnectionError, LupusPanel
from lupus.testing import FakePanel

from .conftest import DOMAIN


class ProbeEntity(LupusEntity):
    """Smallest concrete entity: one device, no platform."""

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)


def test_panel_identifier() -> None:
    assert panel_identifier("abc") == (DOMAIN, "abc")


@pytest.mark.parametrize(
    ("entry_id", "device_id", "expected"),
    [
        pytest.param("e1", "dev-1", (DOMAIN, "e1_dev-1"), id="plain"),
        pytest.param("e2", "syn-14", (DOMAIN, "e2_syn-14"), id="other-entry"),
    ],
)
def test_device_identifier(
    entry_id: str, device_id: str, expected: tuple[str, str]
) -> None:
    assert device_identifier(entry_id, device_id) == expected


@pytest.mark.parametrize(
    ("entry_id", "device_id", "key", "expected"),
    [
        pytest.param("e1", "dev-1", "battery", "e1_dev-1_battery", id="device"),
        pytest.param("e1", "area_1", "alarm", "e1_area_1_alarm", id="area"),
    ],
)
def test_unique_id(entry_id: str, device_id: str, key: str, expected: str) -> None:
    assert unique_id(entry_id, device_id, key) == expected


async def test_has_entity_name_and_availability(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    fast = mock_config_entry.runtime_data.fast
    snapshot = fast.data
    device_id = next(iter(snapshot.devices))
    entity = ProbeEntity(fast, device_id)

    assert entity.has_entity_name is True
    assert entity.available is True

    device = snapshot.devices[device_id]
    unreachable = PanelSnapshot(
        status=snapshot.status,
        devices={
            **snapshot.devices,
            device_id: dataclasses.replace(device, reachable=False),
        },
    )
    fast.async_set_updated_data(unreachable)
    assert entity.available is False

    fast.async_set_updated_data(snapshot)
    assert entity.available is True

    with patch.object(
        LupusPanel, "async_update_fast", side_effect=LupusConnectionError("down")
    ):
        await fast.async_refresh()
    assert fast.last_update_success is False
    assert entity.available is False

    await hass.config_entries.async_unload(mock_config_entry.entry_id)
