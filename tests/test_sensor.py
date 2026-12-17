"""sensor: signal strength of the panel and of devices (device-mapping 1 and 2)."""

import importlib
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from lupus.testing import FakePanel

from .helpers import (
    FULL,
    assert_translated,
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

SENSOR = "sensor"
KEY = "signal_strength"


@pytest.fixture
def only_sensor() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.SENSOR]):
        yield


def test_platform_is_registered_and_does_not_limit_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.sensor")

    assert Platform.SENSOR in PLATFORMS
    assert module.PARALLEL_UPDATES == 0


@pytest.mark.parametrize("panel_fixture", [FULL])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_sensor")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    """Phase 3 only has the signal strength sensors; type-specific sensors are Phase 4."""
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("sid", [None, "dev-1"], ids=["panel", "device"])
async def test_signal_strength_registration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str | None
) -> None:
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, SENSOR, KEY, sid)

    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert registered.entity_category is EntityCategory.DIAGNOSTIC
    assert registered.capabilities == {"state_class": SensorStateClass.MEASUREMENT}
    assert registered.unit_of_measurement is None
    assert registered.original_device_class is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("updates", "rows", "sid", "expected"),
    [
        pytest.param({"rssi": 6}, {}, None, "6", id="panel-default"),
        pytest.param({"rssi": 9}, {}, None, "9", id="panel-max"),
        pytest.param({}, {}, "dev-1", "9", id="device-default"),
        pytest.param(
            {},
            {"dev-1": {"rssi": "{WEB_MSG_RSSI}\t3"}},
            "dev-1",
            "3",
            id="device-weak",
        ),
        pytest.param(
            {},
            {"dev-2": {"rssi": "{WEB_MSG_RSSI}\t8"}},
            "dev-2",
            "8",
            id="power-switch",
        ),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_signal_strength_states(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    updates: dict[str, Any],
    rows: dict[str, dict[str, Any]],
    sid: str | None,
    expected: str,
) -> None:
    fake_panel.set_response("panelCondGet", panel_cond(**updates))
    set_sensors(fake_panel, update=rows)
    await load(hass, mock_config_entry)

    assert state_of(hass, mock_config_entry, SENSOR, KEY, sid) == expected
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_signal_strength_follows_a_later_poll(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.set_response("panelCondGet", panel_cond(rssi=2))
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, SENSOR, KEY) == "2"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_device_signal_sensor_is_unavailable_with_its_device(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    set_sensors(fake_panel, update={"dev-1": {"rssi": "{WEB_MSG_RSSI}\t0"}})
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, SENSOR, KEY, "dev-1") == "unavailable"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_panel_offline_makes_signal_sensors_unavailable(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, SENSOR, KEY) == "unavailable"
    assert state_of(hass, mock_config_entry, SENSOR, KEY, "dev-1") == "unavailable"
    await tick(hass, freezer)
    await tick(hass, freezer)
    assert state_of(hass, mock_config_entry, SENSOR, KEY) == "6"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_new_device_gets_a_signal_sensor_without_a_reload(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    assert not has_entity(hass, mock_config_entry, SENSOR, KEY, "dev-9")

    set_sensors(fake_panel, add=[sensor_row("dev-9", 9)])
    await tick(hass, freezer)

    assert state_of(hass, mock_config_entry, SENSOR, KEY, "dev-9") == "9"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", [FULL])
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_sensor")
async def test_every_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    keys = translation_keys(hass, mock_config_entry, SENSOR)

    assert KEY in keys
    assert_translated(SENSOR, keys)
    await unload(hass, mock_config_entry)


NO_SIGNAL = "{WEB_MSG_NA}"


@pytest.mark.parametrize(
    ("rssi", "created"),
    [
        pytest.param(NO_SIGNAL, False, id="not-available"),
        pytest.param("{WEB_MSG_STRONG}\t7", True, id="reported"),
    ],
)
async def test_signal_strength_exists_only_for_devices_that_report_rssi(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    rssi: str,
    created: bool,
) -> None:
    set_sensors(fake_panel, add=[sensor_row("dev-9", 9, rssi=rssi)])
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, SENSOR, KEY, "dev-9") is created
    assert has_entity(hass, mock_config_entry, "binary_sensor", None, "dev-9")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("panel_fixture", ["XT2_0.0.3.5L"])
@pytest.mark.parametrize(
    ("sid", "created"),
    [
        pytest.param("dev-3", False, id="door-contact-na"),
        pytest.param("dev-6", False, id="smoke-na"),
        pytest.param("dev-5", True, id="door-contact-strong"),
        pytest.param("dev-7", True, id="smoke-strong"),
    ],
)
async def test_real_capture_creates_signal_strength_only_where_rssi_is_known(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    sid: str,
    created: bool,
) -> None:
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, SENSOR, KEY, sid) is created
    await unload(hass, mock_config_entry)
