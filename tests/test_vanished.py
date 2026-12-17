"""A device that disappears from the panel: entities go unavailable and never raise.

Home Assistant reads capability attributes and ``name`` before ``available``, so every
property of every platform has to cope with a device that is no longer there.
"""

import logging

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.entity import device_identifier
from lupus.testing import FakePanel

from .helpers import FULL, fixture_json, load, read_all_forms, tick, unload
from .helpers_actuators import RESPONSE_FORM, set_form

LISTS = (
    ("deviceListGet", "senrows", "sid"),
    ("deviceListPSSGet", "pssrows", "id"),
    ("deviceListUPICGet", "upicrows", "id"),
)


def drop_device(panel: FakePanel, sid: str) -> None:
    """Serve every device list without ``sid``."""
    for endpoint, rows, id_key in LISTS:
        document = fixture_json(FULL, endpoint)
        document[rows] = [row for row in document[rows] if row.get(id_key) != sid]
        panel.set_response(endpoint, document)


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.mark.parametrize(
    "sid",
    [
        pytest.param("syn-08", id="light-dimmer"),
        pytest.param("syn-09", id="light-hue"),
        pytest.param("syn-16", id="button-ir"),
        pytest.param("syn-10", id="cover-and-shutter-settings"),
        pytest.param("syn-07", id="lock"),
        pytest.param("syn-12", id="climate"),
        pytest.param("syn-15", id="switch-number-and-select"),
        pytest.param("syn-04", id="response-selects"),
        pytest.param("syn-14", id="meter-number"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_every_entity_of_a_vanished_device_is_unavailable_without_errors(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    sid: str,
) -> None:
    set_form(fake_panel, "syn-04", **RESPONSE_FORM)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    device = dr.async_get(hass).async_get_device_by_identifier(
        device_identifier(mock_config_entry.entry_id, sid), mock_config_entry.entry_id
    )
    assert device is not None
    entity_ids = [
        e.entity_id for e in er.async_entries_for_device(er.async_get(hass), device.id)
    ]
    assert entity_ids
    caplog.clear()
    caplog.set_level(logging.WARNING)

    drop_device(fake_panel, sid)
    await tick(hass, freezer)
    await tick(hass, freezer)
    # The IR controller list is part of the slow cycle.
    await read_all_forms(hass, mock_config_entry)

    states = {e: (hass.states.get(e) or None) for e in entity_ids}
    assert {e: s.state for e, s in states.items() if s} == dict.fromkeys(
        entity_ids, "unavailable"
    )
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []
    await unload(hass, mock_config_entry)
