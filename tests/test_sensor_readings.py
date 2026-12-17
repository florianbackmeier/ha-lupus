"""sensor: measured values of types 20, 54, 78, 48 and 50 (device-mapping 2, Phase 4)."""

import importlib.resources
import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from lupus.testing import FakePanel

from .helpers import (
    assert_translated,
    has_entity,
    load,
    registry_entry,
    sensor_row,
    set_sensors,
    state_of,
    tick,
    translation_keys,
    unload,
)

SENSOR = "sensor"
SID = "dev-m"
ROOM_STATUS = (
    "{WEB_MSG_TS_DEGREE} 21.5 {WEB_MSG_RH_HUMIDITY} 48 "
    "{WEB_MSG_WIND_ANGLE} 270 {WEB_MSG_WIND_STRENGTH} 15 {WEB_MSG_GUST_STRENGTH} 30 "
    "{WEB_MSG_PRESSURE} 1012 {WEB_MSG_NOISE} 35 {WEB_MSG_CO2} 640"
)
LIGHT_STATUS = "{WEB_MSG_TS_DEGREE} 19.0 {WEB_MSG_RH_HUMIDITY} 40 {WEB_MSG_LM_LUX} 12"
POWER_STATUS = (
    "{WEB_MSG_PSS_ON} {WEB_MSG_PSM_POWER}\t12.5 {WEB_MSG_POWER_METER_ENERGY}\t3.2"
)
NEW_KEYS = {
    "raw_status",
    "alarm_reason",
    "temperature",
    "humidity",
    "light_level",
    "wind_direction",
    "wind_speed",
    "wind_gust",
    "atmospheric_pressure",
    "sound_pressure",
    "carbon_dioxide",
    "power",
    "energy",
}
ALL_KEYS = (
    "temperature",
    "humidity",
    "light_level",
    "wind_direction",
    "wind_speed",
    "wind_gust",
    "atmospheric_pressure",
    "sound_pressure",
    "carbon_dioxide",
    "power",
    "energy",
)

# key -> (device class, unit, state class); the panel reports mbar, HA's alias is hPa
SPECS: dict[str, tuple[SensorDeviceClass | None, str | None, SensorStateClass]] = {
    "temperature": (SensorDeviceClass.TEMPERATURE, "°C", SensorStateClass.MEASUREMENT),
    "humidity": (SensorDeviceClass.HUMIDITY, "%", SensorStateClass.MEASUREMENT),
    "wind_direction": (
        SensorDeviceClass.WIND_DIRECTION,
        "°",
        SensorStateClass.MEASUREMENT_ANGLE,
    ),
    "wind_speed": (SensorDeviceClass.WIND_SPEED, "km/h", SensorStateClass.MEASUREMENT),
    "wind_gust": (SensorDeviceClass.WIND_SPEED, "km/h", SensorStateClass.MEASUREMENT),
    "atmospheric_pressure": (
        SensorDeviceClass.ATMOSPHERIC_PRESSURE,
        "hPa",
        SensorStateClass.MEASUREMENT,
    ),
    "sound_pressure": (
        SensorDeviceClass.SOUND_PRESSURE,
        "dB",
        SensorStateClass.MEASUREMENT,
    ),
    "carbon_dioxide": (
        SensorDeviceClass.CO2,
        "ppm",
        SensorStateClass.MEASUREMENT,
    ),
    "light_level": (None, None, SensorStateClass.MEASUREMENT),
    "power": (SensorDeviceClass.POWER, "W", SensorStateClass.MEASUREMENT),
    "energy": (SensorDeviceClass.ENERGY, "kWh", SensorStateClass.TOTAL_INCREASING),
}

ROOM_VALUES = {
    "temperature": 21.5,
    "humidity": 48.0,
    "wind_direction": 270.0,
    "wind_speed": 15.0,
    "wind_gust": 30.0,
    "atmospheric_pressure": 1012.0,
    "sound_pressure": 35.0,
    "carbon_dioxide": 640.0,
}


@pytest.fixture
def only_sensor() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.SENSOR]):
        yield


def add_device(
    panel: FakePanel, device_type: int, status: str, sid: str = SID, **fields: Any
) -> None:
    set_sensors(panel, add=[sensor_row(sid, device_type, status=status, **fields)])


def present_keys(
    hass: HomeAssistant, entry: MockConfigEntry, sid: str = SID
) -> set[str]:
    return {key for key in ALL_KEYS if has_entity(hass, entry, SENSOR, key, sid)}


