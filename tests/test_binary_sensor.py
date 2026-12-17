"""binary_sensor: panel flags, common device flags and detectors (device-mapping 1-3)."""

import importlib
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

import custom_components.lupus as lupus_init
from custom_components.lupus.entity import device_identifier, panel_identifier
from lupus.testing import FakePanel

from .helpers import (
    FULL,
    MISSING,
    assert_translated,
    get_state,
    has_entity,
    load,
    panel_cond,
    read_all_forms,
    registry_entry,
    sensor_row,
    set_sensors,
    state_of,
    tick,
    translation_keys,
    unload,
)

BS = "binary_sensor"
DEAD = "{WEB_MSG_RSSI}\t0"
PANEL_KEYS = (
    "door_contacts",
    "backup_battery",
    "mains_power",
    "tamper",
    "radio_interference",
    "gsm_signal",
)


@pytest.fixture
def only_binary_sensor() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.BINARY_SENSOR]):
        yield


def test_platform_is_registered_and_does_not_limit_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.binary_sensor")

    assert Platform.BINARY_SENSOR in PLATFORMS
    assert module.PARALLEL_UPDATES == 0


@pytest.mark.parametrize("panel_fixture", [FULL])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_binary_sensor")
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


@pytest.mark.parametrize(
    ("key", "device_class", "category", "disabled_by"),
    [
        pytest.param("door_contacts", "opening", None, None, id="door_contacts"),
        pytest.param(
            "backup_battery",
            "battery",
            EntityCategory.DIAGNOSTIC,
            None,
            id="backup_battery",
        ),
        pytest.param(
            "mains_power", "power", EntityCategory.DIAGNOSTIC, None, id="mains_power"
        ),
        pytest.param("tamper", "tamper", EntityCategory.DIAGNOSTIC, None, id="tamper"),
        pytest.param(
            "radio_interference",
            "problem",
            EntityCategory.DIAGNOSTIC,
            None,
            id="radio_interference",
        ),
        pytest.param(
            "gsm_signal",
            "problem",
            EntityCategory.DIAGNOSTIC,
            er.RegistryEntryDisabler.INTEGRATION,
            id="gsm_signal-disabled",
        ),
    ],
)
async def test_panel_entity_registration(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    key: str,
    device_class: str,
    category: EntityCategory | None,
    disabled_by: er.RegistryEntryDisabler | None,
) -> None:
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, BS, key)

    assert registered.original_device_class == device_class
    assert registered.entity_category == category
    assert registered.disabled_by == disabled_by
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("updates", "key", "expected"),
    [
        pytest.param({}, "door_contacts", "off", id="doors-closed"),
        pytest.param({"dc_ex": 0}, "door_contacts", "on", id="doors-open"),
        pytest.param({}, "backup_battery", "off", id="battery-ok"),
        pytest.param({"battery_ok": 0}, "backup_battery", "on", id="battery-low"),
        pytest.param({}, "mains_power", "on", id="mains-present"),
        pytest.param({"ac_activation_ok": 0}, "mains_power", "off", id="mains-lost"),
        pytest.param({}, "tamper", "off", id="tamper-ok"),
        pytest.param({"tamper_ok": 0}, "tamper", "on", id="tampered"),
        pytest.param({}, "radio_interference", "off", id="no-interference"),
        pytest.param(
            {"interference_ok": 0}, "radio_interference", "on", id="interference"
        ),
        pytest.param({}, "gsm_signal", "off", id="gsm-ok"),
        pytest.param({"sig_gsm_ok": 0}, "gsm_signal", "on", id="gsm-lost"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_panel_states(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    updates: dict[str, Any],
    key: str,
    expected: str,
) -> None:
    fake_panel.set_response("panelCondGet", panel_cond(**updates))
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, BS, key) == expected
    await unload(hass, mock_config_entry)


async def test_panel_entities_follow_a_later_poll(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.set_response("panelCondGet", panel_cond(dc_ex=0, tamper_ok=0))
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, BS, "door_contacts") == "on"
    assert state_of(hass, mock_config_entry, BS, "tamper") == "on"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("key", "device_class", "disabled_by"),
    [
        pytest.param("battery", "battery", None, id="battery"),
        pytest.param("tamper", "tamper", None, id="tamper"),
        pytest.param(
            "condition", "problem", er.RegistryEntryDisabler.INTEGRATION, id="condition"
        ),
    ],
)
async def test_common_device_entity_registration(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    key: str,
    device_class: str,
    disabled_by: er.RegistryEntryDisabler | None,
) -> None:
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, BS, key, "dev-1")

    assert registered.original_device_class == device_class
    assert registered.entity_category is EntityCategory.DIAGNOSTIC
    assert registered.disabled_by == disabled_by
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("key", ["battery", "tamper", "condition"])
async def test_devices_without_the_field_get_no_entity(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, key: str
) -> None:
    """dev-2 (a power switch row) reports none of battery_ok, tamper_ok, cond_ok."""
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, BS, key, "dev-1")
    assert not has_entity(hass, mock_config_entry, BS, key, "dev-2")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("fields", "key", "expected"),
    [
        pytest.param({}, "battery", "off", id="battery-ok"),
        pytest.param({"battery_ok": 0}, "battery", "on", id="battery-low"),
        pytest.param({}, "tamper", "off", id="tamper-ok"),
        pytest.param({"tamper_ok": 0}, "tamper", "on", id="tampered"),
        pytest.param({}, "condition", "off", id="condition-ok"),
        pytest.param({"cond_ok": 0}, "condition", "on", id="condition-bad"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_common_device_states(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fields: dict[str, Any],
    key: str,
    expected: str,
) -> None:
    set_sensors(fake_panel, update={"dev-1": fields})
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, BS, key, "dev-1") == expected
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("device_type", "device_class"),
    [
        pytest.param(4, "door", id="door"),
        pytest.param(5, "moisture", id="water"),
        pytest.param(7, "safety", id="panic"),
        pytest.param(9, "motion", id="motion"),
        pytest.param(11, "smoke", id="smoke"),
        pytest.param(93, "vibration", id="shock"),
    ],
)
async def test_detector_primary_entity_takes_the_device_name_and_class(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    device_class: str,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-9", device_type)])
    await load(hass, mock_config_entry)

    primary = registry_entry(hass, mock_config_entry, BS, None, "dev-9")
    state = get_state(hass, primary.entity_id)

    assert primary.original_device_class == device_class
    assert primary.entity_category is None
    assert primary.has_entity_name is True
    assert state.attributes["friendly_name"] == "Device dev-9"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("device_type", "fields", "expected"),
    [
        pytest.param(4, {"status_ex": 0}, "off", id="door-closed"),
        pytest.param(4, {"status_ex": 1}, "on", id="door-open"),
        pytest.param(5, {"status_ex": 0, "alarm_status": 0}, "off", id="water-dry"),
        pytest.param(5, {"status_ex": 0, "alarm_status": 1}, "on", id="water-alarm"),
    ],
)
async def test_detector_primary_states(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    fields: dict[str, Any],
    expected: str,
) -> None:
    """Door: ``status_ex``; water: the alarm status (device-mapping 3)."""
    set_sensors(fake_panel, add=[sensor_row("dev-9", device_type, **fields)])
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, BS, None, "dev-9") == expected
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("alarm_status", "expected"),
    [
        pytest.param(0, "off", id="quiet"),
        pytest.param(1, "on", id="alarm"),
    ],
)
async def test_door_contact_has_an_alarm_entity(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    alarm_status: int,
    expected: str,
) -> None:
    set_sensors(fake_panel, update={"dev-1": {"alarm_status": alarm_status}})
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, BS, "alarm", "dev-1")

    assert registered.original_device_class == "safety"
    assert state_of(hass, mock_config_entry, BS, "alarm", "dev-1") == expected
    await unload(hass, mock_config_entry)


