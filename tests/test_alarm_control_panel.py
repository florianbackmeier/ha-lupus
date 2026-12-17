"""alarm_control_panel: states (device-mapping 1.1), commands, code, pending state."""

import hashlib
import importlib
import json
import threading
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntityFeature as Feature,
)
from homeassistant.components.alarm_control_panel.const import DATA_COMPONENT
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.code import hash_code
from custom_components.lupus.entity import panel_identifier, unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    FULL,
    assert_translated,
    entries,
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

ACP = "alarm_control_panel"
CODE = "1234"
ALL_MODES = (
    Feature.ARM_AWAY | Feature.ARM_HOME | Feature.ARM_NIGHT | Feature.ARM_CUSTOM_BYPASS
)
PANEL_COND_POST = "/action/panelCondPost"
STATE_BY_MODE = {
    0: "disarmed",
    1: "armed_away",
    2: "armed_home",
    3: "armed_night",
    4: "armed_custom_bypass",
}


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
def only_alarm_panel() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.ALARM_CONTROL_PANEL]):
        yield


def eid(hass: HomeAssistant, entry: MockConfigEntry, area: int) -> str:
    return registry_entry(hass, entry, ACP, f"area_{area}").entity_id


def writes(panel: FakePanel) -> list[tuple[str, str, dict[str, str]]]:
    return [(w.method, w.endpoint, w.form) for w in panel.writes]


async def call(hass: HomeAssistant, service: str, entity_id: str, **data: str) -> None:
    await hass.services.async_call(
        ACP, service, {"entity_id": entity_id, **data}, blocking=True
    )


def test_platform_is_registered_and_serialises_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.alarm_control_panel")

    assert {
        Platform.ALARM_CONTROL_PANEL,
        Platform.BINARY_SENSOR,
        Platform.SENSOR,
        Platform.EVENT,
    } <= set(PLATFORMS)
    assert module.PARALLEL_UPDATES == 1


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_alarm_panel")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Area 1 disarmed, area 2 armed and triggered (fixture note)."""
    await load(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)


async def test_entities_belong_to_the_panel_device_with_stable_unique_ids(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    panel_device = dr.async_get(hass).async_get_device_by_identifier(
        panel_identifier(mock_config_entry.entry_id), mock_config_entry.entry_id
    )
    area_1 = registry_entry(hass, mock_config_entry, ACP, "area_1")
    area_2 = registry_entry(hass, mock_config_entry, ACP, "area_2")

    assert panel_device is not None
    assert area_1.unique_id == unique_id(mock_config_entry.entry_id, "area_1", "alarm")
    assert area_2.unique_id == unique_id(mock_config_entry.entry_id, "area_2", "alarm")
    assert area_1.device_id == area_2.device_id == panel_device.id
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("area", "state"),
    [
        pytest.param(1, "disarmed", id="area-1-disarmed"),
        pytest.param(2, "triggered", id="area-2-armed-and-triggered"),
    ],
)
async def test_full_fixture_states(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, area: int, state: str
) -> None:
    await load(hass, mock_config_entry)

    assert get_state(hass, eid(hass, mock_config_entry, area)).state == state
    await unload(hass, mock_config_entry)


def expected(area: int, mode: int, alarm_ex: int) -> str:
    """device-mapping 1.1: alarm_ex names the area in alarm, in any mode."""
    return "triggered" if alarm_ex == area else STATE_BY_MODE[mode]


TRIGGER_MATRIX = [
    pytest.param(
        area,
        mode,
        alarm_ex,
        id=f"area{area}-mode{mode}-alarm_ex{alarm_ex}",
    )
    for area in (1, 2)
    for mode in range(5)
    for alarm_ex in range(3)
]


@pytest.mark.parametrize(("area", "mode", "alarm_ex"), TRIGGER_MATRIX)
async def test_triggered_matrix(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    area: int,
    mode: int,
    alarm_ex: int,
) -> None:
    """(mode 0-4) x (alarm_ex 0/1/2) x (area 1/2); the other area stays disarmed."""
    modes = {1: 0, 2: 0, area: mode}
    fake_panel.set_response(
        "panelCondGet",
        panel_cond(FULL, mode_a1=modes[1], mode_a2=modes[2], alarm_ex=alarm_ex),
    )
    await load(hass, mock_config_entry)

    assert [
        get_state(hass, eid(hass, mock_config_entry, 1)).state,
        get_state(hass, eid(hass, mock_config_entry, 2)).state,
    ] == [expected(1, modes[1], alarm_ex), expected(2, modes[2], alarm_ex)]
    await unload(hass, mock_config_entry)


