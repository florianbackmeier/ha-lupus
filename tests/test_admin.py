"""Settings that need an admin user (D-29): setting switches, selects, device numbers."""

from typing import Any

import pytest
from homeassistant.auth.models import User
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from pytest_homeassistant.common import MockConfigEntry

from lupus.testing import FakePanel

from .helpers import FULL, load, read_all_forms, unload
from .helpers_actuators import RESPONSE_FORM, set_form
from .helpers_devices import METER, SHUTTER, THERMOSTAT, entity_id, writes

SWITCH_SID = "syn-15"
KEYPAD = "syn-04"  # type 17: carries response selects

# (domain, sid, key, service, service data) of every admin-only setting.
SETTINGS = [
    pytest.param("switch", "syn-01", "bypass", "turn_on", {}, id="bypass"),
    pytest.param(
        "switch", "syn-01", "bypass_tamper", "turn_on", {}, id="bypass-tamper"
    ),
    pytest.param("switch", "syn-01", "latch_report", "turn_on", {}, id="latch-report"),
    pytest.param("switch", SHUTTER, "slat_turning", "turn_on", {}, id="slat-turning"),
    pytest.param(
        "select",
        KEYPAD,
        "sresp_emergency",
        "select_option",
        {"option": "burglar"},
        id="response-select",
    ),
    pytest.param(
        "select",
        SWITCH_SID,
        "switch_mode",
        "select_option",
        {"option": "push_button"},
        id="switch-mode",
    ),
    pytest.param(
        "number", SHUTTER, "open_time", "set_value", {"value": 20}, id="open-time"
    ),
    pytest.param(
        "number", SHUTTER, "close_time", "set_value", {"value": 20}, id="close-time"
    ),
    pytest.param(
        "number", SHUTTER, "slat_turn_time", "set_value", {"value": 400}, id="slat"
    ),
    pytest.param(
        "number",
        THERMOSTAT,
        "temperature_offset",
        "set_value",
        {"value": 1.5},
        id="offset",
    ),
    pytest.param(
        "number", METER, "impulses_per_kwh", "set_value", {"value": 500}, id="meter"
    ),
]


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
async def normal_user(hass: HomeAssistant, hass_admin_user: User) -> User:
    """A user who may control every entity but is not an administrator.

    Created after ``hass_admin_user``: the first user of a fresh auth store is the owner.
    """
    return await hass.auth.async_create_user("Normal", group_ids=["system-users"])


@pytest.fixture(autouse=True)
def forms(fake_panel: FakePanel) -> None:
    set_form(fake_panel, "syn-01", schar_latch_rpt=0)
    set_form(fake_panel, SHUTTER, shutter_turn=0)
    set_form(fake_panel, KEYPAD, **RESPONSE_FORM)


async def ready(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await load(hass, entry)
    await read_all_forms(hass, entry)


async def change(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    setting: tuple[str, str, str, str, dict[str, Any]],
    context: Context,
) -> None:
    domain, sid, key, service, data = setting
    await hass.services.async_call(
        domain,
        service,
        {"entity_id": entity_id(hass, entry, domain, sid, key), **data},
        blocking=True,
        context=context,
    )


@pytest.mark.parametrize(("domain", "sid", "key", "service", "data"), SETTINGS)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_non_admin_is_refused_and_nothing_is_written(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    normal_user: User,
    domain: str,
    sid: str,
    key: str,
    service: str,
    data: dict[str, Any],
) -> None:
    await ready(hass, mock_config_entry)

    with pytest.raises(Unauthorized):
        await change(
            hass,
            mock_config_entry,
            (domain, sid, key, service, data),
            Context(user_id=normal_user.id),
        )

    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("domain", "sid", "key", "service", "data"), SETTINGS)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_an_admin_may_change_the_setting(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_admin_user: User,
    domain: str,
    sid: str,
    key: str,
    service: str,
    data: dict[str, Any],
) -> None:
    await ready(hass, mock_config_entry)

    await change(
        hass,
        mock_config_entry,
        (domain, sid, key, service, data),
        Context(user_id=hass_admin_user.id),
    )

    assert len(writes(fake_panel)) == 1
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(("domain", "sid", "key", "service", "data"), SETTINGS)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_call_without_a_user_is_allowed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    domain: str,
    sid: str,
    key: str,
    service: str,
    data: dict[str, Any],
) -> None:
    """Automations and scripts run without a user."""
    await ready(hass, mock_config_entry)

    await change(hass, mock_config_entry, (domain, sid, key, service, data), Context())

    assert len(writes(fake_panel)) == 1
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_auto_off_is_open_to_every_user_because_it_sends_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    normal_user: User,
) -> None:
    await ready(hass, mock_config_entry)

    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": entity_id(
                hass, mock_config_entry, "number", SWITCH_SID, "auto_off"
            ),
            "value": 5,
        },
        blocking=True,
        context=Context(user_id=normal_user.id),
    )

    assert fake_panel.writes == []
    await unload(hass, mock_config_entry)
