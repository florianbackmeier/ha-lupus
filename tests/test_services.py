"""The ``lupus.send_sms`` action, driven through Home Assistant's service layer."""

import asyncio
import importlib.resources
import json
import logging
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceNotFound,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.util.yaml import parse_yaml
from pytest_homeassistant.common import MockConfigEntry

from lupus.testing import FakePanel

from .conftest import DOMAIN, PASSWORD, USERNAME, entry_data
from .helpers import load

NUMBER = "+4915112345678"
MESSAGE = "Alarm im Keller 4711"
SMS_SIM = "/action/sendSMSPost"
SMS_GATEWAY = "/action/smsgwTestPost"
SMS_ENDPOINTS = {"sim": "sendSMSPost", "gateway": "smsgwTestPost"}
SIM_FORM = {"phone": NUMBER, "smstext": MESSAGE}
GATEWAY_FORM = {"to": NUMBER, "message": MESSAGE}
ACTION = "send_sms"
MISSING_ID = "01DOESNOTEXIST000000000000"


def sms_writes(panel: FakePanel) -> list[tuple[str, str, dict[str, str]]]:
    return [
        (w.method, w.endpoint, w.form)
        for w in panel.request_log
        if w.method == "POST" and w.endpoint in (SMS_SIM, SMS_GATEWAY)
    ]


async def send(
    hass: HomeAssistant,
    entry_id: str,
    user: User | None = None,
    **fields: Any,
) -> Any:
    data: dict[str, Any] = {
        "config_entry_id": entry_id,
        "number": NUMBER,
        "message": MESSAGE,
    }
    data.update(fields)
    return await hass.services.async_call(
        DOMAIN,
        ACTION,
        data,
        blocking=True,
        return_response=True,
        context=Context(user_id=user.id) if user else None,
    )


async def attempt(
    hass: HomeAssistant, entry_id: str, user: User, **fields: Any
) -> HomeAssistantError | None:
    """The error the action raised, or None when it succeeded."""
    results = await asyncio.gather(
        send(hass, entry_id, user, **fields), return_exceptions=True
    )
    outcome = results[0]
    return outcome if isinstance(outcome, HomeAssistantError) else None