REMAP = {"home1": "armed_night", "home2": "armed_home", "home3": "armed_vacation"}


@pytest.mark.parametrize(
    ("options", "mode", "state"),
    [
        pytest.param({}, 2, "armed_home", id="default-home1"),
        pytest.param({}, 3, "armed_night", id="default-home2"),
        pytest.param({}, 4, "armed_custom_bypass", id="default-home3"),
        pytest.param(REMAP, 2, "armed_night", id="remapped-home1"),
        pytest.param(REMAP, 3, "armed_home", id="remapped-home2"),
        pytest.param(REMAP, 4, "armed_vacation", id="remapped-home3"),
    ],
)
async def test_option_mapping_of_home_modes(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    options: dict[str, str],
    mode: int,
    state: str,
) -> None:
    fake_panel.set_response("panelCondGet", panel_cond(FULL, mode_a1=mode))
    await load(hass, mock_config_entry, options)

    assert get_state(hass, eid(hass, mock_config_entry, 1)).state == state
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("options", "features"),
    [
        pytest.param({}, ALL_MODES, id="defaults"),
        pytest.param(
            REMAP,
            Feature.ARM_AWAY
            | Feature.ARM_HOME
            | Feature.ARM_NIGHT
            | Feature.ARM_VACATION,
            id="remapped",
        ),
        pytest.param(
            {"home1": "armed_home", "home2": "hidden", "home3": "hidden"},
            Feature.ARM_AWAY | Feature.ARM_HOME,
            id="hidden",
        ),
    ],
)
async def test_supported_features_follow_the_options(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    options: dict[str, str],
    features: Feature,
) -> None:
    await load(hass, mock_config_entry, options)

    for area in (1, 2):
        state = get_state(hass, eid(hass, mock_config_entry, area))
        assert state.attributes["supported_features"] == features
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "service",
    [
        pytest.param("alarm_arm_night", id="night"),
        pytest.param("alarm_arm_custom_bypass", id="custom-bypass"),
    ],
)
async def test_hidden_mode_is_refused_and_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
) -> None:
    """Core's feature gate rejects the call (ServiceNotSupported is a
    ServiceValidationError); ``mode_hidden`` is only reachable from the entity method."""
    options = {"home1": "armed_home", "home2": "hidden", "home3": "hidden"}
    await load(hass, mock_config_entry, options)

    with pytest.raises(ServiceValidationError):
        await call(hass, service, eid(hass, mock_config_entry, 1))

    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


AREA_2_SIGNALS = (
    "area 2 is in use when a device has area 2 or area 2 is not disarmed (VERIFY)"
)