@pytest.mark.parametrize(
    ("device_type", "status", "expected"),
    [
        pytest.param(20, ROOM_STATUS, {"temperature"}, id="type-20"),
        pytest.param(54, ROOM_STATUS, set(ROOM_VALUES), id="type-54-all"),
        pytest.param(54, "{WEB_MSG_CO2} 640", {"carbon_dioxide"}, id="type-54-co2"),
        pytest.param(
            54,
            "{WEB_MSG_TS_DEGREE} 20.0 {WEB_MSG_NOISE} 35",
            {"temperature", "sound_pressure"},
            id="type-54-partial",
        ),
        pytest.param(54, "", set(), id="type-54-none"),
        pytest.param(
            78, LIGHT_STATUS, {"light_level", "temperature", "humidity"}, id="type-78"
        ),
        pytest.param(78, "{WEB_MSG_LM_LUX} 12", {"light_level"}, id="type-78-light"),
        pytest.param(48, POWER_STATUS, {"power", "energy"}, id="type-48"),
        pytest.param(50, POWER_STATUS, {"power", "energy"}, id="type-50"),
        pytest.param(50, "{WEB_MSG_PSM_POWER}\t4.0", {"power"}, id="type-50-power"),
        pytest.param(
            4, "{WEB_MSG_TS_DEGREE} 21.5", set(), id="contact-has-no-readings"
        ),
    ],
)
async def test_entities_exist_only_for_present_values(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    status: str,
    expected: set[str],
) -> None:
    add_device(fake_panel, device_type, status)
    await load(hass, mock_config_entry)

    assert present_keys(hass, mock_config_entry) == expected
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("device_type", "status", "key"),
    [
        pytest.param(20, ROOM_STATUS, "temperature", id="type-20-temperature"),
        pytest.param(54, ROOM_STATUS, "temperature", id="type-54-temperature"),
        pytest.param(54, ROOM_STATUS, "humidity", id="humidity"),
        pytest.param(54, ROOM_STATUS, "wind_direction", id="wind-direction"),
        pytest.param(54, ROOM_STATUS, "wind_speed", id="wind-speed"),
        pytest.param(54, ROOM_STATUS, "wind_gust", id="wind-gust"),
        pytest.param(54, ROOM_STATUS, "atmospheric_pressure", id="pressure"),
        pytest.param(54, ROOM_STATUS, "sound_pressure", id="noise"),
        pytest.param(54, ROOM_STATUS, "carbon_dioxide", id="co2"),
        pytest.param(78, LIGHT_STATUS, "light_level", id="light-level"),
        pytest.param(78, LIGHT_STATUS, "temperature", id="type-78-temperature"),
        pytest.param(78, LIGHT_STATUS, "humidity", id="type-78-humidity"),
        pytest.param(48, POWER_STATUS, "power", id="type-48-power"),
        pytest.param(48, POWER_STATUS, "energy", id="type-48-energy"),
        pytest.param(50, POWER_STATUS, "power", id="type-50-power"),
        pytest.param(50, POWER_STATUS, "energy", id="type-50-energy"),
    ],
)
async def test_registration_class_unit_and_state_class(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    status: str,
    key: str,
) -> None:
    add_device(fake_panel, device_type, status)
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SENSOR, key, SID)

    device_class, unit, state_class = SPECS[key]
    assert registered.original_device_class == device_class
    assert registered.unit_of_measurement == unit
    assert registered.capabilities == {"state_class": state_class}
    assert registered.entity_category is None
    assert registered.disabled_by is None
    await unload(hass, mock_config_entry)


async def test_temperature_of_a_type_20_device_is_its_primary_entity(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    add_device(fake_panel, 20, "{WEB_MSG_TS_DEGREE} 21.5")
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SENSOR, "temperature", SID)

    assert registered.original_name is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("device_type", "status", "expected"),
    [
        pytest.param(20, ROOM_STATUS, {"temperature": 21.5}, id="type-20"),
        pytest.param(54, ROOM_STATUS, ROOM_VALUES, id="type-54"),
        pytest.param(
            78,
            LIGHT_STATUS,
            {"light_level": 12.0, "temperature": 19.0, "humidity": 40.0},
            id="type-78",
        ),
        pytest.param(48, POWER_STATUS, {"power": 12.5, "energy": 3.2}, id="type-48"),
        pytest.param(50, POWER_STATUS, {"power": 12.5, "energy": 3.2}, id="type-50"),
        pytest.param(
            20, "{WEB_MSG_TS_DEGREE} -3.5", {"temperature": -3.5}, id="negative"
        ),
    ],
)
async def test_states_are_the_parsed_values(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    status: str,
    expected: dict[str, float],
) -> None:
    add_device(fake_panel, device_type, status)
    await load(hass, mock_config_entry)

    states = {
        key: float(state_of(hass, mock_config_entry, SENSOR, key, SID))
        for key in expected
    }

    assert states == expected
    await unload(hass, mock_config_entry)


