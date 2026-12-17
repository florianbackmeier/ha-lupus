"""climate: radiator thermostat type 79 and its valve sensor (device-mapping 4)."""

import asyncio
import importlib
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.climate import ClimateEntityFeature, HVACAction, HVACMode
from homeassistant.components.climate.const import DATA_COMPONENT
from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from syrupy.assertion import SnapshotAssertion
from syrupy.filters import props

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import FULL, get_state, load, set_sensors, tick, unload
from .helpers_actuators import advance
from .helpers_devices import (
    THERMO_POST,
    THERMOSTAT,
    call,
    device_of,
    entity_id,
    finish_call,
    registered,
    start_call,
    writes,
)

CLIMATE = "climate"
KEY = "thermostat"
REQUIRED_FEATURES = (
    ClimateEntityFeature.TARGET_TEMPERATURE
    | ClimateEntityFeature.PRESET_MODE
    | ClimateEntityFeature.TURN_ON
    | ClimateEntityFeature.TURN_OFF
)
AUTO = "{WEB_MSG_TRV_AUTO}"
MANUAL = "{WEB_MSG_TRV_MANUAL}"
OFF = "{WEB_MSG_TRV_OFF}"


def status(mode: str, valve: int = 35, setpoint: str = "21.0") -> str:
    parts = [
        mode,
        "{WEB_MSG_TRV_VALVE}",
        str(valve),
        "{WEB_MSG_TRV_SETPOINT}",
        setpoint,
    ]
    return " ".join([p for p in parts if p] + ["{WEB_MSG_TS_DEGREE}", "20.5"])


def with_status(panel: FakePanel, text: str) -> None:
    set_sensors(panel, FULL, update={THERMOSTAT: {"status": text}})


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
def only_climate() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.CLIMATE]):
        yield


def climate_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    return entity_id(hass, entry, CLIMATE, THERMOSTAT, KEY)


def test_platform_is_registered_and_does_not_serialise_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.climate")

    assert Platform.CLIMATE in PLATFORMS
    # 0, not 1: the setpoint is debounced in the library; a semaphore held during
    # the 500 ms flush would turn rapid calls into one write each.
    assert module.PARALLEL_UPDATES == 0


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_climate")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    # Home Assistant 2026.11 does not store ``temperature_unit`` in the registry
    # capabilities and newer versions do, so the key is left out of the comparison.
    version_dependent = props("temperature_unit")
    for entry in er.async_entries_for_config_entry(
        entity_registry, mock_config_entry.entry_id
    ):
        assert entry == snapshot(
            name=f"{entry.entity_id}-entry", exclude=version_dependent
        )
        assert get_state(hass, entry.entity_id) == snapshot(
            name=f"{entry.entity_id}-state", exclude=version_dependent
        )
    await unload(hass, mock_config_entry)


async def test_registration_of_the_thermostat(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, CLIMATE, THERMOSTAT, KEY)

    assert reg.unique_id == unique_id(mock_config_entry.entry_id, THERMOSTAT, KEY)
    assert reg.device_id == device_of(hass, mock_config_entry, THERMOSTAT)
    assert reg.original_name is None
    assert reg.entity_category is None
    assert reg.disabled_by is None
    await unload(hass, mock_config_entry)