@pytest.mark.parametrize("panel_fixture", ["synthetic_xt2"])
async def test_area_2_is_absent_while_unused(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The default fixture has only area-1 devices and both areas disarmed."""
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, ACP, "area_1")
    assert not has_entity(hass, mock_config_entry, ACP, "area_2")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", ["synthetic_xt2"])
async def test_area_2_appears_when_it_is_armed_and_stays(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.set_response("panelCondGet", panel_cond(mode_a2=1))
    await tick(hass, freezer)
    assert state_of(hass, mock_config_entry, ACP, "area_2") == "armed_away"

    fake_panel.set_response("panelCondGet", panel_cond(mode_a2=0))
    await tick(hass, freezer)
    assert state_of(hass, mock_config_entry, ACP, "area_2") == "disarmed"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", ["synthetic_xt2"])
async def test_area_2_appears_when_a_device_uses_it(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    assert not has_entity(hass, mock_config_entry, ACP, "area_2")

    set_sensors(fake_panel, add=[sensor_row("dev-9", 4, area=2)])
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, ACP, "area_2") == "disarmed"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "area", "mode"),
    [
        pytest.param("alarm_arm_away", 1, "1", id="arm-away-1"),
        pytest.param("alarm_arm_home", 1, "2", id="arm-home-1"),
        pytest.param("alarm_arm_night", 1, "3", id="arm-night-1"),
        pytest.param("alarm_arm_custom_bypass", 1, "4", id="arm-custom-bypass-1"),
        pytest.param("alarm_disarm", 2, "0", id="disarm-2"),
        pytest.param("alarm_arm_away", 2, "1", id="arm-away-2"),
        pytest.param("alarm_arm_home", 2, "2", id="arm-home-2"),
    ],
)
async def test_commands_send_exactly_one_panel_cond_post(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    area: int,
    mode: str,
) -> None:
    """API reference 6: ``panelCondPost`` ``area=<1|2>&mode=<0..4>``."""
    await load(hass, mock_config_entry)

    await call(hass, service, eid(hass, mock_config_entry, area))

    assert writes(fake_panel) == [
        ("POST", PANEL_COND_POST, {"area": str(area), "mode": mode})
    ]
    await unload(hass, mock_config_entry)


async def test_remapped_vacation_sends_the_home_mode_it_stands_for(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, REMAP)

    await call(hass, "alarm_arm_vacation", eid(hass, mock_config_entry, 1))

    assert writes(fake_panel) == [("POST", PANEL_COND_POST, {"area": "1", "mode": "4"})]
    await unload(hass, mock_config_entry)


async def test_arm_is_shown_at_once_with_pending_mode_then_confirmed_by_the_panel(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, 1)

    await call(hass, "alarm_arm_away", entity_id)
    pending = get_state(hass, entity_id)
    await tick(hass, freezer)
    confirmed = get_state(hass, entity_id)

    assert pending.state == "armed_away"
    assert pending.attributes["pending_mode"] == "armed_away"
    assert confirmed.state == "armed_away"
    assert "pending_mode" not in confirmed.attributes
    await unload(hass, mock_config_entry)


async def test_unconfirmed_write_holds_then_reverts_after_the_hold_window(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Hold window defaults to 10 s (D-8). The panel accepts but never applies."""
    await load(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, 1)
    fake_panel.write_result(1)

    await call(hass, "alarm_arm_away", entity_id)
    await tick(hass, freezer, 2)
    held = get_state(hass, entity_id)
    await tick(hass, freezer, 9)
    reverted = get_state(hass, entity_id)

    assert held.state == "armed_away"
    assert held.attributes["pending_mode"] == "armed_away"
    assert reverted.state == "disarmed"
    assert "pending_mode" not in reverted.attributes
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_command_raises_a_translated_error_and_shows_no_pending_state(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, 1)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("panelCondPost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, "alarm_arm_away", entity_id)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    state = get_state(hass, entity_id)
    assert state.state == "disarmed"
    assert "pending_mode" not in state.attributes
    await unload(hass, mock_config_entry)


async def test_without_a_stored_code_none_is_needed(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, 2)

    state = get_state(hass, entity_id)
    await call(hass, "alarm_disarm", entity_id)

    assert state.attributes["code_format"] is None
    assert len(fake_panel.writes) == 1
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "code"),
    [
        pytest.param("alarm_disarm", None, id="disarm-missing"),
        pytest.param("alarm_disarm", "9999", id="disarm-wrong"),
        pytest.param("alarm_arm_away", "9999", id="arm-wrong"),
    ],
)
async def test_stored_code_refuses_missing_or_wrong_codes_and_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    code: str | None,
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    data = {} if code is None else {"code": code}

    with pytest.raises(ServiceValidationError) as error:
        await call(hass, service, eid(hass, mock_config_entry, 2), **data)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "invalid_code"
    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "code"),
    [
        pytest.param("alarm_arm_away", None, id="arm-missing"),
        pytest.param("alarm_arm_home", "", id="arm-home-empty"),
    ],
)
async def test_arm_without_a_code_is_refused_by_core_before_the_entity(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    code: str | None,
) -> None:
    """Core's final ``check_code_arm_required`` runs first when a code is required."""
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    data = {} if code is None else {"code": code}

    with pytest.raises(ServiceValidationError) as error:
        await call(hass, service, eid(hass, mock_config_entry, 2), **data)

    assert error.value.translation_domain == "alarm_control_panel"
    assert error.value.translation_key == "code_arm_required"
    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


