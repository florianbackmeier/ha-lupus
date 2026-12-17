"""select: alarm-response settings and the outlet ``switch_mode`` (device-mapping 5)."""

import importlib.resources
import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.components.select import (
    ATTR_OPTION,
    ATTR_OPTIONS,
)
from homeassistant.components.select import DOMAIN as SELECT
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    FULL,
    assert_translated,
    fixture_json,
    get_state,
    has_entity,
    load,
    read_all_forms,
    registry_entry,
    translation_keys,
    unload,
)
from .helpers_actuators import (
    EDIT_POST,
    OPTION_SETS,
    RESPONSE_FIELDS,
    RESPONSE_FORM,
    SWITCH_SID,
    add_switch,
    eid,
    set_form,
    writes,
)

# Type 17 (keypad outdoor): response selects exist on types 7, 17, 37 and 81 only (D-29).
SID = "syn-04"
PRESENT = {
    "sresp_button_123": "panic",
    "sresp_button_456": "fire",
    "sresp_button_789": "medical",
    "sresp_emergency": "emergency",
    "sresp_button_1": "no_answer",
}
ABSENT = ["sresp_button_2", "sresp_button_3", "sresp_button_4"]


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture(autouse=True)
def only_select_platform() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.SELECT, Platform.SWITCH]):
        yield


@pytest.fixture(autouse=True)
def responses(fake_panel: FakePanel) -> None:
    set_form(fake_panel, SID, **RESPONSE_FORM)


