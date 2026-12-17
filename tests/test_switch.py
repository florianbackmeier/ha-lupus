"""switch: outlets (types 24/48/53) and config switches (device-mapping 5)."""

import importlib.resources
import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any, cast
from unittest.mock import patch

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.number import ATTR_VALUE
from homeassistant.components.number import DOMAIN as NUMBER
from homeassistant.components.switch import DOMAIN as SWITCH
from homeassistant.components.switch import SwitchDeviceClass
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceNotSupported
from homeassistant.helpers import entity_registry as er
from homeassistant.util.yaml import parse_yaml
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    FULL,
    assert_translated,
    entries,
    get_state,
    has_entity,
    load,
    read_all_forms,
    registry_entry,
    set_sensors,
    state_of,
    tick,
    translation_keys,
    unload,
)
from .helpers_actuators import (
    EDIT_POST,
    SWITCH_AZ,
    SWITCH_SID,
    add_switch,
    eid,
    exec_write,
    only_actuators,
    set_form,
    writes,
)

SERVICE = "turn_on_for"


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture(autouse=True)
def only_actuator_platforms() -> Iterator[None]:
    yield from only_actuators()


def outlet(hass: HomeAssistant, entry: MockConfigEntry, sid: str = SWITCH_SID) -> str:
    return eid(hass, entry, SWITCH, None, sid)


async def call(hass: HomeAssistant, service: str, entity_id: str) -> None:
    await hass.services.async_call(
        SWITCH, service, {"entity_id": entity_id}, blocking=True
    )


async def set_auto_off(
    hass: HomeAssistant, entry: MockConfigEntry, minutes: int, sid: str = SWITCH_SID
) -> None:
    await hass.services.async_call(
        NUMBER,
        "set_value",
        {"entity_id": eid(hass, entry, NUMBER, "auto_off", sid), ATTR_VALUE: minutes},
        blocking=True,
    )


def test_platform_serialises_updates() -> None:
    from custom_components.lupus import switch

    assert switch.PARALLEL_UPDATES == 1


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    with patch("custom_components.lupus.PLATFORMS", [Platform.SWITCH]):
        await load(hass, mock_config_entry)
        await read_all_forms(hass, mock_config_entry)
        await snapshot_platform(
            hass, entity_registry, snapshot, mock_config_entry.entry_id
        )
        await unload(hass, mock_config_entry)


async def test_outlet_registration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SWITCH, None, SWITCH_SID)
    assert registered.unique_id == unique_id(
        mock_config_entry.entry_id, SWITCH_SID, "outlet"
    )
    assert registered.original_device_class is SwitchDeviceClass.OUTLET
    assert registered.original_name is None
    assert registered.entity_category is None
    assert registered.disabled_by is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "present"),
    [
        pytest.param(SWITCH_SID, True, id="type-53"),
        pytest.param("syn-08", False, id="dimmer-is-a-light"),
        pytest.param("syn-14", False, id="meter-is-no-switch"),
    ],
)
async def test_outlet_only_for_switch_types(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str, present: bool
) -> None:
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, SWITCH, None, sid) is present
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "device_type", [pytest.param(24, id="type-24"), pytest.param(48, id="type-48")]
)
async def test_relay_and_meter_switch_are_outlets(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
) -> None:
    add_switch(fake_panel, "syn-extra", device_type, zone=20)
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, SWITCH, None, "syn-extra") == "off"
    await call(hass, "turn_on", outlet(hass, mock_config_entry, "syn-extra"))
    assert writes(fake_panel) == [exec_write("a=1&z=20", "sw=on&pd=")]
    await unload(hass, mock_config_entry)


async def test_state_from_the_full_fixture(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, SWITCH, None, SWITCH_SID) == "off"
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_the_outlet_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = state_of(hass, mock_config_entry, SWITCH, None, SWITCH_SID)
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = state_of(hass, mock_config_entry, SWITCH, None, SWITCH_SID)

    assert offline == "unavailable"
    assert online == "off"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "minutes", "rest"),
    [
        pytest.param("turn_on", 0, "sw=on&pd=", id="on-no-auto-off"),
        pytest.param("turn_on", 5, "sw=on&pd=:300", id="on-auto-off-5-min"),
        pytest.param("turn_on", 180, "sw=on&pd=:10800", id="on-auto-off-max"),
        pytest.param("turn_off", 0, "sw=off&pd=", id="off-plain"),
        pytest.param("turn_off", 5, "sw=off&pd=", id="off-ignores-auto-off"),
    ],
)
async def test_commands_send_exactly_one_ha_execute_post(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    minutes: int,
    rest: str,
) -> None:
    """API reference 6: ``exec=a=<area>&z=<zone>&sw=<on|off>&pd=<pd>``."""
    await load(hass, mock_config_entry)
    await set_auto_off(hass, mock_config_entry, minutes)

    await call(hass, service, outlet(hass, mock_config_entry))

    assert writes(fake_panel) == [exec_write(SWITCH_AZ, rest)]
    await unload(hass, mock_config_entry)