@pytest.fixture
async def loaded(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> MockConfigEntry:
    await load(hass, mock_config_entry)
    return mock_config_entry


@pytest.fixture
async def second_panel(socket_enabled: None) -> AsyncGenerator[FakePanel]:
    panel = FakePanel(fixture="synthetic_xt2", username=USERNAME, password=PASSWORD)
    await panel.start()
    yield panel
    await panel.stop()


def test_constants() -> None:
    from custom_components.lupus.services import LupusService, LupusServiceArgument

    assert LupusService.SEND_SMS == "send_sms"
    assert {a.name: a.value for a in LupusServiceArgument}.items() >= {
        "CONFIG_ENTRY_ID": "config_entry_id",
        "NUMBER": "number",
        "MESSAGE": "message",
        "PROVIDER": "provider",
    }.items()


FIELDS = ("config_entry_id", "number", "message", "provider")


def test_services_yaml() -> None:
    folder = importlib.resources.files("custom_components.lupus")
    document: Any = parse_yaml((folder / "services.yaml").read_text())
    fields = document[ACTION]["fields"]
    assert set(fields) == set(FIELDS)
    assert fields["config_entry_id"]["required"] is True
    assert fields["config_entry_id"]["selector"] == {
        "config_entry": {"integration": DOMAIN}
    }
    assert "text" in fields["number"]["selector"]
    assert "text" in fields["message"]["selector"]
    assert "select" in fields["provider"]["selector"]
    assert not fields["provider"].get("required", False)


@pytest.mark.parametrize("language", ["en", "de"])
def test_translations(language: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    action = json.loads((folder / f"{language}.json").read_text())["services"][ACTION]
    assert action["name"]
    assert action["description"]
    for field in FIELDS:
        assert action["fields"][field]["name"]
        assert action["fields"][field]["description"]


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize(
    "key",
    [
        "entry_not_found",
        "entry_not_loaded",
        "invalid_number",
        "invalid_message",
        "sms_rate_limited",
        "command_failed",
    ],
)
def test_exception_translations(language: str, key: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    exceptions = json.loads((folder / f"{language}.json").read_text())["exceptions"]
    assert exceptions[key]["message"]


async def test_registered_before_any_entry(hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, DOMAIN, {})
    assert hass.services.has_service(DOMAIN, ACTION)
    assert hass.services.supports_response(DOMAIN, ACTION).value == "optional"


async def test_non_admin_refused(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_read_only_user: User,
) -> None:
    with pytest.raises(Unauthorized):
        await send(hass, loaded.entry_id, hass_read_only_user)
    assert sms_writes(fake_panel) == []


@pytest.mark.parametrize(
    ("provider", "endpoint", "form", "expected"),
    [
        pytest.param("sim", SMS_SIM, SIM_FORM, "sim", id="sim"),
        pytest.param("gateway", SMS_GATEWAY, GATEWAY_FORM, "gateway", id="gateway"),
        pytest.param(None, SMS_SIM, SIM_FORM, "sim", id="default-is-sim"),
    ],
)
async def test_admin_sends(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    provider: str | None,
    endpoint: str,
    form: dict[str, str],
    expected: str,
) -> None:
    extra = {} if provider is None else {"provider": provider}
    response = await send(hass, loaded.entry_id, hass_admin_user, **extra)
    assert response == {"result": "sent", "provider": expected}
    assert sms_writes(fake_panel) == [("POST", endpoint, form)]


async def test_without_user_context(
    hass: HomeAssistant, loaded: MockConfigEntry, fake_panel: FakePanel
) -> None:
    response = await send(hass, loaded.entry_id)
    assert response == {"result": "sent", "provider": "sim"}
    assert len(sms_writes(fake_panel)) == 1


@pytest.mark.parametrize(
    ("fields", "key"),
    [
        pytest.param({"number": "abc12345"}, "invalid_number", id="letters"),
        pytest.param({"number": "+49 123"}, "invalid_number", id="space"),
        pytest.param({"number": ""}, "invalid_number", id="empty"),
        pytest.param({"number": "12"}, "invalid_number", id="too-short"),
        pytest.param({"number": "1" * 21}, "invalid_number", id="too-long"),
        pytest.param(
            {"number": "\u0661\u0662\u0663\u0664"}, "invalid_number", id="arabic-indic"
        ),
        pytest.param({"number": "49+123"}, "invalid_number", id="plus-inside"),
        pytest.param({"message": ""}, "invalid_message", id="empty-message"),
        pytest.param({"message": "x" * 501}, "invalid_message", id="too-long-message"),
        pytest.param({"message": "a\x00b"}, "invalid_message", id="nul"),
        pytest.param({"message": "a\x07b"}, "invalid_message", id="bell"),
        pytest.param({"message": "a\u200bb"}, "invalid_message", id="zero-width-space"),
        pytest.param({"message": "a\u202eb"}, "invalid_message", id="bidi-override"),
    ],
)
async def test_invalid_input(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    fields: dict[str, str],
    key: str,
) -> None:
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, loaded.entry_id, hass_admin_user, **fields)
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == key
    leaked = {NUMBER, MESSAGE, *fields.values()} - {""}
    rendered = str(raised.value) + repr(raised.value.translation_placeholders)
    assert not any(value in rendered for value in leaked if len(value) > 2)
    assert sms_writes(fake_panel) == []


@pytest.mark.parametrize(
    "message",
    [
        pytest.param("line1\nline2", id="newline"),
        pytest.param("x" * 500, id="500"),
        pytest.param("Grüße ☎", id="unicode"),
    ],
)
async def test_valid_messages(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    message: str,
) -> None:
    await send(hass, loaded.entry_id, hass_admin_user, message=message)
    assert sms_writes(fake_panel) == [
        ("POST", SMS_SIM, {"phone": NUMBER, "smstext": message})
    ]


async def test_unknown_provider(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
) -> None:
    assert hass.services.has_service(DOMAIN, ACTION)
    with pytest.raises((vol.Invalid, ServiceValidationError)) as raised:
        await send(hass, loaded.entry_id, hass_admin_user, provider="pigeon")
    assert not isinstance(raised.value, ServiceNotFound)
    assert sms_writes(fake_panel) == []


async def test_unknown_entry(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
) -> None:
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, MISSING_ID, hass_admin_user)
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "entry_not_found"
    assert sms_writes(fake_panel) == []


@pytest.mark.parametrize(
    "setup_retry",
    [pytest.param(False, id="not-loaded"), pytest.param(True, id="setup-retry")],
)
async def test_entry_not_loaded(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    closed_port_host: str,
    setup_retry: bool,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="01LUPUSOTHERENTRY0000000B",
        data=entry_data(closed_port_host),
    )
    entry.add_to_hass(hass)
    if setup_retry:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.SETUP_RETRY
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, entry.entry_id, hass_admin_user)
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "entry_not_loaded"
    assert sms_writes(fake_panel) == []
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize("provider", ["sim", "gateway"])
@pytest.mark.parametrize(
    "fault",
    [
        pytest.param(lambda p, e: p.write_result(0, endpoint=e), id="rejected"),
        pytest.param(lambda p, e: p.fail_endpoint(e, 500, times=5), id="http-500"),
    ],
)
async def test_failure_never_retried(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    provider: str,
    fault: Any,
) -> None:
    fault(fake_panel, SMS_ENDPOINTS[provider])
    with pytest.raises(HomeAssistantError) as raised:
        await send(hass, loaded.entry_id, hass_admin_user, provider=provider)
    assert not isinstance(raised.value, ServiceValidationError)
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "command_failed"
    assert len(sms_writes(fake_panel)) == 1
    await hass.async_block_till_done()
    assert len(sms_writes(fake_panel)) == 1


