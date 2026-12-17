"""event: the panel log (device-mapping 1.2). Per-device ``activity`` events are Phase 4."""

import importlib
from collections.abc import Iterator
from datetime import UTC, datetime
from unittest.mock import PropertyMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import (
    EVENT_STATE_CHANGED,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from lupus import LupusPanel
from lupus.models import LogEntry
from lupus.testing import FakePanel

from .helpers import (
    FULL,
    assert_translated,
    get_state,
    load,
    log_rows,
    read_all_forms,
    registry_entry,
    state_of,
    tick,
    translation_keys,
    unload,
)

EVENT = "event"
KEY = "panel_log"
TRIGGER = "{LOG_MSG_TRIGGER}"
UNKNOWN_TEXT = "{LOG_MSG_NOT_A_KNOWN_CATEGORY}"
LOW_BATTERY_ACTION = "{LOG_MSG_DEVICE_LB}"
UNKNOWN_ACTION = "{LOG_MSG_NOT_A_KNOWN_ACTION}"
DEVICE_NAME = "Kitchen window of the Example family"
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
BASELINE = ("2026-12-15 10:00:00", "{WEB_MSG_DC_OPEN}")


@pytest.fixture
def only_event() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.EVENT]):
        yield


def test_platform_is_registered_and_does_not_limit_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.event")

    assert Platform.EVENT in PLATFORMS
    assert module.PARALLEL_UPDATES == 0


@pytest.mark.parametrize("panel_fixture", [FULL])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_event")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)


