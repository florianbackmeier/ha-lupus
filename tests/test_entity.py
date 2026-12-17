"""Identifier helpers and availability of the base entity."""

import dataclasses
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.coordinator import (
    LupusFastCoordinator,
    PanelSnapshot,
)
from custom_components.lupus.entity import (
    LupusEntity,
    device_identifier,
    panel_device_id,
    panel_identifier,
    unique_id,
)
from lupus import LupusConnectionError, LupusPanel
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import load, panel_cond, state_of, tick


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


@pytest.mark.parametrize("rssi", [0, "0"])
@pytest.mark.parametrize(
    ("domain", "key"),
    [
        pytest.param("alarm_control_panel", "area_1", id="alarm-panel"),
        pytest.param("binary_sensor", "door_contacts", id="door-contacts"),
        pytest.param("binary_sensor", "tamper", id="tamper"),
    ],
)
async def test_panel_availability_ignores_the_unverified_rssi_flag(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    domain: str,
    key: str,
    rssi: int | str,
) -> None:
    """D-27: ``rssi`` 0 on the panel status must not make panel entities unavailable."""
    fake_panel.set_response("panelCondGet", panel_cond(rssi=rssi))
    await load(hass, mock_config_entry)
    first = state_of(hass, mock_config_entry, domain, key)
    await tick(hass, freezer)

    assert first != "unavailable"
    assert state_of(hass, mock_config_entry, domain, key) != "unavailable"
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("model", "name", "device_model"),
    [
        pytest.param("XT2 Plus", "Lupus XT2 Plus", "XT2 Plus", id="model"),
        pytest.param(None, "Lupus Electronics", None, id="entry_without_model"),
    ],
)
async def test_panel_device_is_named_after_the_model(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    model: str | None,
    name: str,
    device_model: str | None,
) -> None:
    data = {k: v for k, v in mock_config_entry.data.items() if k != "model"}
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, data=data | ({"model": model} if model else {})
    )

    await load(hass, mock_config_entry)

    registry = dr.async_get(hass)
    device_id = panel_device_id(hass, mock_config_entry.entry_id)
    assert device_id is not None
    device = registry.async_get(device_id)
    assert isinstance(device, dr.DeviceEntry)
    assert device.name == name
    assert device.model == device_model
    assert device.manufacturer == "Lupus Electronics"
