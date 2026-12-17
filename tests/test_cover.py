"""cover: shutter relay type 76 (device-mapping 5; API reference 6)."""

import asyncio
import importlib
from collections.abc import Iterator
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.cover import CoverDeviceClass, CoverEntityFeature
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import FULL, get_state, load, set_sensors, tick, unload
from .helpers_actuators import advance
from .helpers_devices import (
    HA_EXECUTE_POST,
    SHUTTER,
    SWITCH_DIMMER_POST,
    call,
    device_of,
    entity_id,
    finish_call,
    registered,
    start_call,
    writes,
)

COVER = "cover"
KEY = "shutter"
FEATURES = (
    CoverEntityFeature.OPEN
    | CoverEntityFeature.CLOSE
    | CoverEntityFeature.STOP
    | CoverEntityFeature.SET_POSITION
)


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
def only_cover() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.COVER]):
        yield


def cover_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    return entity_id(hass, entry, COVER, SHUTTER, KEY)


def test_platform_is_registered_and_does_not_serialise_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.cover")

    assert Platform.COVER in PLATFORMS
    # 0, not 1: a semaphore held during the library's 500 ms set_level flush would
    # defeat the debounce (level writes are coalesced by the library, not by HA).
    assert module.PARALLEL_UPDATES == 0


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_cover")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)


async def test_registration_of_the_shutter_entity(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, COVER, SHUTTER, KEY)

    assert reg.unique_id == unique_id(mock_config_entry.entry_id, SHUTTER, KEY)
    assert reg.device_id == device_of(hass, mock_config_entry, SHUTTER)
    assert reg.original_name is None
    assert reg.entity_category is None
    assert reg.disabled_by is None
    assert reg.original_device_class == CoverDeviceClass.SHUTTER
    assert reg.supported_features == FEATURES
    await unload(hass, mock_config_entry)


async def test_only_type_76_devices_get_a_cover(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    covers = er.async_entries_for_config_entry(
        er.async_get(hass), mock_config_entry.entry_id
    )

    assert [e.unique_id for e in covers if e.domain == COVER] == [
        unique_id(mock_config_entry.entry_id, SHUTTER, KEY)
    ]
    await unload(hass, mock_config_entry)


async def test_full_fixture_state_is_open_at_level_100(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    state = get_state(hass, cover_id(hass, mock_config_entry))

    assert state.state == "open"
    assert state.attributes["current_position"] == 100
    assert state.attributes["device_class"] == "shutter"
    assert state.attributes["supported_features"] == FEATURES
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("level", "state", "position"),
    [
        pytest.param(100, "open", 100, id="fully-open"),
        pytest.param(40, "open", 40, id="partly-open"),
        pytest.param(1, "open", 1, id="almost-closed"),
        pytest.param(0, "closed", 0, id="closed"),
        pytest.param(None, "unknown", None, id="no-level"),
    ],
)
async def test_state_follows_the_panel_level(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    level: int | None,
    state: str,
    position: int | None,
) -> None:
    """Position 100 is the panel's level 100 (open); direction is VERIFY on hardware."""
    set_sensors(fake_panel, FULL, update={SHUTTER: {"level": level}})
    await load(hass, mock_config_entry)

    current = get_state(hass, cover_id(hass, mock_config_entry))

    assert current.state == state
    assert current.attributes.get("current_position") == position
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("service", "direction"),
    [
        pytest.param("open_cover", "on", id="open-is-up"),
        pytest.param("close_cover", "off", id="close-is-down"),
        pytest.param("stop_cover", "stop", id="stop"),
    ],
)
async def test_move_commands_send_exactly_one_ha_execute_post(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    direction: str,
) -> None:
    """API reference 6: ``exec=a=<area>&z=<zone>&shutter=<on|off|stop>``; syn-10 is 1/7."""
    await load(hass, mock_config_entry)

    await call(hass, COVER, service, cover_id(hass, mock_config_entry))

    assert writes(fake_panel) == [
        ("POST", HA_EXECUTE_POST, {"exec": f"a=1&z=7&shutter={direction}"})
    ]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "position",
    [
        pytest.param(0, id="closed"),
        pytest.param(35, id="partly"),
        pytest.param(100, id="open"),
    ],
)
async def test_set_position_is_debounced_then_posts_the_level(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    position: int,
) -> None:
    await load(hass, mock_config_entry)

    task = await start_call(
        hass, COVER, "set_cover_position", cover_id(hass, mock_config_entry),
        position=position,
    )  # fmt: skip
    before = writes(fake_panel)
    await finish_call(hass, freezer, task)

    assert before == []
    assert writes(fake_panel) == [
        (
            "POST",
            SWITCH_DIMMER_POST,
            {"id": SHUTTER, "level": str(position)},
        )
    ]
    await unload(hass, mock_config_entry)