async def test_panel_log_is_a_diagnostic_entity_disabled_by_default(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, EVENT, KEY)

    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert registered.entity_category is EntityCategory.DIAGNOSTIC
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_event_types_are_a_fixed_set_with_a_fallback(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """SPEC GAP: the fixed set is not defined in the docs; ``alarm`` and ``other`` are
    the minimum this test pins (see the report)."""
    await load(hass, mock_config_entry)
    registered = registry_entry(hass, mock_config_entry, EVENT, KEY)

    event_types = get_state(hass, registered.entity_id).attributes["event_types"]

    assert {"alarm", "other"} <= set(event_types)
    assert len(event_types) == len(set(event_types))
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_the_first_poll_fires_nothing(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The fixture already holds one log row; it only sets the baseline."""
    await load(hass, mock_config_entry)
    registered = registry_entry(hass, mock_config_entry, EVENT, KEY)

    state = get_state(hass, registered.entity_id)

    assert state.state == STATE_UNKNOWN
    assert state.attributes["event_type"] is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("message", "action", "event_type"),
    [
        pytest.param(TRIGGER, LOW_BATTERY_ACTION, "battery", id="low-battery-action"),
        pytest.param(TRIGGER, UNKNOWN_ACTION, "other", id="unknown-action"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_new_row_fires_one_event_with_its_type(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    message: str,
    action: str,
    event_type: str,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    fake_panel.set_response(
        "logsGet", log_rows(("2026-12-15 10:00:05", message, action), BASELINE)
    )
    await tick(hass, freezer, 60)

    state = get_state(hass, entity_id)
    assert state.attributes["event_type"] == event_type
    assert state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    assert [
        c.data["new_state"].attributes["event_type"]
        for c in changes
        if c.data["entity_id"] == entity_id
    ] == [event_type]
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_twelve_new_rows_in_one_cycle_fire_in_order_oldest_first(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Alternating types make every event a visible state change under a frozen clock."""
    await load(hass, mock_config_entry)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)
    new = [
        (
            f"2026-12-15 10:01:{n:02d}",
            TRIGGER,
            LOW_BATTERY_ACTION if n % 2 else UNKNOWN_ACTION,
        )
        for n in range(1, 13)
    ]

    fake_panel.set_response("logsGet", log_rows(*reversed(new), BASELINE))
    await tick(hass, freezer, 60)

    assert [
        c.data["new_state"].attributes["event_type"]
        for c in changes
        if c.data["entity_id"] == entity_id
    ] == ["battery", "other"] * 6
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_poll_without_new_rows_fires_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id
    fake_panel.set_response(
        "logsGet", log_rows(("2026-12-15 10:00:05", TRIGGER), BASELINE)
    )
    await tick(hass, freezer, 60)
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    await tick(hass, freezer, 60)

    assert [c for c in changes if c.data["entity_id"] == entity_id] == []
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_restart_replays_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id
    fake_panel.set_response(
        "logsGet", log_rows(("2026-12-15 10:00:05", TRIGGER), BASELINE)
    )
    await tick(hass, freezer, 60)
    before = get_state(hass, entity_id).state

    assert await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await tick(hass, freezer, 60)

    after = get_state(hass, entity_id).state
    assert before not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    assert after in (before, STATE_UNKNOWN)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_row_after_the_restart_fires_again(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    assert await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)

    fake_panel.set_response(
        "logsGet", log_rows(("2026-12-15 10:09:00", TRIGGER), BASELINE)
    )
    await tick(hass, freezer, 60)

    assert [
        c.data["new_state"].attributes["event_type"]
        for c in changes
        if c.data["entity_id"] == entity_id
    ] == ["battery"]
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_panel_offline_makes_the_event_entity_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = state_of(hass, mock_config_entry, EVENT, KEY)
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = state_of(hass, mock_config_entry, EVENT, KEY)

    assert offline == STATE_UNAVAILABLE
    assert online != STATE_UNAVAILABLE
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", [FULL])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_event")
async def test_every_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    keys = translation_keys(hass, mock_config_entry, EVENT)

    assert KEY in keys
    assert_translated(EVENT, keys)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_event_types_are_exactly_the_log_categories(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    registered = registry_entry(hass, mock_config_entry, EVENT, KEY)

    event_types = get_state(hass, registered.entity_id).attributes["event_types"]

    assert sorted(event_types) == sorted(CATEGORIES)
    await unload(hass, mock_config_entry)


def log_entry(category: str, action: str) -> LogEntry:
    """A library log row; the text embeds a device name like the real panel's."""
    from lupus import LogCategory

    return LogEntry(
        time=datetime(2026, 12, 15, 10, 0, 5, tzinfo=UTC),
        area=1,
        zone=7,
        message=f"{action} {DEVICE_NAME}",
        raw_text=f"{action} {DEVICE_NAME}",
        action=action,
        category=LogCategory(category),
    )


@pytest.mark.parametrize("category", CATEGORIES)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_event_type_is_the_log_entry_category_and_data_is_minimal(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    category: str,
) -> None:
    """The type is ``LogEntry.category``; the data holds the action token, no text."""
    await load(hass, mock_config_entry)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id
    action = f"{{LOG_MSG_SYNTHETIC_{category.upper()}}}"
    rows = (log_entry(category, action),)

    with patch.object(
        LupusPanel, "new_log_entries", new_callable=PropertyMock, return_value=rows
    ):
        await tick(hass, freezer, 60)

    attributes = get_state(hass, entity_id).attributes
    assert attributes["event_type"] == category
    assert {k: attributes[k] for k in ("area", "zone", "message_key")} == {
        "area": 1,
        "zone": 7,
        "message_key": action,
    }
    assert "message" not in attributes
    assert DEVICE_NAME not in repr(dict(attributes))
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_low_battery_row_fires_battery_not_alarm(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The real panel logs a trigger text under the low-battery action (capture)."""
    await load(hass, mock_config_entry)
    entity_id = registry_entry(hass, mock_config_entry, EVENT, KEY).entity_id

    fake_panel.set_response(
        "logsGet", log_rows(("2026-12-15 10:00:05", TRIGGER), BASELINE)
    )
    await tick(hass, freezer, 60)

    attributes = get_state(hass, entity_id).attributes
    assert attributes["event_type"] == "battery"
    assert attributes["message_key"] == LOW_BATTERY_ACTION
    await unload(hass, mock_config_entry)
