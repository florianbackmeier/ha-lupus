"""number: shutter times, thermostat offset, meter factor (device-mapping 4 and 5).

``auto_off`` lives in the same platform module but is tested elsewhere.
"""

import importlib

import pytest
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import FULL, assert_translated, get_state, load, read_all_forms, unload
from .helpers_devices import (
    ENABLED,
    METER,
    METER_POST,
    SHUTTER,
    SHUTTER_POST,
    THERMO_POST,
    THERMOSTAT,
    call,
    describe,
    device_of,
    entity_id,
    has_key,
    registered,
    writes,
)

NUMBER = "number"
ALL = (
    (SHUTTER, "open_time"),
    (SHUTTER, "close_time"),
    (SHUTTER, "slat_turn_time"),
    (THERMOSTAT, "temperature_offset"),
    (METER, "impulses_per_kwh"),
)
NUMBER_KEYS = {key for _, key in ALL}
SHUTTER_FORM = {"id": SHUTTER, "on_time": "300", "off_time": "280", "turn_time": "500"}


@pytest.fixture
def panel_fixture() -> str:
    return FULL


async def loaded(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await load(hass, entry)
    await read_all_forms(hass, entry)


def test_platform_serialises_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.number")

    assert Platform.NUMBER in PLATFORMS
    assert module.PARALLEL_UPDATES == 1


@ENABLED
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    await loaded(hass, mock_config_entry)

    assert describe(hass, mock_config_entry, NUMBER, ALL) == snapshot
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("sid", "key"), [pytest.param(s, k, id=k) for s, k in ALL])
async def test_registration_is_config_and_disabled_by_default(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str, key: str
) -> None:
    await loaded(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, NUMBER, sid, key)

    assert reg.translation_key == key
    assert reg.unique_id == unique_id(mock_config_entry.entry_id, sid, key)
    assert reg.device_id == device_of(hass, mock_config_entry, sid)
    assert reg.entity_category is EntityCategory.CONFIG
    assert reg.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await unload(hass, mock_config_entry)


@ENABLED
@pytest.mark.parametrize(
    ("sid", "key", "value", "unit", "low", "high", "step"),
    [
        pytest.param(SHUTTER, "open_time", 30.0, "s", 0, 240, 0.1, id="open-time"),
        pytest.param(SHUTTER, "close_time", 28.0, "s", 0, 240, 0.1, id="close-time"),
        pytest.param(SHUTTER, "slat_turn_time", 500, "ms", 0, 65535, 1, id="slat"),
        pytest.param(
            THERMOSTAT, "temperature_offset", 0.5, "°C", -2.5, 2.5, 0.5, id="offset"
        ),
        pytest.param(
            METER, "impulses_per_kwh", 1000, None, None, None, None, id="meter"
        ),
    ],
)
async def test_full_fixture_values_and_ranges(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
    value: float,
    unit: str | None,
    low: float | None,
    high: float | None,
    step: float | None,
) -> None:
    """syn-10 form 300/280/500 (tenths of seconds, raw); syn-12 offset 5; syn-14 1000."""
    await loaded(hass, mock_config_entry)

    state = get_state(hass, entity_id(hass, mock_config_entry, NUMBER, sid, key))
    attributes = state.attributes

    assert float(state.state) == value
    assert attributes.get("unit_of_measurement") == unit
    assert (attributes["min"] == low) or low is None
    assert (attributes["max"] == high) or high is None
    assert (attributes["step"] == step) or step is None
    await unload(hass, mock_config_entry)