async def test_turn_on_is_pending_at_once_then_confirmed(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = outlet(hass, mock_config_entry)

    await call(hass, "turn_on", entity_id)
    pending = get_state(hass, entity_id).state
    await tick(hass, freezer)
    confirmed = get_state(hass, entity_id).state

    assert pending == "on"
    assert confirmed == "on"
    await unload(hass, mock_config_entry)


async def test_unconfirmed_write_holds_then_reverts_after_the_hold_window(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = outlet(hass, mock_config_entry)
    fake_panel.write_result(1)

    await call(hass, "turn_on", entity_id)
    await tick(hass, freezer, 2)
    held = get_state(hass, entity_id).state
    await tick(hass, freezer, 9)
    reverted = get_state(hass, entity_id).state

    assert held == "on"
    assert reverted == "off"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
@pytest.mark.parametrize("service", ["turn_on", "turn_off"])
async def test_failed_command_raises_a_translated_error(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
    service: str,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = outlet(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("haExecutePost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, service, entity_id)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    assert get_state(hass, entity_id).state == "off"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("duration", "seconds"),
    [
        pytest.param(timedelta(seconds=1), 1, id="min-1-s"),
        pytest.param(timedelta(minutes=2), 120, id="2-min"),
        pytest.param({"hours": 1, "minutes": 30}, 5400, id="dict-1h30"),
        pytest.param(timedelta(minutes=180), 10800, id="max-180-min"),
    ],
)
async def test_turn_on_for_sends_the_duration_as_auto_off(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    duration: Any,
    seconds: int,
) -> None:
    await load(hass, mock_config_entry)
    await set_auto_off(hass, mock_config_entry, 5)

    await hass.services.async_call(
        DOMAIN,
        SERVICE,
        {"entity_id": outlet(hass, mock_config_entry), "duration": duration},
        blocking=True,
    )

    assert writes(fake_panel) == [exec_write(SWITCH_AZ, f"sw=on&pd=:{seconds}")]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "duration",
    [
        pytest.param(timedelta(0), id="zero"),
        pytest.param(timedelta(milliseconds=900), id="below-1-s"),
        pytest.param(timedelta(minutes=180, seconds=1), id="above-180-min"),
        pytest.param(timedelta(minutes=-5), id="negative"),
    ],
)
async def test_turn_on_for_refuses_out_of_range_durations(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    duration: timedelta,
) -> None:
    await load(hass, mock_config_entry)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            SERVICE,
            {"entity_id": outlet(hass, mock_config_entry), "duration": duration},
            blocking=True,
        )

    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


async def test_turn_on_for_failure_raises_command_failed(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    fake_panel.write_result(0)

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            DOMAIN,
            SERVICE,
            {
                "entity_id": outlet(hass, mock_config_entry),
                "duration": timedelta(minutes=1),
            },
            blocking=True,
        )

    assert error.value.translation_key == "command_failed"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("language", ["en", "de"])
def test_turn_on_for_is_translated(language: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    service = json.loads((folder / f"{language}.json").read_text())["services"][SERVICE]

    assert service["name"].strip()
    assert service["description"].strip()
    assert service["fields"]["duration"]["name"].strip()
    assert service["fields"]["duration"]["description"].strip()


def test_turn_on_for_is_described_in_services_yaml() -> None:
    folder = importlib.resources.files("custom_components.lupus")
    described = cast(
        "dict[str, Any]", parse_yaml((folder / "services.yaml").read_text())
    )

    assert "duration" in described[SERVICE]["fields"]
    assert described[SERVICE]["target"]["entity"]["domain"] == "switch"
    assert "send_sms" in described


CONFIG_KEYS = ["bypass", "bypass_tamper", "latch_report", "slat_turning"]


def prepare_config_forms(panel: FakePanel) -> None:
    set_form(panel, "syn-01", schar_latch_rpt=0)
    set_form(panel, "syn-10", shutter_turn=0)


@pytest.mark.parametrize(
    ("sid", "key"),
    [
        pytest.param("syn-01", "bypass", id="bypass"),
        pytest.param("syn-01", "bypass_tamper", id="bypass-tamper"),
        pytest.param("syn-01", "latch_report", id="latch-report-type-4"),
        pytest.param("syn-10", "slat_turning", id="slat-turning-type-76"),
    ],
)
async def test_config_switch_registration_is_disabled_by_default(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
) -> None:
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SWITCH, key, sid)
    assert registered.unique_id == unique_id(mock_config_entry.entry_id, sid, key)
    assert registered.entity_category is EntityCategory.CONFIG
    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "key"),
    [
        pytest.param("syn-08", "latch_report", id="latch-only-type-4"),
        pytest.param("syn-01", "slat_turning", id="slat-only-type-76"),
        pytest.param("syn-09", "slat_turning", id="slat-not-hue"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_config_switches_only_on_matching_types(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
) -> None:
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SWITCH, key, sid)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "key", "field"),
    [
        pytest.param("syn-01", "bypass", "scond_bypass", id="bypass"),
        pytest.param("syn-01", "bypass_tamper", "bypass_tamper", id="bypass-tamper"),
        pytest.param("syn-01", "latch_report", "schar_latch_rpt", id="latch-report"),
        pytest.param("syn-10", "slat_turning", "shutter_turn", id="slat-turning"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_config_switch_writes_the_merged_form(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
    field: str,
) -> None:
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, SWITCH, key, sid)

    await call(hass, "turn_on", entity_id)
    [(method, endpoint, form)] = writes(fake_panel)
    fake_panel.writes.clear()
    await call(hass, "turn_off", entity_id)

    assert (method, endpoint) == ("POST", EDIT_POST)
    assert form["id"] == sid
    assert form[field] == "1"
    [(_, _, off_form)] = writes(fake_panel)
    assert off_form[field] == "0"
    # The state of bypass, bypass_tamper and slat_turning is not asserted here: the
    # list row is authoritative for them and FakePanel does not change its list.
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_latch_report_shows_the_written_form_value_at_once(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, SWITCH, "latch_report", "syn-01")
    before = get_state(hass, entity_id).state

    await call(hass, "turn_on", entity_id)
    on = get_state(hass, entity_id).state
    await call(hass, "turn_off", entity_id)
    off = get_state(hass, entity_id).state

    assert [before, on, off] == ["off", "on", "off"]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "key", "row_field"),
    [
        pytest.param("syn-01", "bypass", "bypass", id="bypass"),
        pytest.param("syn-01", "bypass_tamper", "bypass_tamper", id="bypass-tamper"),
        pytest.param("syn-10", "slat_turning", "shutter_turn", id="slat-turning"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_list_row_values_show_on_the_next_fast_refresh(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    sid: str,
    key: str,
    row_field: str,
) -> None:
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, SWITCH, key, sid)
    before = get_state(hass, entity_id).state

    set_sensors(fake_panel, FULL, update={sid: {row_field: 1}})
    await tick(hass, freezer)

    assert before == "off"
    assert get_state(hass, entity_id).state == "on"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_config_switch_failure_raises_command_failed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, SWITCH, "bypass", "syn-01")
    {
        "rejected": lambda: fake_panel.write_result(0, endpoint="deviceEditPost"),
        "http-500": lambda: fake_panel.fail_endpoint("deviceEditPost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, "turn_on", entity_id)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    assert get_state(hass, entity_id).state == "off"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_translation_keys_exist_in_en_and_de(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
) -> None:
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    keys = translation_keys(hass, mock_config_entry, SWITCH)
    assert set(CONFIG_KEYS) <= keys
    assert entries(hass, mock_config_entry, SWITCH)
    assert_translated(SWITCH, keys | set(CONFIG_KEYS))
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("how", ["removed", "disabled-by-the-user"])
async def test_a_removed_or_disabled_auto_off_number_sends_no_auto_off(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    how: str,
) -> None:
    """Once the number is gone the delay it held no longer applies to ``turn_on``."""
    registry = er.async_get(hass)
    mock_config_entry.add_to_hass(hass)
    preregistered = registry.async_get_or_create(
        NUMBER,
        DOMAIN,
        unique_id(mock_config_entry.entry_id, SWITCH_SID, "auto_off"),
        config_entry=mock_config_entry,
        suggested_object_id="device_15_auto_off",
        disabled_by=er.RegistryEntryDisabler.USER if how != "removed" else None,
    )
    await load(hass, mock_config_entry)
    number = preregistered.entity_id
    if how == "removed":
        await set_auto_off(hass, mock_config_entry, 5)
        registry.async_remove(number)
        await hass.async_block_till_done()

    await call(hass, "turn_on", outlet(hass, mock_config_entry))

    assert writes(fake_panel) == [exec_write(SWITCH_AZ, "sw=on&pd=")]
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_turn_on_for_is_not_available_on_a_setting_switch(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """The action targets outlets only (device class filter), not the bypass switch."""
    prepare_config_forms(fake_panel)
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    with pytest.raises(ServiceNotSupported):
        await hass.services.async_call(
            DOMAIN,
            SERVICE,
            {
                "entity_id": eid(hass, mock_config_entry, SWITCH, "bypass", "syn-01"),
                "duration": timedelta(minutes=1),
            },
            blocking=True,
        )

    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)
