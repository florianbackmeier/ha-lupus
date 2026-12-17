"""light: dimmer / in-wall relay (type 66) and Hue (type 74), device-mapping 5."""

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_MODE,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_HS_COLOR,
    ATTR_MAX_COLOR_TEMP_KELVIN,
    ATTR_MIN_COLOR_TEMP_KELVIN,
    ATTR_SUPPORTED_COLOR_MODES,
    ColorMode,
)
from homeassistant.components.light import DOMAIN as LIGHT
from homeassistant.components.number import ATTR_VALUE
from homeassistant.components.number import DOMAIN as NUMBER
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    FULL,
    get_state,
    has_entity,
    load,
    registry_entry,
    set_sensors,
    state_of,
    tick,
    translation_keys,
    unload,
)
from .helpers_actuators import (
    DIMMER,
    DIMMER_AZ,
    DIMMER_SID,
    HUE_AZ,
    HUE_SID,
    advance,
    eid,
    exec_write,
    only_actuators,
    writes,
)


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture(autouse=True)
def only_actuator_platforms() -> Iterator[None]:
    yield from only_actuators()


def light(hass: HomeAssistant, entry: MockConfigEntry, sid: str) -> str:
    return eid(hass, entry, LIGHT, None, sid)


async def call(hass: HomeAssistant, service: str, entity_id: str, **data: Any) -> None:
    await hass.services.async_call(
        LIGHT, service, {"entity_id": entity_id, **data}, blocking=True
    )


async def call_debounced(hass: HomeAssistant, entity_id: str, **data: Any) -> None:
    """``turn_on`` with a debounced command: a blocking call would wait for the flush,
    which needs the (frozen) clock to advance, so only yield until the state is pending."""
    await hass.services.async_call(
        LIGHT, "turn_on", {"entity_id": entity_id, **data}, blocking=False
    )
    for _ in range(200):
        await asyncio.sleep(0)


def level_write(sid: str, level: int) -> tuple[str, str, dict[str, str]]:
    return ("POST", DIMMER, {"id": sid, "level": str(level)})


def test_platform_does_not_serialise_service_calls() -> None:
    """0, not 1: a semaphore held while the call waits for the 500 ms debounce flush
    would queue rapid calls and defeat the debounce; the library already keeps one
    request in flight."""
    from custom_components.lupus import light as module

    assert module.PARALLEL_UPDATES == 0


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    with patch("custom_components.lupus.PLATFORMS", [Platform.LIGHT]):
        await load(hass, mock_config_entry)
        await snapshot_platform(
            hass, entity_registry, snapshot, mock_config_entry.entry_id
        )
        await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid", [pytest.param(DIMMER_SID, id="dimmer"), pytest.param(HUE_SID, id="hue")]
)
async def test_registration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str
) -> None:
    await load(hass, mock_config_entry)

    registered = registry_entry(hass, mock_config_entry, LIGHT, None, sid)
    assert registered.unique_id == unique_id(mock_config_entry.entry_id, sid, "light")
    assert registered.original_name is None
    assert registered.entity_category is None
    assert registered.disabled_by is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid",
    [
        pytest.param("syn-01", id="contact"),
        pytest.param("syn-10", id="shutter"),
        pytest.param("syn-15", id="outlet-is-a-switch"),
    ],
)
async def test_no_light_for_other_types(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, sid: str
) -> None:
    await load(hass, mock_config_entry)

    assert not has_entity(hass, mock_config_entry, LIGHT, None, sid)
    await unload(hass, mock_config_entry)