async def test_states_follow_a_later_poll(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    add_device(fake_panel, 20, "{WEB_MSG_TS_DEGREE} 21.5")
    await load(hass, mock_config_entry)

    add_device(fake_panel, 20, "{WEB_MSG_TS_DEGREE} 23.0")
    await tick(hass, freezer)

    assert float(state_of(hass, mock_config_entry, SENSOR, "temperature", SID)) == 23.0
    await unload(hass, mock_config_entry)


async def test_a_reading_that_disappears_becomes_unknown(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    add_device(fake_panel, 54, ROOM_STATUS)
    await load(hass, mock_config_entry)

    add_device(fake_panel, 54, "{WEB_MSG_TS_DEGREE} 21.5")
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, SENSOR, "humidity", SID) == "unknown"
    assert state_of(hass, mock_config_entry, SENSOR, "carbon_dioxide", SID) == "unknown"
    assert float(state_of(hass, mock_config_entry, SENSOR, "temperature", SID)) == 21.5
    await unload(hass, mock_config_entry)


async def test_a_reading_that_appears_later_creates_its_entity_without_reload(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    add_device(fake_panel, 54, "{WEB_MSG_TS_DEGREE} 21.5")
    await load(hass, mock_config_entry)
    assert present_keys(hass, mock_config_entry) == {"temperature"}

    add_device(fake_panel, 54, ROOM_STATUS)
    await tick(hass, freezer)

    assert present_keys(hass, mock_config_entry) == set(ROOM_VALUES)
    assert (
        float(state_of(hass, mock_config_entry, SENSOR, "carbon_dioxide", SID)) == 640
    )
    await unload(hass, mock_config_entry)


async def test_a_new_device_gets_its_reading_sensors_without_reload(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    add_device(fake_panel, 50, POWER_STATUS)
    await tick(hass, freezer)

    assert present_keys(hass, mock_config_entry) == {"power", "energy"}
    await unload(hass, mock_config_entry)


async def test_availability_follows_the_device(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    add_device(fake_panel, 20, "{WEB_MSG_TS_DEGREE} 21.5")
    await load(hass, mock_config_entry)

    add_device(fake_panel, 20, "{WEB_MSG_TS_DEGREE} 21.5", rssi="{WEB_MSG_RSSI}\t0")
    await tick(hass, freezer)

    assert (
        state_of(hass, mock_config_entry, SENSOR, "temperature", SID) == "unavailable"
    )
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_readings_unavailable(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    add_device(fake_panel, 20, "{WEB_MSG_TS_DEGREE} 21.5")
    await load(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)

    assert (
        state_of(hass, mock_config_entry, SENSOR, "temperature", SID) == "unavailable"
    )
    await unload(hass, mock_config_entry)


async def test_a_door_contact_gains_no_reading_sensors(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    assert present_keys(hass, mock_config_entry, "dev-1") == set()
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_sensor")
async def test_snapshot_climate_and_power_devices(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    set_sensors(
        fake_panel,
        add=[
            sensor_row("dev-t20", 20, status="{WEB_MSG_TS_DEGREE} 21.5", zone=21),
            sensor_row("dev-t54", 54, status=ROOM_STATUS, zone=22),
            sensor_row("dev-t78", 78, status=LIGHT_STATUS, zone=23),
            sensor_row("dev-t50", 50, status=POWER_STATUS, zone=24),
        ],
    )
    await load(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_sensor")
async def test_every_new_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    set_sensors(
        fake_panel,
        add=[
            sensor_row("dev-t54", 54, status=ROOM_STATUS, zone=22),
            sensor_row("dev-t78", 78, status=LIGHT_STATUS, zone=23),
            sensor_row("dev-t50", 50, status=POWER_STATUS, zone=24),
            sensor_row("dev-u33", 33, status="", zone=25),
            sensor_row("dev-d4", 4, alarm_status="CO", zone=26),
        ],
    )
    await load(hass, mock_config_entry)

    keys = translation_keys(hass, mock_config_entry, SENSOR)

    assert keys >= NEW_KEYS
    assert_translated(SENSOR, NEW_KEYS)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("language", ["en", "de"])
def test_event_and_repair_strings_exist(language: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    document = json.loads((folder / f"{language}.json").read_text())

    assert "name" in document["entity"]["event"]["activity"]
    issue = document["issues"]["unsupported_device_type"]
    assert issue["title"]
    assert "{type}" in issue["description"]