async def test_code_arm_required_only_with_a_stored_code(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    state = get_state(hass, eid(hass, mock_config_entry, 1))

    assert state.attributes["code_arm_required"] is False
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "mode"),
    [
        pytest.param("alarm_disarm", "0", id="disarm"),
        pytest.param("alarm_arm_away", "1", id="arm"),
    ],
)
async def test_stored_code_accepts_the_right_code(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    mode: str,
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    entity_id = eid(hass, mock_config_entry, 1)

    state = get_state(hass, entity_id)
    await call(hass, service, entity_id, code=CODE)

    assert state.attributes["code_format"] == "number"
    assert state.attributes["code_arm_required"] is True
    assert writes(fake_panel) == [
        ("POST", PANEL_COND_POST, {"area": "1", "mode": mode})
    ]
    await unload(hass, mock_config_entry)


async def test_the_code_never_appears_in_states_or_requests(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    entity_id = eid(hass, mock_config_entry, 1)

    await call(hass, "alarm_arm_away", entity_id, code=CODE)

    assert CODE not in json.dumps(get_state(hass, entity_id).as_dict(), default=str)
    assert CODE not in repr(fake_panel.request_log)
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_both_areas_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = [state_of(hass, mock_config_entry, ACP, f"area_{n}") for n in (1, 2)]
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = [state_of(hass, mock_config_entry, ACP, f"area_{n}") for n in (1, 2)]

    assert offline == ["unavailable", "unavailable"]
    assert online == ["disarmed", "triggered"]
    await unload(hass, mock_config_entry)


async def test_every_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    assert_translated(ACP, translation_keys(hass, mock_config_entry, ACP))
    assert entries(hass, mock_config_entry, ACP)
    await unload(hass, mock_config_entry)


HIDDEN_HOME1 = {
    "home1": "hidden",
    "home2": "armed_home",
    "home3": "armed_custom_bypass",
}
HIDDEN_HOME2 = {
    "home1": "armed_home",
    "home2": "hidden",
    "home3": "armed_custom_bypass",
}
HIDDEN_HOME3 = {"home1": "armed_home", "home2": "armed_night", "home3": "hidden"}


@pytest.mark.parametrize(
    ("options", "mode", "state"),
    [
        pytest.param(HIDDEN_HOME1, 2, "armed_home", id="home1-hidden-active"),
        pytest.param(
            {"home1": "hidden", "home2": "armed_night", "home3": "armed_custom_bypass"},
            2,
            "armed_home",
            id="home1-hidden-active-state-free",
        ),
        pytest.param(HIDDEN_HOME2, 3, "armed_night", id="home2-hidden-active"),
        pytest.param(HIDDEN_HOME3, 4, "armed_custom_bypass", id="home3-hidden-active"),
    ],
)
async def test_a_hidden_home_mode_that_is_active_shows_its_slot_default(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    options: dict[str, str],
    mode: int,
    state: str,
) -> None:
    """A mode armed at the panel itself must not read ``unknown`` just because hidden."""
    fake_panel.set_response("panelCondGet", panel_cond(FULL, mode_a1=mode))
    await load(hass, mock_config_entry, options)

    assert get_state(hass, eid(hass, mock_config_entry, 1)).state == state
    await unload(hass, mock_config_entry)


ONLY_HOME1_HIDDEN = {
    "home1": "hidden",
    "home2": "armed_night",
    "home3": "armed_custom_bypass",
}


@pytest.mark.parametrize(
    ("method", "options"),
    [
        pytest.param("async_alarm_arm_home", ONLY_HOME1_HIDDEN, id="home1"),
        pytest.param("async_alarm_arm_night", HIDDEN_HOME2, id="home2"),
        pytest.param("async_alarm_arm_custom_bypass", HIDDEN_HOME3, id="home3"),
    ],
)
async def test_arming_a_hidden_mode_raises_mode_hidden_and_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    method: str,
    options: dict[str, str],
) -> None:
    """Core's feature gate hides the service, so the entity method is called directly."""
    await load(hass, mock_config_entry, options)
    entity = hass.data[DATA_COMPONENT].get_entity(eid(hass, mock_config_entry, 1))
    assert entity is not None

    with pytest.raises(ServiceValidationError) as error:
        await getattr(entity, method)()

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "mode_hidden"
    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("key", ["mode_hidden", "code_locked", "invalid_code"])
def test_code_and_mode_exceptions_are_translated(language: str, key: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    exceptions = json.loads((folder / f"{language}.json").read_text())["exceptions"]

    assert exceptions[key]["message"].strip()


@pytest.mark.parametrize(
    "service",
    [
        pytest.param("alarm_disarm", id="disarm"),
        pytest.param("alarm_arm_away", id="arm"),
    ],
)
async def test_the_code_is_verified_off_the_event_loop(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, service: str
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    loop_thread = threading.get_ident()
    real = hashlib.pbkdf2_hmac
    threads: list[int] = []

    def spy(*args: Any, **kwargs: Any) -> bytes:
        threads.append(threading.get_ident())
        return real(*args, **kwargs)

    with patch("hashlib.pbkdf2_hmac", side_effect=spy):
        await call(hass, service, eid(hass, mock_config_entry, 2), code=CODE)
        with pytest.raises(ServiceValidationError):
            await call(hass, service, eid(hass, mock_config_entry, 2), code="9999")

    assert len(threads) == 2
    assert loop_thread not in threads
    await unload(hass, mock_config_entry)


async def wrong(hass: HomeAssistant, entry: MockConfigEntry, service: str) -> None:
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, service, eid(hass, entry, 2), code="9999")
    assert error.value.translation_key == "invalid_code"


async def locked(
    hass: HomeAssistant, entry: MockConfigEntry, service: str = "alarm_disarm"
) -> None:
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, service, eid(hass, entry, 2), code=CODE)
    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "code_locked"


async def test_three_wrong_codes_lock_the_code_for_30_seconds(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})

    await wrong(hass, mock_config_entry, "alarm_disarm")
    await wrong(hass, mock_config_entry, "alarm_arm_away")
    await wrong(hass, mock_config_entry, "alarm_disarm")
    await locked(hass, mock_config_entry)
    await locked(hass, mock_config_entry, "alarm_arm_away")
    freezer.tick(timedelta(seconds=29))
    await locked(hass, mock_config_entry)
    assert fake_panel.writes == []

    freezer.tick(timedelta(seconds=2))
    await call(hass, "alarm_disarm", eid(hass, mock_config_entry, 2), code=CODE)

    assert writes(fake_panel) == [("POST", PANEL_COND_POST, {"area": "2", "mode": "0"})]
    await unload(hass, mock_config_entry)