async def test_dimmer_state_and_attributes(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    state = get_state(hass, light(hass, mock_config_entry, DIMMER_SID))

    assert state.state == "on"
    assert state.attributes[ATTR_SUPPORTED_COLOR_MODES] == [ColorMode.BRIGHTNESS]
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.BRIGHTNESS
    assert state.attributes[ATTR_BRIGHTNESS] == 204  # level 80 -> round(80 * 2.55)
    await unload(hass, mock_config_entry)


async def test_dimmer_without_level_is_on_off_only(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """⚠ VERIFY: the panel reports ``level`` -1 for a plain relay (PSS rows do)."""
    set_sensors(fake_panel, FULL, update={DIMMER_SID: {"level": -1}})
    await load(hass, mock_config_entry)

    state = get_state(hass, light(hass, mock_config_entry, DIMMER_SID))

    assert state.attributes[ATTR_SUPPORTED_COLOR_MODES] == [ColorMode.ONOFF]
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.ONOFF
    assert state.attributes.get(ATTR_BRIGHTNESS) is None
    await unload(hass, mock_config_entry)


async def test_hue_state_and_attributes(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    state = get_state(hass, light(hass, mock_config_entry, HUE_SID))

    assert state.state == "on"
    assert state.attributes[ATTR_SUPPORTED_COLOR_MODES] == [
        ColorMode.COLOR_TEMP,
        ColorMode.HS,
    ]
    assert state.attributes[ATTR_MIN_COLOR_TEMP_KELVIN] == 2200
    assert state.attributes[ATTR_MAX_COLOR_TEMP_KELVIN] == 6500
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.HS  # hue_cmode -1 -> hs
    assert state.attributes[ATTR_BRIGHTNESS] == 153  # level 60
    assert state.attributes[ATTR_HS_COLOR] == (180.0, 50.0)  # raw 127/254 each
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("cmode", "expected"),
    [
        pytest.param("0", ColorMode.HS, id="cmode-0-hs"),
        pytest.param("2", ColorMode.COLOR_TEMP, id="cmode-2-color-temp"),
    ],
)
async def test_hue_color_mode_follows_the_panel(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    cmode: str,
    expected: ColorMode,
) -> None:
    set_sensors(fake_panel, FULL, update={HUE_SID: {"hue_cmode": cmode}})
    await load(hass, mock_config_entry)

    state = get_state(hass, light(hass, mock_config_entry, HUE_SID))

    assert state.attributes[ATTR_COLOR_MODE] == expected
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("sid", [DIMMER_SID, HUE_SID])
async def test_panel_offline_makes_the_light_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    sid: str,
) -> None:
    await load(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = state_of(hass, mock_config_entry, LIGHT, None, sid)
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = state_of(hass, mock_config_entry, LIGHT, None, sid)

    assert offline == "unavailable"
    assert online == "on"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "az"),
    [
        pytest.param(DIMMER_SID, DIMMER_AZ, id="dimmer"),
        pytest.param(HUE_SID, HUE_AZ, id="hue"),
    ],
)
@pytest.mark.parametrize(
    ("service", "minutes", "rest"),
    [
        pytest.param("turn_on", 0, "sw=on&pd=", id="on"),
        pytest.param("turn_on", 3, "sw=on&pd=:180", id="on-with-auto-off"),
        pytest.param("turn_off", 3, "sw=off&pd=", id="off"),
    ],
)
async def test_switching_sends_one_ha_execute_post(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    az: str,
    service: str,
    minutes: int,
    rest: str,
) -> None:
    """The auto-off minutes come from the ``auto_off`` number of the dimmer (type 66)."""
    await load(hass, mock_config_entry)
    if sid == DIMMER_SID:
        await hass.services.async_call(
            NUMBER,
            "set_value",
            {
                "entity_id": eid(hass, mock_config_entry, NUMBER, "auto_off", sid),
                ATTR_VALUE: minutes,
            },
            blocking=True,
        )
    expected_rest = rest if sid == DIMMER_SID else rest.split("&pd=")[0] + "&pd="

    await call(hass, service, light(hass, mock_config_entry, sid))

    assert writes(fake_panel) == [exec_write(az, expected_rest)]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("brightness", "level"),
    [
        pytest.param(3, 1, id="3-to-1"),
        pytest.param(64, 25, id="64-to-25"),
        pytest.param(128, 50, id="128-to-50"),
        pytest.param(255, 100, id="255-to-100"),
    ],
)
@pytest.mark.parametrize(
    "sid", [pytest.param(DIMMER_SID, id="dimmer"), pytest.param(HUE_SID, id="hue")]
)
async def test_brightness_sends_one_debounced_level_post(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    sid: str,
    brightness: int,
    level: int,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, sid)

    await call_debounced(hass, entity_id, **{ATTR_BRIGHTNESS: brightness})
    assert fake_panel.writes == []  # inside the 500 ms debounce window
    await tick(hass, freezer, 1)

    assert writes(fake_panel) == [level_write(sid, level)]
    await unload(hass, mock_config_entry)


