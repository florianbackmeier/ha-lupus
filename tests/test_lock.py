"""lock: Nuki type 57 (device-mapping 5; API reference 6).

All lock states and command effects on real hardware are VERIFY (synthetic fixture).
"""

import importlib
from collections.abc import Iterator
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.lock import LockEntityFeature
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
from .helpers_devices import (
    NUKI,
    NUKI_CMD,
    call,
    device_of,
    entity_id,
    registered,
    writes,
)

LOCK = "lock"
KEY = "lock"


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
def only_lock() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.LOCK]):
        yield


def lock_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    return entity_id(hass, entry, LOCK, NUKI, KEY)


def nuki_is(panel: FakePanel, nuki: str) -> None:
    set_sensors(panel, FULL, update={NUKI: {"nuki": nuki}})


def test_platform_is_registered_and_serialises_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.lock")

    assert Platform.LOCK in PLATFORMS
    assert module.PARALLEL_UPDATES == 1


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_lock")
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


async def test_registration_of_the_nuki_lock(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, LOCK, NUKI, KEY)

    assert reg.unique_id == unique_id(mock_config_entry.entry_id, NUKI, KEY)
    assert reg.device_id == device_of(hass, mock_config_entry, NUKI)
    assert reg.original_name is None
    assert reg.entity_category is None
    assert reg.disabled_by is None
    assert reg.supported_features == LockEntityFeature.OPEN
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("nuki", "state"),
    [
        pytest.param("1", "locked", id="locked"),
        pytest.param("3", "unlocked", id="unlocked"),
        pytest.param("0", "open", id="open"),
        pytest.param("-1", "unknown", id="unknown"),
    ],
)
async def test_state_follows_the_nuki_value(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    nuki: str,
    state: str,
) -> None:
    """API reference 5: ``nuki`` 0 opened, 1 locked, 3 unlocked."""
    nuki_is(fake_panel, nuki)
    await load(hass, mock_config_entry)

    assert get_state(hass, lock_id(hass, mock_config_entry)).state == state
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("start", "service", "action", "shown"),
    [
        pytest.param("1", "unlock", "1", "unlocked", id="unlock"),
        pytest.param("3", "lock", "2", "locked", id="lock"),
        pytest.param("1", "open", "3", "open", id="open"),
    ],
)
async def test_commands_send_one_nuki_cmd_and_show_the_pending_state(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    start: str,
    service: str,
    action: str,
    shown: str,
) -> None:
    """API reference 6: ``nukiCmd`` ``id&action=<1 unlock | 2 lock | 3 open>``."""
    nuki_is(fake_panel, start)
    await load(hass, mock_config_entry)
    target = lock_id(hass, mock_config_entry)

    await call(hass, LOCK, service, target)

    assert writes(fake_panel) == [("POST", NUKI_CMD, {"id": NUKI, "action": action})]
    assert get_state(hass, target).state == shown
    await unload(hass, mock_config_entry)


async def test_pending_state_holds_then_reverts_when_the_panel_never_applies_it(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = lock_id(hass, mock_config_entry)

    await call(hass, LOCK, "unlock", target)
    await tick(hass, freezer, 2)
    held = get_state(hass, target).state
    await tick(hass, freezer, 11)
    reverted = get_state(hass, target).state

    assert (held, reverted) == ("unlocked", "locked")
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_open_is_never_retried_and_leaves_no_pending_state(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: str,
) -> None:
    """An opened door must not open twice: exactly one request, then ``command_failed``."""
    await load(hass, mock_config_entry)
    target = lock_id(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0, times=10),
        "http-500": lambda: fake_panel.fail_endpoint("nukiCmd", 500, times=10),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(hass, LOCK, "open", target)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    assert [r.endpoint for r in fake_panel.request_log].count(NUKI_CMD) == 1
    assert get_state(hass, target).state == "locked"
    await unload(hass, mock_config_entry)


async def test_panel_offline_makes_the_lock_unavailable_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    target = lock_id(hass, mock_config_entry)

    fake_panel.fail_endpoint("panelCondGet", 500, times=2)
    await tick(hass, freezer)
    offline = get_state(hass, target).state
    await tick(hass, freezer)
    await tick(hass, freezer)
    online = get_state(hass, target).state

    assert offline == "unavailable"
    assert online == "locked"
    await unload(hass, mock_config_entry)