async def ready(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await load(hass, entry)
    await read_all_forms(hass, entry)


def select_id(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str:
    return eid(hass, entry, SELECT, key, SID)


def test_platform_serialises_updates() -> None:
    from custom_components.lupus import select

    assert select.PARALLEL_UPDATES == 1


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    with patch("custom_components.lupus.PLATFORMS", [Platform.SELECT]):
        await ready(hass, mock_config_entry)
        await snapshot_platform(
            hass, entity_registry, snapshot, mock_config_entry.entry_id
        )
        await unload(hass, mock_config_entry)


@pytest.mark.parametrize("key", list(PRESENT))
async def test_registration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, key: str
) -> None:
    await ready(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SELECT, key, SID)
    assert registered.unique_id == unique_id(mock_config_entry.entry_id, SID, key)
    assert registered.translation_key == key
    assert registered.entity_category is EntityCategory.CONFIG
    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid",
    [
        pytest.param("syn-04", id="type-17"),
        pytest.param("syn-05", id="type-37"),
        pytest.param("syn-13", id="type-81"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_response_selects_exist_on_the_allowed_types(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
) -> None:
    set_form(fake_panel, sid, **RESPONSE_FORM)
    await ready(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, SELECT, "sresp_emergency", sid)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid",
    [
        pytest.param("syn-01", id="contact-4"),
        pytest.param("syn-02", id="type-5"),
        pytest.param("syn-03", id="type-9"),
        pytest.param("syn-08", id="dimmer-66"),
        pytest.param("syn-15", id="outlet-53"),
    ],
)
@pytest.mark.parametrize("key", list(PRESENT))
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_the_type_decides_so_other_devices_get_no_response_select(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
) -> None:
    """Every ssform carries the sresp fields; a smoke detector must not get selects."""
    set_form(fake_panel, sid, **RESPONSE_FORM)
    await ready(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SELECT, key, sid)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("key", ABSENT)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_no_select_for_fields_the_device_does_not_report(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, key: str
) -> None:
    await ready(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SELECT, key, SID)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_devices_without_response_fields_have_no_response_select(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SELECT, "sresp_emergency", "syn-02")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("key", "state"), list(PRESENT.items()))
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_state_is_the_option_of_the_panel_value(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, key: str, state: str
) -> None:
    await ready(hass, mock_config_entry)

    assert get_state(hass, select_id(hass, mock_config_entry, key)).state == state
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "key", [pytest.param(k, id=k) for k in OPTION_SETS if k not in ABSENT]
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_option_sets(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, key: str
) -> None:
    await ready(hass, mock_config_entry)

    options = get_state(hass, select_id(hass, mock_config_entry, key)).attributes[
        ATTR_OPTIONS
    ]
    assert sorted(options) == sorted(OPTION_SETS[key])
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("field", "key", "value"),
    [
        pytest.param("sresp_panic", "sresp_button_123", 4, id="4-unlisted"),
        pytest.param("sresp_panic", "sresp_button_123", 0, id="0-not-offered-123"),
        pytest.param("sresp_fire", "sresp_button_456", 3, id="3-not-offered-456"),
        pytest.param("sresp_button_1", "sresp_button_1", 3, id="3-not-offered-b1"),
        pytest.param("sresp_emergency", "sresp_emergency", 116, id="116-gap"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_value_outside_the_option_set_is_unknown(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    field: str,
    key: str,
    value: int,
) -> None:
    set_form(fake_panel, SID, **{field: value})
    await ready(hass, mock_config_entry)

    assert get_state(hass, select_id(hass, mock_config_entry, key)).state == "unknown"
    await unload(hass, mock_config_entry)


async def choose(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call(
        SELECT,
        "select_option",
        {"entity_id": entity_id, ATTR_OPTION: option},
        blocking=True,
    )


OPTION_CASES = [
    pytest.param(key, option, value, id=f"{key}-{option}")
    for key, option, value in [
        ("sresp_button_123", "doorbell", 3),
        ("sresp_button_123", "burglar", 5),
        ("sresp_button_456", "sensor_event_1", 100),
        ("sresp_button_789", "sensor_event_16", 115),
        ("sresp_emergency", "scene_1", 150),
        ("sresp_emergency", "scene_16", 165),
        ("sresp_button_1", "no_answer", 0),
        ("sresp_button_1", "emergency_silent", 15),
        ("sresp_button_123", "gas", 18),
        ("sresp_button_123", "heat", 19),
        ("sresp_button_456", "co", 13),
    ]
]


@pytest.mark.parametrize(("key", "option", "value"), OPTION_CASES)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_selecting_writes_the_merged_form_and_shows_the_option(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    key: str,
    option: str,
    value: int,
) -> None:
    """Exactly one ``deviceEditPost`` with the whole form and only this field changed."""
    await ready(hass, mock_config_entry)
    entity_id = select_id(hass, mock_config_entry, key)
    field = RESPONSE_FIELDS[key]
    served = fixture_json(FULL, f"deviceEditGet__{SID}")["forms"]["ssform"]
    expected = {k: str(v) for k, v in (served | RESPONSE_FORM).items()}

    await choose(hass, entity_id, option)

    [(method, endpoint, form)] = writes(fake_panel)
    assert (method, endpoint) == ("POST", EDIT_POST)
    assert form == expected | {field: str(value)}
    assert get_state(hass, entity_id).state == option
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("key", "option"),
    [
        pytest.param("sresp_button_456", "doorbell", id="doorbell-not-in-456"),
        pytest.param("sresp_button_789", "doorbell", id="doorbell-not-in-789"),
        pytest.param("sresp_button_123", "no_answer", id="no-answer-not-in-123"),
        pytest.param("sresp_emergency", "no_answer", id="no-answer-not-in-emergency"),
        pytest.param("sresp_button_1", "doorbell", id="doorbell-not-in-button-1"),
        pytest.param("sresp_button_123", "scene_17", id="unknown-option"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_an_option_outside_the_set_is_refused_and_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    key: str,
    option: str,
) -> None:
    await ready(hass, mock_config_entry)

    with pytest.raises(ServiceValidationError):
        await choose(hass, select_id(hass, mock_config_entry, key), option)

    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_failed_write_raises_command_failed_and_keeps_the_state(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
) -> None:
    await ready(hass, mock_config_entry)
    entity_id = select_id(hass, mock_config_entry, "sresp_button_123")
    {
        "rejected": lambda: fake_panel.write_result(0, endpoint="deviceEditPost"),
        "http-500": lambda: fake_panel.fail_endpoint("deviceEditPost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await choose(hass, entity_id, "burglar")

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    assert get_state(hass, entity_id).state == "panic"
    await unload(hass, mock_config_entry)


def mode_id(hass: HomeAssistant, entry: MockConfigEntry, sid: str = SWITCH_SID) -> str:
    return eid(hass, entry, SELECT, "switch_mode", sid)


def always_off(panel: FakePanel, value: int | None, sid: str = SWITCH_SID) -> None:
    """Set (or with None remove) ``always_off`` in the PSS row and the settings form."""
    pss = fixture_json(FULL, "deviceListPSSGet")
    form = fixture_json(FULL, f"deviceEditGet__{sid}")
    for document in (
        form["forms"]["ssform"],
        *(row for row in pss["pssrows"] if row["id"] == sid),
    ):
        document.pop("always_off", None)
        document.update({} if value is None else {"always_off": value})
    panel.set_response("deviceListPSSGet", pss)
    panel.set_response("deviceEditGet", form, device_id=sid)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_switch_mode_registration_and_default_state(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    registered = registry_entry(
        hass, mock_config_entry, SELECT, "switch_mode", SWITCH_SID
    )
    state = get_state(hass, registered.entity_id)
    assert registered.unique_id == unique_id(
        mock_config_entry.entry_id, SWITCH_SID, "switch_mode"
    )
    assert registered.entity_category is EntityCategory.CONFIG
    assert state.state == "switch"
    assert sorted(state.attributes[ATTR_OPTIONS]) == ["push_button", "switch"]
    await unload(hass, mock_config_entry)


async def test_switch_mode_is_disabled_by_default(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    registered = registry_entry(
        hass, mock_config_entry, SELECT, "switch_mode", SWITCH_SID
    )
    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_always_off_true_is_push_button(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    always_off(fake_panel, 1)
    await ready(hass, mock_config_entry)

    assert get_state(hass, mode_id(hass, mock_config_entry)).state == "push_button"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_no_switch_mode_without_always_off(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    always_off(fake_panel, None)
    await ready(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SELECT, "switch_mode", SWITCH_SID)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid",
    [
        pytest.param("syn-08", id="dimmer-66"),
        pytest.param("syn-14", id="meter-50"),
        pytest.param("syn-01", id="contact-4"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_switch_mode_only_for_outlet_types(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str
) -> None:
    """These carry ``always_off`` in the full fixture but are not types 24/48/53."""
    await ready(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, SELECT, "switch_mode", sid)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "device_type", [pytest.param(24, id="type-24"), pytest.param(48, id="type-48")]
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_switch_mode_for_relay_and_meter_switch(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
) -> None:
    add_switch(fake_panel, "syn-extra", device_type, zone=20)
    await ready(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, SELECT, "switch_mode", "syn-extra")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("option", "raw", "start"),
    [
        pytest.param("push_button", "1", 0, id="to-push-button"),
        pytest.param("switch", "0", 1, id="to-switch"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_switch_mode_writes_always_off(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    option: str,
    raw: str,
    start: int,
) -> None:
    always_off(fake_panel, start)
    await ready(hass, mock_config_entry)

    await choose(hass, mode_id(hass, mock_config_entry), option)

    [(method, endpoint, form)] = writes(fake_panel)
    assert (method, endpoint) == ("POST", EDIT_POST)
    assert form["id"] == SWITCH_SID
    assert form["always_off"] == raw
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_switch_mode_failure_raises_command_failed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
) -> None:
    await ready(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0, endpoint="deviceEditPost"),
        "http-500": lambda: fake_panel.fail_endpoint("deviceEditPost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await choose(hass, mode_id(hass, mock_config_entry), "push_button")

    assert error.value.translation_key == "command_failed"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_names_and_option_states_are_translated(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    language: str,
) -> None:
    await ready(hass, mock_config_entry)
    registry = er.async_get(hass)
    selects = [
        e
        for e in er.async_entries_for_config_entry(registry, mock_config_entry.entry_id)
        if e.domain == SELECT
    ]
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    entity: dict[str, Any] = json.loads((folder / f"{language}.json").read_text())[
        "entity"
    ]["select"]

    missing = {
        (e.translation_key, option)
        for e in selects
        for option in get_state(hass, e.entity_id).attributes[ATTR_OPTIONS]
        if option not in entity.get(str(e.translation_key), {}).get("state", {})
    }
    assert {e.translation_key for e in selects} >= set(PRESENT) | {"switch_mode"}
    assert missing == set()
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_translation_names_exist_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    assert_translated(SELECT, translation_keys(hass, mock_config_entry, SELECT))
    await unload(hass, mock_config_entry)
