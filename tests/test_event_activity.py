"""event: the per-device ``activity`` entity (device-mapping 1.2, Phase 4)."""

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import (
    EVENT_STATE_CHANGED,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_capture_events

from lupus.testing import FakePanel

from .helpers import (
    assert_translated,
    get_state,
    load,
    registry_entry,
    sensor_row,
    set_sensors,
    tick,
    translation_keys,
    unload,
)

EVENT = "event"
KEY = "activity"
SID = "dev-a"
AREA = 1
ZONE = 7
LOW_BATTERY = "{LOG_MSG_DEVICE_LB}"
UNKNOWN_ACTION = "{LOG_MSG_NOT_A_KNOWN_ACTION}"
CATEGORIES = (
    "alarm",
    "arm",
    "disarm",
    "tamper",
    "contact",
    "battery",
    "power",
    "other",
)
FIRST = ("2026-12-15 10:00:00", "{WEB_MSG_DC_OPEN}", LOW_BATTERY)


def rows(*entries: tuple[str, str, str], zone: int = ZONE) -> dict[str, Any]:
    """A ``logsGet`` body, newest first, about the device in area 1 at ``zone``."""
    return {
        "logrows": [
            {
                "log_time": time,
                "area": str(AREA),
                "mode": "{AREA_MODE_0}",
                "action": action,
                "user": "",
                "source": f"{{WEB_MSG_DEVICE_AREA_ZONE}}\t{AREA}\t{zone}(Device)",
                "device_type": "{D_TYPE_4}",
                "msg": msg,
            }
            for time, msg, action in entries
        ]
    }


async def setup(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    entry: MockConfigEntry,
    *entries: tuple[str, str, str],
) -> str:
    set_sensors(fake_panel, add=[sensor_row(SID, 4, area=AREA, zone=ZONE)])
    fake_panel.set_response("logsGet", rows(*entries))
    await load(hass, entry)
    return registry_entry(hass, entry, EVENT, KEY, SID).entity_id


async def test_every_device_has_a_diagnostic_disabled_activity_entity(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await setup(hass, fake_panel, mock_config_entry, FIRST)

    for sid in ("dev-1", "dev-2", SID):
        registered = registry_entry(hass, mock_config_entry, EVENT, KEY, sid)
        assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert registered.entity_category is EntityCategory.DIAGNOSTIC
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_event_types_are_exactly_the_log_categories(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)

    event_types = get_state(hass, entity_id).attributes["event_types"]

    assert sorted(event_types) == sorted(CATEGORIES)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_the_first_observation_sets_a_baseline_without_firing(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)

    state = get_state(hass, entity_id)

    assert state.state == STATE_UNKNOWN
    assert state.attributes["event_type"] is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("action", "event_type"),
    [
        pytest.param(LOW_BATTERY, "battery", id="battery"),
        pytest.param(UNKNOWN_ACTION, "other", id="other"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_new_log_row_fires_once_with_category_and_data(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    action: str,
    event_type: str,
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    fake_panel.set_response(
        "logsGet", rows(("2026-12-15 10:00:05", "{LOG_MSG_X}", action), FIRST)
    )
    await tick(hass, freezer, 60)

    attributes = get_state(hass, entity_id).attributes
    assert attributes["event_type"] == event_type
    assert {k: attributes[k] for k in ("area", "zone", "message_key")} == {
        "area": AREA,
        "zone": ZONE,
        "message_key": action,
    }
    assert [
        c.data["new_state"].attributes["event_type"]
        for c in changes
        if c.data["entity_id"] == entity_id
    ] == [event_type]
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_changed_message_at_the_same_time_fires_again(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    fake_panel.set_response(
        "logsGet", rows((FIRST[0], "{WEB_MSG_DC_CLOSE}", LOW_BATTERY))
    )
    await tick(hass, freezer, 60)

    assert [c for c in changes if c.data["entity_id"] == entity_id] != []
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_an_unchanged_last_log_fires_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    await tick(hass, freezer, 60)
    await tick(hass, freezer, 60)

    assert [c for c in changes if c.data["entity_id"] == entity_id] == []
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_row_for_another_zone_does_not_fire(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    fake_panel.set_response(
        "logsGet", rows(("2026-12-15 10:00:05", "{LOG_MSG_X}", LOW_BATTERY), zone=99)
    )
    await tick(hass, freezer, 60)

    assert [c for c in changes if c.data["entity_id"] == entity_id] == []
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_panel_offline_makes_the_entity_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await setup(hass, fake_panel, mock_config_entry, FIRST)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = get_state(hass, entity_id).state
    await tick(hass, freezer)
    await tick(hass, freezer)

    assert offline == STATE_UNAVAILABLE
    assert get_state(hass, entity_id).state != STATE_UNAVAILABLE
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_translations_exist_in_en_and_de(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await setup(hass, fake_panel, mock_config_entry, FIRST)

    keys = translation_keys(hass, mock_config_entry, EVENT)

    assert KEY in keys
    assert_translated(EVENT, keys)
    await unload(hass, mock_config_entry)