@ENABLED
@pytest.mark.parametrize(
    ("key", "value", "changed"),
    [
        pytest.param("open_time", 45.5, {"on_time": "455"}, id="open-time"),
        pytest.param("open_time", 240, {"on_time": "2400"}, id="open-time-max"),
        pytest.param("close_time", 12.3, {"off_time": "123"}, id="close-time-rounds"),
        pytest.param("close_time", 0, {"off_time": "0"}, id="close-time-zero"),
        pytest.param("slat_turn_time", 1200, {"turn_time": "1200"}, id="slat"),
    ],
)
async def test_shutter_times_post_all_three_values(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    key: str,
    value: float,
    changed: dict[str, str],
) -> None:
    """API reference 6: ``on_time/off_time`` in tenths of seconds, ``turn_time`` raw."""
    await loaded(hass, mock_config_entry)

    await call(
        hass,
        NUMBER,
        "set_value",
        entity_id(hass, mock_config_entry, NUMBER, SHUTTER, key),
        value=value,
    )

    assert writes(fake_panel) == [("POST", SHUTTER_POST, SHUTTER_FORM | changed)]
    await unload(hass, mock_config_entry)


@ENABLED
@pytest.mark.parametrize(
    ("value", "raw"),
    [
        pytest.param(1.5, "15", id="positive"),
        pytest.param(-2.5, "-25", id="minimum"),
        pytest.param(2.5, "25", id="maximum"),
        pytest.param(0, "0", id="zero"),
    ],
)
async def test_temperature_offset_posts_tenths(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    value: float,
    raw: str,
) -> None:
    """API reference 6: ``act=t_offset&thermo_offset=<C*10>``."""
    await loaded(hass, mock_config_entry)

    await call(
        hass,
        NUMBER,
        "set_value",
        entity_id(hass, mock_config_entry, NUMBER, THERMOSTAT, "temperature_offset"),
        value=value,
    )

    assert writes(fake_panel) == [
        (
            "POST",
            THERMO_POST,
            {"id": THERMOSTAT, "act": "t_offset", "thermo_offset": raw},
        )
    ]
    await unload(hass, mock_config_entry)


@ENABLED
async def test_meter_factor_posts_the_new_factor(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await loaded(hass, mock_config_entry)

    await call(
        hass,
        NUMBER,
        "set_value",
        entity_id(hass, mock_config_entry, NUMBER, METER, "impulses_per_kwh"),
        value=500,
    )

    assert writes(fake_panel) == [("POST", METER_POST, {"id": METER, "factor": "500"})]
    await unload(hass, mock_config_entry)


@ENABLED
@pytest.mark.parametrize(
    ("sid", "key", "value", "endpoint"),
    [
        pytest.param(SHUTTER, "open_time", 40, "deviceEditShutterPost", id="open-time"),
        pytest.param(
            SHUTTER, "close_time", 40, "deviceEditShutterPost", id="close-time"
        ),
        pytest.param(SHUTTER, "slat_turn_time", 40, "deviceEditShutterPost", id="slat"),
        pytest.param(
            THERMOSTAT, "temperature_offset", 1.0, "deviceEditThermoPost", id="offset"
        ),
        pytest.param(METER, "impulses_per_kwh", 500, "deviceEditMeterPost", id="meter"),
    ],
)
@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_write_raises_command_failed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
    value: float,
    endpoint: str,
    fault: str,
) -> None:
    await loaded(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint(endpoint, 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(
            hass,
            NUMBER,
            "set_value",
            entity_id(hass, mock_config_entry, NUMBER, sid, key),
            value=value,
        )

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("key", ["open_time", "close_time", "slat_turn_time"])
async def test_shutter_numbers_are_absent_while_the_form_has_no_value(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    key: str,
) -> None:
    """Only values that are not None get an entity (empty form assumed to mean None)."""
    fake_panel.set_response(
        "deviceEditShutterGet", {"forms": {"shutterform": {}}}, device_id=SHUTTER
    )
    await loaded(hass, mock_config_entry)

    assert not has_key(hass, mock_config_entry, NUMBER, SHUTTER, key)
    await unload(hass, mock_config_entry)


async def test_every_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await loaded(hass, mock_config_entry)

    assert_translated(NUMBER, NUMBER_KEYS)
    assert_translated("sensor", {"valve_position"})
    assert_translated("button", {"query_leds"})
    await unload(hass, mock_config_entry)