async def test_device_registry_entries(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(fake_panel, update={"dev-1": {"ver": "1.2.3"}})
    await load(hass, mock_config_entry)
    registry = dr.async_get(hass)
    panel = registry.async_get_device_by_identifier(
        panel_identifier(mock_config_entry.entry_id), mock_config_entry.entry_id
    )
    device = registry.async_get_device_by_identifier(
        device_identifier(mock_config_entry.entry_id, "dev-1"),
        mock_config_entry.entry_id,
    )
    library_device = mock_config_entry.runtime_data.panel.devices["dev-1"]

    assert panel is not None
    assert device is not None
    assert device.name == "Device 1"
    assert device.model == library_device.type.display_name
    assert library_device.version == "1.2.3"
    assert device.sw_version == library_device.version
    assert device.via_device_id == panel.id
    assert device.config_entry_id == mock_config_entry.entry_id
    await unload(hass, mock_config_entry)


async def test_unreachable_device_is_unavailable_only_for_itself_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-9", 9)])
    await load(hass, mock_config_entry)

    set_sensors(
        fake_panel, add=[sensor_row("dev-9", 9)], update={"dev-1": {"rssi": DEAD}}
    )
    await tick(hass, freezer)
    dropped = [
        state_of(hass, mock_config_entry, BS, key, "dev-1")
        for key in (None, "battery", "tamper", "alarm")
    ]
    neighbour = state_of(hass, mock_config_entry, BS, None, "dev-9")
    panel_flag = state_of(hass, mock_config_entry, BS, "tamper")

    set_sensors(fake_panel, add=[sensor_row("dev-9", 9)])
    await tick(hass, freezer)

    assert dropped == ["unavailable"] * 4
    assert neighbour != "unavailable"
    assert panel_flag != "unavailable"
    assert state_of(hass, mock_config_entry, BS, None, "dev-1") != "unavailable"
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_every_entity_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    probes = [
        (None, "dev-1"),
        ("battery", "dev-1"),
        ("tamper", None),
        ("door_contacts", None),
    ]

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = [state_of(hass, mock_config_entry, BS, k, s) for k, s in probes]
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = [state_of(hass, mock_config_entry, BS, k, s) for k, s in probes]

    assert offline == ["unavailable"] * 4
    assert "unavailable" not in online
    await unload(hass, mock_config_entry)


async def test_a_new_device_appears_without_a_reload(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    assert not has_entity(hass, mock_config_entry, BS, None, "dev-9")
    with patch(
        "custom_components.lupus.async_setup_entry",
        wraps=lupus_init.async_setup_entry,
    ) as reloads:
        set_sensors(fake_panel, add=[sensor_row("dev-9", 9)])
        await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, BS, None, "dev-9") == "off"
    assert has_entity(hass, mock_config_entry, BS, "battery", "dev-9")
    assert dr.async_get(hass).async_get_device_by_identifier(
        device_identifier(mock_config_entry.entry_id, "dev-9"),
        mock_config_entry.entry_id,
    )
    assert reloads.await_count == 0
    await unload(hass, mock_config_entry)


async def test_a_known_device_is_not_added_twice(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
) -> None:
    await load(hass, mock_config_entry)
    before = len(
        er.async_entries_for_config_entry(entity_registry, mock_config_entry.entry_id)
    )

    assert before > 0
    set_sensors(fake_panel, update={"dev-1": {"status_ex": 1}})
    await tick(hass, freezer)
    await tick(hass, freezer)

    after = len(
        er.async_entries_for_config_entry(entity_registry, mock_config_entry.entry_id)
    )
    assert after == before
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", [FULL])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_binary_sensor")
async def test_every_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    keys = translation_keys(hass, mock_config_entry, BS)

    assert set(PANEL_KEYS) <= keys
    assert_translated(BS, keys)
    await unload(hass, mock_config_entry)


