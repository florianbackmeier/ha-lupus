"""Unknown device types (device-mapping 7), alarm_reason (§2 detectors) and issues."""

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry

from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    MISSING,
    has_entity,
    load,
    registry_entry,
    sensor_row,
    set_sensors,
    state_of,
    tick,
    unload,
)

SENSOR = "sensor"
STATUS = "{WEB_MSG_UNKNOWN} 1"


def issues(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, ir.IssueEntry]:
    prefix = f"unsupported_type_{entry.entry_id}_"
    return {
        i.issue_id: i
        for i in ir.async_get(hass).issues.values()
        if i.domain == DOMAIN and i.issue_id.startswith(prefix)
    }


def issue_id(entry: MockConfigEntry, type_raw: int) -> str:
    return f"unsupported_type_{entry.entry_id}_{type_raw}"


async def test_unknown_device_gets_a_diagnostic_raw_status_sensor(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-u", 33, status=STATUS)])
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SENSOR, "raw_status", "dev-u")

    assert registered.entity_category is EntityCategory.DIAGNOSTIC
    # device-mapping 7 marks the raw status as disabled by default (the cross).
    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_enabled_raw_status_sensor_shows_the_status_text(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-u", 33, status=STATUS)])
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, SENSOR, "raw_status", "dev-u") == STATUS
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid", [pytest.param("dev-1", id="contact"), pytest.param("dev-2", id="power")]
)
async def test_known_types_get_no_raw_status_and_no_issue(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str
) -> None:
    await load(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SENSOR, "raw_status", sid)
    assert issues(hass, mock_config_entry) == {}
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_raw_status_follows_a_later_poll(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-u", 33, status=STATUS)])
    await load(hass, mock_config_entry)

    set_sensors(fake_panel, add=[sensor_row("dev-u", 33, status="{WEB_MSG_OTHER}")])
    await tick(hass, freezer)

    assert (
        state_of(hass, mock_config_entry, SENSOR, "raw_status", "dev-u")
        == "{WEB_MSG_OTHER}"
    )
    await unload(hass, mock_config_entry)


async def test_one_issue_per_unknown_type_with_the_specified_shape(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(
        fake_panel,
        add=[
            sensor_row("dev-u1", 33, status=STATUS, zone=21),
            sensor_row("dev-u2", 33, status=STATUS, zone=22),
            sensor_row("dev-u3", 31, status=STATUS, zone=23),
        ],
    )
    await load(hass, mock_config_entry)

    found = issues(hass, mock_config_entry)

    assert set(found) == {
        issue_id(mock_config_entry, 33),
        issue_id(mock_config_entry, 31),
    }
    issue = found[issue_id(mock_config_entry, 33)]
    assert issue.translation_key == "unsupported_device_type"
    assert issue.translation_placeholders == {"type": "33"}
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.is_fixable is False
    assert issue.is_persistent is False
    assert found[issue_id(mock_config_entry, 31)].translation_placeholders == {
        "type": "31"
    }
    await unload(hass, mock_config_entry)


async def test_an_unknown_device_that_appears_later_opens_its_issue(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    assert issues(hass, mock_config_entry) == {}

    set_sensors(fake_panel, add=[sensor_row("dev-u", 33, status=STATUS)])
    await tick(hass, freezer)

    assert set(issues(hass, mock_config_entry)) == {issue_id(mock_config_entry, 33)}
    assert has_entity(hass, mock_config_entry, SENSOR, "raw_status", "dev-u")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("how", ["unload", "remove"])
async def test_issues_are_removed_on_unload_and_removal(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    how: str,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-u", 33, status=STATUS)])
    await load(hass, mock_config_entry)
    assert issues(hass, mock_config_entry)

    if how == "unload":
        await unload(hass, mock_config_entry)
    else:
        await hass.config_entries.async_remove(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert issues(hass, mock_config_entry) == {}


@pytest.mark.parametrize(
    ("alarm_status", "expected"),
    [
        pytest.param("CO", "CO", id="co"),
        pytest.param("SMOKE", "SMOKE", id="smoke"),
        pytest.param("", "unknown", id="empty"),
        pytest.param("0", "unknown", id="zero"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_alarm_reason_state(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    alarm_status: str,
    expected: str,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-d", 4, alarm_status=alarm_status)])
    await load(hass, mock_config_entry)

    assert (
        state_of(hass, mock_config_entry, SENSOR, "alarm_reason", "dev-d") == expected
    )
    await unload(hass, mock_config_entry)


async def test_alarm_reason_is_a_plain_diagnostic_sensor_disabled_by_default(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-d", 4, alarm_status="CO")])
    await load(hass, mock_config_entry)

    registered = registry_entry(
        hass, mock_config_entry, SENSOR, "alarm_reason", "dev-d"
    )

    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert registered.entity_category is EntityCategory.DIAGNOSTIC
    assert registered.original_device_class is None
    assert registered.unit_of_measurement is None
    assert registered.capabilities is None
    await unload(hass, mock_config_entry)


async def test_alarm_reason_needs_the_alarm_status_key(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-d", 4, alarm_status=MISSING)])
    await load(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SENSOR, "alarm_reason", "dev-d")
    await unload(hass, mock_config_entry)