async def test_cooldown_and_hourly_cap(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    freezer: FrozenDateTimeFactory,
) -> None:
    await send(hass, loaded.entry_id, hass_admin_user)
    freezer.tick(timedelta(seconds=5))
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, loaded.entry_id, hass_admin_user)
    assert raised.value.translation_key == "sms_rate_limited"
    assert raised.value.translation_domain == DOMAIN
    assert len(sms_writes(fake_panel)) == 1

    for _ in range(4):
        freezer.tick(timedelta(seconds=10))
        await send(hass, loaded.entry_id, hass_admin_user)
    assert len(sms_writes(fake_panel)) == 5

    freezer.tick(timedelta(seconds=10))
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, loaded.entry_id, hass_admin_user)
    assert raised.value.translation_key == "sms_rate_limited"
    assert len(sms_writes(fake_panel)) == 5

    freezer.tick(timedelta(hours=1))
    await send(hass, loaded.entry_id, hass_admin_user)
    assert len(sms_writes(fake_panel)) == 6


async def test_failed_send_counts(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    freezer: FrozenDateTimeFactory,
) -> None:
    fake_panel.write_result(0, endpoint="sendSMSPost")
    with pytest.raises(HomeAssistantError):
        await send(hass, loaded.entry_id, hass_admin_user)
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, loaded.entry_id, hass_admin_user)
    assert raised.value.translation_key == "sms_rate_limited"
    assert len(sms_writes(fake_panel)) == 1


async def test_counters_per_entry(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    second_panel: FakePanel,
    hass_admin_user: User,
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN,
        entry_id="01LUPUSOTHERENTRY0000000B",
        data=entry_data(second_panel.host),
    )
    await load(hass, other)
    await send(hass, loaded.entry_id, hass_admin_user)
    await send(hass, other.entry_id, hass_admin_user)
    assert len(sms_writes(fake_panel)) == 1
    assert len(sms_writes(second_panel)) == 1


@pytest.mark.parametrize("fail", [False, True], ids=["success", "failure"])
async def test_privacy(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
    caplog: pytest.LogCaptureFixture,
    fail: bool,
) -> None:
    caplog.set_level(logging.DEBUG)
    secret_number = "+4917655501234"
    secret_text = "geheimer Text 9981"
    fake_panel.write_result(0 if fail else 1, endpoint="sendSMSPost")
    outcome = await attempt(
        hass,
        loaded.entry_id,
        hass_admin_user,
        number=secret_number,
        message=secret_text,
    )
    rendered = (
        ""
        if outcome is None
        else (f"{outcome!s}{outcome!r}{outcome.translation_placeholders!r}")
    )
    assert not isinstance(outcome, ServiceNotFound)
    assert (outcome is None) is not fail
    assert fail is (rendered != "")
    assert outcome is None or outcome.translation_key == "command_failed"
    assert len(sms_writes(fake_panel)) == 1
    assert bool(rendered) is fail
    await hass.async_block_till_done()
    logs = "\n".join(
        r.getMessage() + str(r.exc_info) + str(r.args) for r in caplog.records
    )
    states = repr([s.as_dict() for s in hass.states.async_all()])
    for secret in (secret_number, secret_text, "4917655501234"):
        assert secret not in logs
        assert secret not in states
        assert secret not in rendered


async def test_removing_the_entry_drops_its_rate_limit_state(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    fake_panel: FakePanel,
    hass_admin_user: User,
) -> None:
    await send(hass, loaded.entry_id, hass_admin_user)
    assert loaded.entry_id in hass.data[DOMAIN]

    await hass.config_entries.async_remove(loaded.entry_id)
    await hass.async_block_till_done()

    assert loaded.entry_id not in hass.data.get(DOMAIN, {})
    again = MockConfigEntry(
        domain=DOMAIN, entry_id=loaded.entry_id, data=entry_data(fake_panel.host)
    )
    await load(hass, again)
    assert await send(hass, again.entry_id, hass_admin_user) == {
        "result": "sent",
        "provider": "sim",
    }
