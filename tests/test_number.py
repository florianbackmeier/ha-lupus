"""number ``auto_off`` (device-mapping 5): a local value, never sent by itself."""

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from homeassistant.components.number import ATTR_VALUE
from homeassistant.components.number import DOMAIN as NUMBER
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import (
    MockConfigEntry,
    mock_restore_cache_with_extra_data,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .helpers import (
    FULL,
    assert_translated,
    entries,
    get_state,
    has_entity,
    load,
    translation_keys,
    unload,
)
from .helpers_actuators import (
    DIMMER_SID,
    SWITCH_SID,
    add_switch,
    eid,
    only_actuators,
    preregister,
)

KEY = "auto_off"


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture(autouse=True)
def only_actuator_platforms() -> Iterator[None]:
    yield from only_actuators()


def test_platform_serialises_updates() -> None:
    from custom_components.lupus import number

    assert number.PARALLEL_UPDATES == 1


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    with patch("custom_components.lupus.PLATFORMS", [Platform.NUMBER]):
        await load(hass, mock_config_entry)
        await snapshot_platform(
            hass, entity_registry, snapshot, mock_config_entry.entry_id
        )
        await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid",
    [pytest.param(SWITCH_SID, id="type-53"), pytest.param(DIMMER_SID, id="dimmer-66")],
)
async def test_auto_off_registration_and_defaults(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str
) -> None:
    await load(hass, mock_config_entry)

    registered = er.async_get(hass).async_get(
        eid(hass, mock_config_entry, NUMBER, KEY, sid)
    )
    assert registered is not None
    state = get_state(hass, registered.entity_id)
    assert registered.unique_id == unique_id(mock_config_entry.entry_id, sid, KEY)
    assert registered.entity_category is EntityCategory.CONFIG
    assert registered.disabled_by is None
    assert float(state.state) == 0
    assert state.attributes["min"] == 0
    assert state.attributes["max"] == 180
    assert state.attributes["step"] == 1
    assert state.attributes["unit_of_measurement"] == "min"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "present"),
    [
        pytest.param("syn-01", False, id="contact-has-none"),
        pytest.param("syn-09", False, id="hue-has-none"),
        pytest.param("syn-10", False, id="shutter-has-none"),
        pytest.param(SWITCH_SID, True, id="switch-has-one"),
    ],
)
async def test_auto_off_only_for_switch_and_dimmer_types(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str, present: bool
) -> None:
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, NUMBER, KEY, sid) is present
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("device_type", "sid"),
    [
        pytest.param(24, "syn-24", id="type-24"),
        pytest.param(48, "syn-48", id="type-48"),
    ],
)
async def test_auto_off_for_relay_and_meter_switch(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    device_type: int,
    sid: str,
) -> None:
    add_switch(fake_panel, sid, device_type, zone=20)
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, NUMBER, KEY, sid)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "value",
    [pytest.param(0, id="min"), pytest.param(7, id="mid"), pytest.param(180, id="max")],
)
async def test_set_value_is_local_and_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    value: int,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, NUMBER, KEY, SWITCH_SID)
    requests_before = len(fake_panel.request_log)

    await hass.services.async_call(
        NUMBER, "set_value", {"entity_id": entity_id, ATTR_VALUE: value}, blocking=True
    )

    assert float(get_state(hass, entity_id).state) == value
    assert fake_panel.writes == []
    assert [
        r
        for r in fake_panel.request_log[requests_before:]
        if r.method == "POST" and "Post" in r.endpoint
    ] == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "value", [pytest.param(-1, id="below"), pytest.param(181, id="above")]
)
async def test_out_of_range_value_is_refused(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, value: int
) -> None:
    await load(hass, mock_config_entry)
    entity_id = eid(hass, mock_config_entry, NUMBER, KEY, SWITCH_SID)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            NUMBER,
            "set_value",
            {"entity_id": entity_id, ATTR_VALUE: value},
            blocking=True,
        )

    assert float(get_state(hass, entity_id).state) == 0
    await unload(hass, mock_config_entry)


async def test_value_is_restored_after_a_restart(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    mock_config_entry.add_to_hass(hass)
    entity_id = preregister(
        hass, mock_config_entry, NUMBER, SWITCH_SID, KEY, "device_15_auto_off"
    )
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity_id, "25"),
                {
                    "native_max_value": 180,
                    "native_min_value": 0,
                    "native_step": 1,
                    "native_unit_of_measurement": "min",
                    "native_value": 25,
                },
            )
        ],
    )

    await load(hass, mock_config_entry)

    assert float(get_state(hass, entity_id).state) == 25
    await unload(hass, mock_config_entry)


async def test_values_are_independent_per_device(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    switch_id = eid(hass, mock_config_entry, NUMBER, KEY, SWITCH_SID)
    dimmer_id = eid(hass, mock_config_entry, NUMBER, KEY, DIMMER_SID)

    await hass.services.async_call(
        NUMBER, "set_value", {"entity_id": switch_id, ATTR_VALUE: 9}, blocking=True
    )

    assert float(get_state(hass, switch_id).state) == 9
    assert float(get_state(hass, dimmer_id).state) == 0
    await unload(hass, mock_config_entry)


async def test_translation_keys_exist_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    assert entries(hass, mock_config_entry, NUMBER)
    assert_translated(NUMBER, translation_keys(hass, mock_config_entry, NUMBER))
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("restored", "expected"),
    [
        pytest.param(500, 180, id="above-max"),
        pytest.param(181, 180, id="just-above"),
        pytest.param(-5, 0, id="negative"),
        pytest.param(90, 90, id="in-range"),
    ],
)
async def test_a_restored_value_is_clamped_to_0_180(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    restored: int,
    expected: int,
) -> None:
    mock_config_entry.add_to_hass(hass)
    entity_id = preregister(
        hass, mock_config_entry, NUMBER, SWITCH_SID, KEY, "device_15_auto_off"
    )
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity_id, str(restored)),
                {
                    "native_max_value": 180,
                    "native_min_value": 0,
                    "native_step": 1,
                    "native_unit_of_measurement": "min",
                    "native_value": restored,
                },
            )
        ],
    )

    await load(hass, mock_config_entry)

    assert float(get_state(hass, entity_id).state) == expected
    await unload(hass, mock_config_entry)