async def test_full_fixture_attributes(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """syn-12: schedule mode, valve 35 %, setpoint 21.0, room 20.5 (form 2100)."""
    await load(hass, mock_config_entry)

    state = get_state(hass, climate_id(hass, mock_config_entry))
    attributes = state.attributes

    assert state.state == HVACMode.HEAT
    assert attributes["hvac_action"] == HVACAction.HEATING
    assert attributes["preset_mode"] == "schedule"
    assert attributes["current_temperature"] == 20.5
    assert attributes["temperature"] == 21.0
    assert attributes["target_temp_step"] == 0.5
    assert attributes["min_temp"] == 5
    assert attributes["max_temp"] == 30
    assert set(attributes["hvac_modes"]) == {HVACMode.HEAT, HVACMode.OFF}
    assert attributes["preset_modes"] == ["schedule", "manual"]
    assert attributes["supported_features"] & REQUIRED_FEATURES == REQUIRED_FEATURES
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("text", "mode", "action", "preset"),
    [
        pytest.param(status(AUTO, 35), "heat", "heating", "schedule", id="auto-valve"),
        pytest.param(
            status(MANUAL, 10), "heat", "heating", "manual", id="manual-valve"
        ),
        pytest.param(status(AUTO, 0), "heat", "idle", "schedule", id="valve-closed"),
        pytest.param(status(OFF + " " + MANUAL, 0), "off", "off", "manual", id="off"),
        pytest.param(
            status(OFF + " " + MANUAL, 40), "off", "off", "manual", id="off-valve"
        ),
        pytest.param(status("", 35), "heat", "heating", None, id="unknown-preset"),
    ],
)
async def test_state_follows_the_status_text(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    text: str,
    mode: str,
    action: str,
    preset: str | None,
) -> None:
    with_status(fake_panel, text)
    await load(hass, mock_config_entry)

    state = get_state(hass, climate_id(hass, mock_config_entry))

    assert state.state == mode
    assert state.attributes["hvac_action"] == action
    assert state.attributes.get("preset_mode") == preset
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("celsius", "raw"),
    [
        pytest.param(21.5, "2150", id="exact-step"),
        pytest.param(21.3, "2150", id="rounds-to-half-first"),
        pytest.param(21.8, "2200", id="rounds-up"),
        pytest.param(5, "500", id="minimum"),
        pytest.param(30, "3000", id="maximum"),
    ],
)
async def test_set_temperature_is_debounced_then_posts_hundredths(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    celsius: float,
    raw: str,
) -> None:
    """API reference 6: ``act=t_setpoint&thermo_setpoint=<trunc(100*round(2*C)/2)>``."""
    await load(hass, mock_config_entry)

    task = await start_call(
        hass, CLIMATE, "set_temperature", climate_id(hass, mock_config_entry),
        temperature=celsius,
    )  # fmt: skip
    before = writes(fake_panel)
    await finish_call(hass, freezer, task)

    assert before == []
    assert writes(fake_panel) == [
        (
            "POST",
            THERMO_POST,
            {"id": THERMOSTAT, "act": "t_setpoint", "thermo_setpoint": raw},
        )
    ]
    await unload(hass, mock_config_entry)


async def test_rapid_set_temperature_calls_send_only_the_last_value(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)

    tasks = [
        await start_call(hass, CLIMATE, "set_temperature", target, temperature=celsius)
        for celsius in (22.0, 22.5, 23.0)
    ]
    await advance(hass, freezer, 3)
    for task in tasks:  # never await: serialised calls would wait forever
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    assert writes(fake_panel) == [
        (
            "POST",
            THERMO_POST,
            {"id": THERMOSTAT, "act": "t_setpoint", "thermo_setpoint": "2300"},
        )
    ]
    await unload(hass, mock_config_entry)


