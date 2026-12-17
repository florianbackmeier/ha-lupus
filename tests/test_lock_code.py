"""The Nuki lock is guarded by the alarm code when one is stored (D-29, D-7)."""

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.lock import ATTR_CODE_FORMAT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.code import hash_code
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import FULL, get_state, load, set_sensors, unload
from .helpers_devices import NUKI, NUKI_CMD, call, entity_id, writes

LOCK = "lock"
CODE = "1234"
OPTIONS = {"code": hash_code(CODE)}
# (start state of the Nuki, service, nukiCmd action) as in test_lock.py.
ACTIONS = [
    pytest.param("1", "unlock", "1", id="unlock"),
    pytest.param("3", "lock", "2", id="lock"),
    pytest.param("1", "open", "3", id="open"),
]


@pytest.fixture
def panel_fixture() -> str:
    return FULL


def lock_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    return entity_id(hass, entry, LOCK, NUKI, "lock")


async def start(
    hass: HomeAssistant,
    panel: FakePanel,
    entry: MockConfigEntry,
    nuki: str,
    options: dict[str, Any],
) -> str:
    set_sensors(panel, FULL, update={NUKI: {"nuki": nuki}})
    await load(hass, entry, options)
    return lock_id(hass, entry)


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        pytest.param(OPTIONS, r"^\d+$", id="code-stored"),
        pytest.param({}, None, id="no-code"),
    ],
)
async def test_code_format_follows_the_stored_code(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    options: dict[str, Any],
    expected: str | None,
) -> None:
    target = await start(hass, fake_panel, mock_config_entry, "1", options)

    assert get_state(hass, target).attributes.get(ATTR_CODE_FORMAT) == expected
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("nuki", "service", "action"), ACTIONS)
async def test_the_right_code_sends_the_command(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    nuki: str,
    service: str,
    action: str,
) -> None:
    target = await start(hass, fake_panel, mock_config_entry, nuki, OPTIONS)

    await call(hass, LOCK, service, target, code=CODE)

    assert writes(fake_panel) == [("POST", NUKI_CMD, {"id": NUKI, "action": action})]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("nuki", "service", "action"), ACTIONS)
async def test_without_a_stored_code_none_is_needed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    nuki: str,
    service: str,
    action: str,
) -> None:
    target = await start(hass, fake_panel, mock_config_entry, nuki, {})

    await call(hass, LOCK, service, target)

    assert writes(fake_panel) == [("POST", NUKI_CMD, {"id": NUKI, "action": action})]
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("nuki", "service", "action"), ACTIONS)
async def test_a_wrong_code_is_refused_and_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    nuki: str,
    service: str,
    action: str,
) -> None:
    target = await start(hass, fake_panel, mock_config_entry, nuki, OPTIONS)

    with pytest.raises(ServiceValidationError) as error:
        await call(hass, LOCK, service, target, code="9999")

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "invalid_code"
    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "data",
    [pytest.param({}, id="missing"), pytest.param({"code": ""}, id="empty")],
)
@pytest.mark.parametrize(("nuki", "service", "action"), ACTIONS)
async def test_a_missing_code_is_refused_by_core_before_the_entity(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    nuki: str,
    service: str,
    action: str,
    data: dict[str, str],
) -> None:
    """Core's lock service rejects a code that does not match ``code_format``."""
    target = await start(hass, fake_panel, mock_config_entry, nuki, OPTIONS)

    with pytest.raises(ServiceValidationError) as error:
        await call(hass, LOCK, service, target, **data)

    assert error.value.translation_domain == LOCK
    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("nuki", "service", "action"), ACTIONS)
async def test_three_wrong_codes_lock_the_code_for_every_action(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    nuki: str,
    service: str,
    action: str,
) -> None:
    target = await start(hass, fake_panel, mock_config_entry, nuki, OPTIONS)
    for _ in range(3):
        with pytest.raises(ServiceValidationError):
            await call(hass, LOCK, service, target, code="9999")

    with pytest.raises(ServiceValidationError) as error:
        await call(hass, LOCK, service, target, code=CODE)

    assert error.value.translation_key == "code_locked"
    assert fake_panel.writes == []
    freezer.tick(timedelta(seconds=31))
    await call(hass, LOCK, service, target, code=CODE)
    assert writes(fake_panel) == [("POST", NUKI_CMD, {"id": NUKI, "action": action})]
    await unload(hass, mock_config_entry)


async def test_the_lock_shares_its_lockout_with_the_alarm_panel(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """Wrong codes at the door lock the alarm panel too: one counter per entry (D-7)."""
    target = await start(hass, fake_panel, mock_config_entry, "1", OPTIONS)
    for _ in range(3):
        with pytest.raises(ServiceValidationError):
            await call(hass, LOCK, "unlock", target, code="9999")
    alarm = next(s.entity_id for s in hass.states.async_all("alarm_control_panel"))

    with pytest.raises(ServiceValidationError) as error:
        await call(hass, "alarm_control_panel", "alarm_disarm", alarm, code=CODE)

    assert error.value.translation_key == "code_locked"
    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)