async def test_rapid_set_position_calls_send_only_the_last_level(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)

    tasks = [
        await start_call(hass, COVER, "set_cover_position", target, position=position)
        for position in (10, 20, 30)
    ]
    await advance(hass, freezer, 3)
    for task in tasks:  # never await: serialised calls would wait forever
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    assert writes(fake_panel) == [
        ("POST", SWITCH_DIMMER_POST, {"id": SHUTTER, "level": "30"})
    ]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("position", "state"),
    [
        pytest.param(40, "open", id="partly"),
        pytest.param(0, "closed", id="closed"),
    ],
)
async def test_set_position_shows_the_pending_level_at_once(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    position: int,
    state: str,
) -> None:
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)

    task = await start_call(
        hass, COVER, "set_cover_position", target, position=position
    )
    shown = get_state(hass, target)
    await finish_call(hass, freezer, task)

    assert shown.state == state
    assert shown.attributes["current_position"] == position
    await unload(hass, mock_config_entry)


async def test_pending_level_holds_then_reverts_when_the_panel_never_applies_it(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """FakePanel does not apply shutter levels; the hold window is 10 s (D-8)."""
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)

    task = await start_call(hass, COVER, "set_cover_position", target, position=40)
    await finish_call(hass, freezer, task)
    await tick(hass, freezer, 1)
    held = get_state(hass, target).attributes["current_position"]
    await tick(hass, freezer, 11)
    reverted = get_state(hass, target).attributes["current_position"]

    assert held == 40
    assert reverted == 100
    await unload(hass, mock_config_entry)


async def test_panel_confirmation_ends_the_hold_early(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)
    task = await start_call(hass, COVER, "set_cover_position", target, position=40)
    await finish_call(hass, freezer, task)

    set_sensors(fake_panel, FULL, update={SHUTTER: {"level": 40}})
    await tick(hass, freezer, 2)
    set_sensors(fake_panel, FULL, update={SHUTTER: {"level": 70}})
    await tick(hass, freezer, 2)

    assert get_state(hass, target).attributes["current_position"] == 70
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "service",
    [
        pytest.param("open_cover", id="open"),
        pytest.param("close_cover", id="close"),
        pytest.param("stop_cover", id="stop"),
    ],
)
@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
        pytest.param("http-401", id="unauthorised"),
    ],
)
async def test_failed_move_raises_command_failed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    service: str,
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("haExecutePost", 500),
        "http-401": lambda: fake_panel.fail_endpoint("haExecutePost", 401, times=3),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, COVER, service, target)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    assert get_state(hass, target).attributes["current_position"] == 100
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_set_position_raises_command_failed_when_the_debounce_ends(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("deviceSwitchDimmerPost", 500),
    }[fault]()

    task = await start_call(hass, COVER, "set_cover_position", target, position=40)
    with pytest.raises(HomeAssistantError) as error:
        await finish_call(hass, freezer, task)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_the_cover_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = cover_id(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = get_state(hass, target).state
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = get_state(hass, target).state

    assert offline == "unavailable"
    assert online == "open"
    await unload(hass, mock_config_entry)