async def test_set_temperature_shows_the_pending_setpoint_then_holds_and_reverts(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """FakePanel does not apply thermostat writes, so the hold window runs out."""
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)

    task = await start_call(hass, CLIMATE, "set_temperature", target, temperature=23.5)
    pending = get_state(hass, target).attributes["temperature"]
    await finish_call(hass, freezer, task)
    await tick(hass, freezer, 1)
    held = get_state(hass, target).attributes["temperature"]
    await tick(hass, freezer, 11)
    reverted = get_state(hass, target).attributes["temperature"]

    assert (pending, held, reverted) == (23.5, 23.5, 21.0)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("hvac_mode", "raw"),
    [pytest.param("off", "0", id="off"), pytest.param("heat", "4", id="heat")],
)
async def test_set_hvac_mode_posts_t_mode(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hvac_mode: str,
    raw: str,
) -> None:
    """API reference 6: ``act=t_mode&thermo_mode=<0 off | 4 on>``."""
    start = {"off": status(AUTO), "heat": status(OFF + " " + AUTO, 0)}[hvac_mode]
    with_status(fake_panel, start)
    await load(hass, mock_config_entry)

    await call(
        hass, CLIMATE, "set_hvac_mode", climate_id(hass, mock_config_entry),
        hvac_mode=hvac_mode,
    )  # fmt: skip

    assert writes(fake_panel) == [
        ("POST", THERMO_POST, {"id": THERMOSTAT, "act": "t_mode", "thermo_mode": raw})
    ]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("hvac_mode", "action"),
    [pytest.param("off", "off", id="off"), pytest.param("heat", "idle", id="heat")],
)
async def test_hvac_mode_is_shown_at_once(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hvac_mode: str,
    action: str,
) -> None:
    start = {"off": status(AUTO, 0), "heat": status(OFF + " " + AUTO, 0)}[hvac_mode]
    with_status(fake_panel, start)
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)

    await call(hass, CLIMATE, "set_hvac_mode", target, hvac_mode=hvac_mode)

    assert get_state(hass, target).state == hvac_mode
    assert get_state(hass, target).attributes["hvac_action"] == action
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("preset", "raw"),
    [
        pytest.param("manual", "0", id="manual"),
        pytest.param("schedule", "1", id="schedule"),
    ],
)
async def test_set_preset_mode_posts_t_schd_setting(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    preset: str,
    raw: str,
) -> None:
    """API reference 6: ``act=t_schd_setting&thermo_schd_setting=<1 auto | 0 manual>``."""
    start = {"manual": status(AUTO), "schedule": status(MANUAL)}[preset]
    with_status(fake_panel, start)
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)

    await call(hass, CLIMATE, "set_preset_mode", target, preset_mode=preset)

    assert writes(fake_panel) == [
        (
            "POST",
            THERMO_POST,
            {"id": THERMOSTAT, "act": "t_schd_setting", "thermo_schd_setting": raw},
        )
    ]
    assert get_state(hass, target).attributes["preset_mode"] == preset
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "data"),
    [
        pytest.param("set_hvac_mode", {"hvac_mode": "off"}, id="hvac-mode"),
        pytest.param("set_preset_mode", {"preset_mode": "manual"}, id="preset"),
    ],
)
@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_command_raises_command_failed_and_shows_nothing_pending(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    data: dict[str, Any],
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)
    before = get_state(hass, target)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("deviceEditThermoPost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, CLIMATE, service, target, **data)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    after = get_state(hass, target)
    assert (after.state, after.attributes["preset_mode"]) == (
        before.state,
        before.attributes["preset_mode"],
    )
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_set_temperature_raises_command_failed_when_the_debounce_ends(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("deviceEditThermoPost", 500),
    }[fault]()

    task = await start_call(hass, CLIMATE, "set_temperature", target, temperature=22)
    with pytest.raises(HomeAssistantError) as error:
        await finish_call(hass, freezer, task)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    await unload(hass, mock_config_entry)


async def test_valve_position_sensor(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, "sensor", THERMOSTAT, "valve_position")
    state = get_state(hass, reg.entity_id)

    assert reg.translation_key == "valve_position"
    assert reg.unique_id == unique_id(
        mock_config_entry.entry_id, THERMOSTAT, "valve_position"
    )
    assert reg.device_id == device_of(hass, mock_config_entry, THERMOSTAT)
    assert reg.capabilities == {"state_class": SensorStateClass.MEASUREMENT}
    assert float(state.state) == 35  # integer percent; the text form is not specified
    assert state.attributes["unit_of_measurement"] == "%"
    await unload(hass, mock_config_entry)


async def test_valve_position_follows_the_panel(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = registered(
        hass, mock_config_entry, "sensor", THERMOSTAT, "valve_position"
    ).entity_id

    with_status(fake_panel, status(AUTO, 80))
    await tick(hass, freezer)

    assert float(get_state(hass, target).state) == 80
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_the_thermostat_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = climate_id(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = get_state(hass, target).state
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = get_state(hass, target).state

    assert offline == "unavailable"
    assert online == "heat"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("text", "mode", "action", "preset"),
    [
        pytest.param(None, "heat", None, None, id="no-status"),
        pytest.param(
            f"{AUTO} {{WEB_MSG_TS_DEGREE}} 20.5",
            "heat",
            None,
            "schedule",
            id="no-valve",
        ),
        pytest.param(
            "{WEB_MSG_TRV_VALVE} 35", "heat", "heating", None, id="no-mode-token"
        ),
    ],
)
async def test_undetermined_values_read_as_unknown(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    text: str | None,
    mode: str | None,
    action: str | None,
    preset: str | None,
) -> None:
    """Missing tokens in the status text leave valve, preset (and mode) undetermined."""
    with_status(fake_panel, text)  # type: ignore[arg-type]
    await load(hass, mock_config_entry)

    state = get_state(hass, climate_id(hass, mock_config_entry))

    assert state.attributes.get("hvac_action") == action
    assert state.attributes.get("preset_mode") == preset
    assert state.state == (mode or "unknown")
    await unload(hass, mock_config_entry)


async def test_set_temperature_without_a_temperature_sends_nothing(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """Core's service schema lets a call without ``temperature`` reach the entity."""
    await load(hass, mock_config_entry)
    entity = hass.data[DATA_COMPONENT].get_entity(climate_id(hass, mock_config_entry))
    assert entity is not None

    await entity.async_set_temperature()

    assert writes(fake_panel) == []
    await unload(hass, mock_config_entry)