async def test_rapid_brightness_changes_send_only_the_last_level(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, DIMMER_SID)

    for brightness in (30, 90, 192):
        await call_debounced(hass, entity_id, **{ATTR_BRIGHTNESS: brightness})
    await advance(hass, freezer)

    assert writes(fake_panel) == [level_write(DIMMER_SID, 75)]
    await unload(hass, mock_config_entry)


async def test_pending_brightness_is_shown_before_the_panel_confirms(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, DIMMER_SID)
    fake_panel.write_result(1)

    await call_debounced(hass, entity_id, **{ATTR_BRIGHTNESS: 128})
    pending = get_state(hass, entity_id).attributes[ATTR_BRIGHTNESS]
    await tick(hass, freezer, 1)
    held = get_state(hass, entity_id).attributes[ATTR_BRIGHTNESS]
    await tick(hass, freezer, 11)
    reverted = get_state(hass, entity_id).attributes[ATTR_BRIGHTNESS]

    assert pending == 128  # level 50 shown as round(50 * 2.55)
    assert held == 128
    assert reverted == 204
    await unload(hass, mock_config_entry)


async def test_turn_off_is_pending_then_reverts_when_unconfirmed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, DIMMER_SID)
    fake_panel.write_result(1)

    await call(hass, "turn_off", entity_id)
    pending = get_state(hass, entity_id).state
    await tick(hass, freezer, 11)
    reverted = get_state(hass, entity_id).state

    assert pending == "off"
    assert reverted == "on"
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("hs", "rest"),
    [
        pytest.param((200.0, 40.0), "dimmer=on&hue=141,101,-1,-1,-1&pd=", id="200-40"),
        pytest.param((0.0, 100.0), "dimmer=on&hue=0,254,-1,-1,-1&pd=", id="red-full"),
        pytest.param((120.0, 50.0), "dimmer=on&hue=84,127,-1,-1,-1&pd=", id="120-50"),
    ],
)
async def test_hs_color_sends_one_debounced_hue_command(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hs: tuple[float, float],
    rest: str,
) -> None:
    """API reference 6: hue=<h254>,<s254>,-1,-1,-1 (degrees and percent floored)."""
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, HUE_SID)

    await call_debounced(hass, entity_id, **{ATTR_HS_COLOR: hs})
    pending = get_state(hass, entity_id).attributes[ATTR_HS_COLOR]
    await tick(hass, freezer, 1)

    assert pending == hs
    assert writes(fake_panel) == [exec_write(HUE_AZ, rest)]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("kelvin", "rest"),
    [
        pytest.param(4000, "dimmer=on&hue=-1,-1,361,-1,-1&pd=", id="4000-k"),
        pytest.param(2200, "dimmer=on&hue=-1,-1,500,-1,-1&pd=", id="min-2200-k"),
        pytest.param(6500, "dimmer=on&hue=-1,-1,169,-1,-1&pd=", id="max-6500-k"),
    ],
)
async def test_color_temp_sends_one_debounced_hue_command(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    kelvin: int,
    rest: str,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, HUE_SID)

    await call_debounced(hass, entity_id, **{ATTR_COLOR_TEMP_KELVIN: kelvin})
    pending = get_state(hass, entity_id).attributes
    await tick(hass, freezer, 1)

    assert pending[ATTR_COLOR_TEMP_KELVIN] == kelvin
    assert pending[ATTR_COLOR_MODE] == ColorMode.COLOR_TEMP  # ⚠ spec gap: not stated
    assert writes(fake_panel) == [exec_write(HUE_AZ, rest)]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
@pytest.mark.parametrize(
    ("sid", "service"),
    [
        pytest.param(DIMMER_SID, "turn_on", id="dimmer-on"),
        pytest.param(DIMMER_SID, "turn_off", id="dimmer-off"),
        pytest.param(HUE_SID, "turn_off", id="hue-off"),
    ],
)
async def test_failed_switch_command_raises_a_translated_error(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
    sid: str,
    service: str,
) -> None:
    await load(hass, mock_config_entry)
    entity_id = light(hass, mock_config_entry, sid)
    expected = get_state(hass, entity_id).state
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("haExecutePost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, service, entity_id)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    assert get_state(hass, entity_id).state == expected
    await unload(hass, mock_config_entry)


async def test_primary_lights_register_no_translation_key(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    assert has_entity(hass, mock_config_entry, LIGHT, None, DIMMER_SID)
    assert translation_keys(hass, mock_config_entry, LIGHT) == set()
    await unload(hass, mock_config_entry)