async def test_two_wrong_codes_do_not_lock(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})

    await wrong(hass, mock_config_entry, "alarm_disarm")
    await wrong(hass, mock_config_entry, "alarm_disarm")
    await call(hass, "alarm_disarm", eid(hass, mock_config_entry, 2), code=CODE)

    assert len(fake_panel.writes) == 1
    await unload(hass, mock_config_entry)


async def test_a_correct_code_resets_the_failure_counter(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})

    await wrong(hass, mock_config_entry, "alarm_disarm")
    await wrong(hass, mock_config_entry, "alarm_disarm")
    await call(hass, "alarm_disarm", eid(hass, mock_config_entry, 2), code=CODE)
    await wrong(hass, mock_config_entry, "alarm_disarm")
    await wrong(hass, mock_config_entry, "alarm_disarm")
    await call(hass, "alarm_disarm", eid(hass, mock_config_entry, 2), code=CODE)

    assert len(fake_panel.writes) == 2
    await unload(hass, mock_config_entry)


async def test_each_further_failure_doubles_the_lock(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    for _ in range(3):
        await wrong(hass, mock_config_entry, "alarm_disarm")
    freezer.tick(timedelta(seconds=31))

    await wrong(hass, mock_config_entry, "alarm_disarm")  # fourth failure: 60 s
    freezer.tick(timedelta(seconds=59))
    await locked(hass, mock_config_entry)
    freezer.tick(timedelta(seconds=2))
    await wrong(hass, mock_config_entry, "alarm_disarm")  # fifth failure: 120 s
    freezer.tick(timedelta(seconds=119))
    await locked(hass, mock_config_entry)
    freezer.tick(timedelta(seconds=2))
    await call(hass, "alarm_disarm", eid(hass, mock_config_entry, 2), code=CODE)

    assert len(fake_panel.writes) == 1
    await unload(hass, mock_config_entry)


async def test_the_lock_is_capped_at_fifteen_minutes(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    for _ in range(8):  # locks of 30, 60, 120, 240, 480, 900 (capped) seconds
        await wrong(hass, mock_config_entry, "alarm_disarm")
        freezer.tick(timedelta(hours=1))

    await wrong(hass, mock_config_entry, "alarm_disarm")  # uncapped: 1920 s
    freezer.tick(timedelta(seconds=899))
    await locked(hass, mock_config_entry)
    freezer.tick(timedelta(seconds=2))
    await call(hass, "alarm_disarm", eid(hass, mock_config_entry, 2), code=CODE)

    assert len(fake_panel.writes) == 1
    await unload(hass, mock_config_entry)


async def test_the_lock_is_per_entry(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code(CODE)})
    other_panel = FakePanel(fixture=FULL, username="user", password="pass")
    await other_panel.start()
    other = MockConfigEntry(
        domain=DOMAIN,
        entry_id="01LUPUSOTHERENTRY0000000B",
        data=mock_config_entry.data | {"host": other_panel.host},
    )
    await load(hass, other, {"code": hash_code(CODE)})
    for _ in range(3):
        await wrong(hass, mock_config_entry, "alarm_disarm")

    await call(hass, "alarm_disarm", eid(hass, other, 2), code=CODE)

    assert len(other_panel.writes) == 1
    await unload(hass, other)
    await unload(hass, mock_config_entry)
    await other_panel.stop()