NEW_DETECTORS = [
    pytest.param(12, "gas", None, None, id="gas"),
    pytest.param(13, "carbon_monoxide", None, None, id="carbon-monoxide"),
    pytest.param(14, "smoke", None, None, id="smoke-v2"),
    pytest.param(19, "safety", "glass_break", None, id="glass-break-19"),
    pytest.param(39, "safety", "glass_break", None, id="glass-break-39"),
    pytest.param(21, "safety", None, None, id="medical-alarm"),
    pytest.param(22, "safety", None, EntityCategory.DIAGNOSTIC, id="status-indicator"),
    pytest.param(45, "safety", None, EntityCategory.DIAGNOSTIC, id="siren-indoor"),
    pytest.param(23, "safety", None, EntityCategory.DIAGNOSTIC, id="siren-23"),
    pytest.param(46, "safety", None, EntityCategory.DIAGNOSTIC, id="siren-46"),
    pytest.param(58, "heat", None, None, id="heat"),
]


@pytest.mark.parametrize(
    ("device_type", "device_class", "key", "category"), NEW_DETECTORS
)
async def test_new_primary_detector_registration(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    device_class: str,
    key: str | None,
    category: EntityCategory | None,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-9", device_type)])
    await load(hass, mock_config_entry)

    primary = registry_entry(hass, mock_config_entry, BS, key, "dev-9")

    assert primary.original_device_class == device_class
    assert primary.entity_category == category
    assert primary.has_entity_name is True
    assert not has_entity(hass, mock_config_entry, BS, "alarm", "dev-9")
    await unload(hass, mock_config_entry)


def test_new_translation_keys_are_translated() -> None:
    assert_translated(BS, {"glass_break", "alarm"})


@pytest.mark.parametrize(
    ("device_type", "fields", "expected"),
    [
        pytest.param(9, {"alarm_status": 1, "status_ex": 0}, "on", id="alarm-wins"),
        pytest.param(
            9, {"alarm_status": 0, "status_ex": 1}, "off", id="alarm-not-active"
        ),
        pytest.param(
            9, {"alarm_status": MISSING, "status_ex": 1}, "on", id="fallback-active"
        ),
        pytest.param(
            9, {"alarm_status": MISSING, "status_ex": 0}, "off", id="fallback-idle"
        ),
        pytest.param(14, {"alarm_status": 1, "status_ex": 0}, "on", id="smoke-alarm"),
        pytest.param(
            12, {"alarm_status": MISSING, "status_ex": 1}, "on", id="gas-active"
        ),
        pytest.param(58, {"alarm_status": 0, "status_ex": 0}, "off", id="heat-quiet"),
        pytest.param(
            4, {"alarm_status": 1, "status_ex": 0}, "off", id="door-ignores-alarm"
        ),
        pytest.param(
            4, {"alarm_status": 0, "status_ex": 1}, "on", id="door-uses-active"
        ),
    ],
)
async def test_detector_state_uses_alarm_then_active(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    fields: dict[str, Any],
    expected: str,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-9", device_type, **fields)])
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, BS, None, "dev-9") == expected
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("device_type", "category"),
    [
        pytest.param(26, EntityCategory.DIAGNOSTIC, id="repeater"),
        pytest.param(81, None, id="smart-switch"),
    ],
)
@pytest.mark.parametrize(
    ("alarm_status", "expected"),
    [pytest.param(0, "off", id="quiet"), pytest.param(1, "on", id="alarm")],
)
async def test_repeater_and_smart_switch_only_get_an_alarm_entity(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    category: EntityCategory | None,
    alarm_status: int,
    expected: str,
) -> None:
    set_sensors(
        fake_panel,
        add=[sensor_row("dev-9", device_type, alarm_status=alarm_status)],
    )
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, BS, "alarm", "dev-9")

    assert registered.original_device_class == "safety"
    assert registered.entity_category == category
    assert not has_entity(hass, mock_config_entry, BS, None, "dev-9")
    assert state_of(hass, mock_config_entry, BS, "alarm", "dev-9") == expected
    assert_translated(BS, {"alarm"})
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", [FULL])
async def test_smart_switch_of_the_full_fixture_has_an_alarm_entity(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, BS, "alarm", "syn-13")
    assert not has_entity(hass, mock_config_entry, BS, None, "syn-13")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", ["XT2_0.0.3.5L"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_binary_sensor")
async def test_snapshot_real_xt2_capture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    """Door contacts (4), smoke detectors (11) and shock sensors (93) of a real XT2."""
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)
