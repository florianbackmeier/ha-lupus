"""Config flow tests, driven through hass.config_entries.flow."""

import importlib.resources
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from lupus import (
    LupusAuthenticationError,
    LupusConnectionError,
    LupusResponseError,
    LupusTimeoutError,
    clean_json_text,
)
from lupus.testing import FakePanel

from .conftest import DOMAIN, PASSWORD, USERNAME, WRONG_PASSWORD, entry_data

TITLE = "Lupus Electronics XT"
GET_JSON = "custom_components.lupus.config_flow.LupusClient.get_json"
# Device ids of the default FakePanel fixture (synthetic_xt2): the D-19 fingerprint.
FIXTURE_DEVICE_IDS = ["dev-1", "dev-2", "dev-3"]
TRANSLATIONS = (
    Path(__file__).parents[1] / "custom_components" / "lupus" / "translations"
)


def fixture_json(endpoint: str) -> Any:
    """The synthetic_xt2 answer of an endpoint, as parsed JSON."""
    name = endpoint.rsplit("/", 1)[-1]
    folder = importlib.resources.files("lupus.testing") / "fixtures" / "synthetic_xt2"
    return json.loads(clean_json_text((folder / f"{name}.txt").read_text()))


async def reachable_get_json(endpoint: str, *args: Any, **kwargs: Any) -> Any:
    """Stand-in for LupusClient.get_json that answers like a healthy panel."""
    return fixture_json(endpoint)


def make_entry(
    host: str,
    password: str = PASSWORD,
    device_ids: tuple[str, ...] = ("dev-1", "dev-2", "dev-3"),
    **kwargs: Any,
) -> MockConfigEntry:
    """A stored entry with the device fingerprint (D-19)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=TITLE,
        data=entry_data(host, password) | {"device_ids": list(device_ids)},
        **kwargs,
    )


def schema_keys(result: Any) -> list[str]:
    return [str(key) for key in result["data_schema"].schema]


def suggested(result: Any) -> dict[str, Any]:
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }


async def start_flow(hass: HomeAssistant) -> str:
    """Open the user step and return the flow id."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    return result["flow_id"]


async def test_user_flow_success(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    user_input: dict[str, str | bool],
    mock_setup_entry: AsyncMock,
) -> None:
    """A valid submit creates the entry with the input as data."""
    flow_id = await start_flow(hass)

    result = await hass.config_entries.flow.async_configure(flow_id, user_input)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TITLE
    assert result["data"] == user_input | {"device_ids": FIXTURE_DEVICE_IDS}
    assert result["result"].unique_id is None
    # The device fingerprint needs the device lists after the connection test.
    assert [r.endpoint.rsplit("/", 1)[-1] for r in fake_panel.request_log][:2] == [
        "tokenGet",
        "panelCondGet",
    ]
    assert len(mock_setup_entry.mock_calls) == 1


async def test_invalid_auth_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    user_input: dict[str, str | bool],
    mock_setup_entry: AsyncMock,
) -> None:
    """A wrong password shows invalid_auth; the right one then succeeds."""
    flow_id = await start_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        flow_id, entry_data(fake_panel.host, WRONG_PASSWORD)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_cannot_connect_recovers(
    hass: HomeAssistant,
    closed_port_host: str,
    user_input: dict[str, str | bool],
    mock_setup_entry: AsyncMock,
) -> None:
    """A closed port shows cannot_connect; the right host then succeeds."""
    flow_id = await start_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        flow_id, entry_data(closed_port_host)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_panel_error_status_is_unknown_and_recovers(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    user_input: dict[str, str | bool],
    mock_setup_entry: AsyncMock,
) -> None:
    """HTTP 500 from the panel shows unknown; a retry then succeeds."""
    flow_id = await start_flow(hass)
    fake_panel.fail_next(500)

    result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}

    result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(LupusAuthenticationError, "invalid_auth", id="auth"),
        pytest.param(LupusConnectionError, "cannot_connect", id="connection"),
        pytest.param(LupusTimeoutError, "cannot_connect", id="timeout"),
        pytest.param(LupusResponseError, "unknown", id="response"),
        pytest.param(RuntimeError, "unknown", id="unexpected"),
    ],
)
async def test_library_errors_map_to_form_errors(
    hass: HomeAssistant,
    user_input: dict[str, str | bool],
    mock_setup_entry: AsyncMock,
    error: type[Exception],
    expected: str,
) -> None:
    """Each exception raised by the client maps to its form error and recovers."""
    flow_id = await start_flow(hass)

    with patch(GET_JSON, new=AsyncMock(side_effect=error("boom"))):
        result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda d: d | {"ssl": True, "verify_ssl": True}, id="https"),
        pytest.param(lambda d: d | {"ssl": False, "verify_ssl": False}, id="http"),
    ],
)
async def test_ssl_options_reach_the_client(
    hass: HomeAssistant,
    user_input: dict[str, str | bool],
    mock_setup_entry: AsyncMock,
    mutate: Callable[[dict[str, str | bool]], dict[str, str | bool]],
) -> None:
    """The ssl and verify_ssl fields are passed to LupusClient and stored as given."""
    flow_id = await start_flow(hass)
    submitted = mutate(user_input)

    with (
        patch("custom_components.lupus.config_flow.LupusClient") as client_cls,
        patch(
            "custom_components.lupus.config_flow.async_get_clientsession"
        ) as get_session,
    ):
        client_cls.return_value.get_json = AsyncMock(side_effect=reachable_get_json)
        result = await hass.config_entries.flow.async_configure(flow_id, submitted)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == submitted | {"device_ids": FIXTURE_DEVICE_IDS}
    get_session.assert_called_once_with(hass, verify_ssl=submitted["verify_ssl"])
    client_cls.assert_called_once_with(
        get_session.return_value,
        submitted["host"],
        submitted["username"],
        submitted["password"],
        https=submitted["ssl"],
        verify_ssl=submitted["verify_ssl"],
    )
    awaited = [
        call.args[0] for call in client_cls.return_value.get_json.await_args_list
    ]
    assert "/action/panelCondGet" in awaited


@pytest.mark.parametrize(
    ("stored_host", "submitted_host"),
    [
        pytest.param("panel.example:8080", " panel.example:8080 ", id="whitespace"),
        pytest.param("Panel.Example:8080", "panel.example:8080", id="case"),
        pytest.param("panel.example:8080", "panel.example:8080", id="identical"),
    ],
)
async def test_duplicate_host_aborts(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    stored_host: str,
    submitted_host: str,
) -> None:
    """A second entry for the same normalised host aborts already_configured."""
    make_entry(stored_host).add_to_hass(hass)
    flow_id = await start_flow(hass)

    with patch(GET_JSON, new=AsyncMock(side_effect=reachable_get_json)):
        result = await hass.config_entries.flow.async_configure(
            flow_id, entry_data(submitted_host)
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_step_defaults(hass: HomeAssistant) -> None:
    """ssl and verify_ssl default to False; host, username, password are required."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    assert schema_keys(result) == ["host", "username", "password", "ssl", "verify_ssl"]
    schema = result["data_schema"]
    assert schema is not None
    defaults = {
        str(key): key.default()
        for key in schema.schema
        if str(key) in ("ssl", "verify_ssl")
    }
    assert defaults == {"ssl": False, "verify_ssl": False}


async def test_reauth_form_asks_only_for_the_password(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    entry = make_entry(fake_panel.host, WRONG_PASSWORD)
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert schema_keys(result) == ["password"]


async def test_reauth_success(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_setup_entry: AsyncMock,
) -> None:
    entry = make_entry(fake_panel.host, WRONG_PASSWORD)
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == entry_data(fake_panel.host, PASSWORD) | {
        "device_ids": FIXTURE_DEVICE_IDS
    }
    assert entry.data["username"] == USERNAME
    assert len(mock_setup_entry.mock_calls) == 1


async def test_reauth_wrong_password_recovers(
    hass: HomeAssistant, fake_panel: FakePanel, mock_setup_entry: AsyncMock
) -> None:
    entry = make_entry(fake_panel.host, WRONG_PASSWORD)
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": WRONG_PASSWORD}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )
    assert result["reason"] == "reauth_successful"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(LupusConnectionError, "cannot_connect", id="connection"),
        pytest.param(LupusTimeoutError, "cannot_connect", id="timeout"),
        pytest.param(LupusResponseError, "unknown", id="response"),
        pytest.param(RuntimeError, "unknown", id="unexpected"),
    ],
)
async def test_reauth_errors_recover(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_setup_entry: AsyncMock,
    error: type[Exception],
    expected: str,
) -> None:
    entry = make_entry(fake_panel.host, WRONG_PASSWORD)
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    with patch(GET_JSON, new=AsyncMock(side_effect=error("boom"))):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": PASSWORD}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )
    assert result["reason"] == "reauth_successful"


@pytest.mark.parametrize(
    ("stored_ids", "reason"),
    [
        pytest.param(("other-1", "other-2"), "wrong_panel", id="disjoint"),
        pytest.param(("other-1", "dev-2"), "reauth_successful", id="overlap"),
        pytest.param((), "reauth_successful", id="empty-set-passes"),
    ],
)
async def test_reauth_same_panel_check(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_setup_entry: AsyncMock,
    stored_ids: tuple[str, ...],
    reason: str,
) -> None:
    entry = make_entry(fake_panel.host, WRONG_PASSWORD, stored_ids)
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


async def test_reauth_wrong_panel_keeps_the_password(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    entry = make_entry(fake_panel.host, WRONG_PASSWORD, ("other-1",))
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )

    assert entry.data["password"] == WRONG_PASSWORD


async def test_reconfigure_form_is_prefilled(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    entry = make_entry("stale.invalid:1")
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert suggested(result) == {
        "host": "stale.invalid:1",
        "username": USERNAME,
        "password": PASSWORD,
        "ssl": False,
        "verify_ssl": False,
    }


async def test_reconfigure_success(
    hass: HomeAssistant, fake_panel: FakePanel, mock_setup_entry: AsyncMock
) -> None:
    entry = make_entry("stale.invalid:1")
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    new = entry_data(fake_panel.host) | {"verify_ssl": True}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == new | {"device_ids": FIXTURE_DEVICE_IDS}
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(LupusAuthenticationError, "invalid_auth", id="auth"),
        pytest.param(LupusConnectionError, "cannot_connect", id="connection"),
        pytest.param(LupusTimeoutError, "cannot_connect", id="timeout"),
        pytest.param(LupusResponseError, "unknown", id="response"),
        pytest.param(RuntimeError, "unknown", id="unexpected"),
    ],
)
async def test_reconfigure_errors_recover(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_setup_entry: AsyncMock,
    error: type[Exception],
    expected: str,
) -> None:
    entry = make_entry("stale.invalid:1")
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    new = entry_data(fake_panel.host)

    with patch(GET_JSON, new=AsyncMock(side_effect=error("boom"))):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": expected}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["reason"] == "reconfigure_successful"


@pytest.mark.parametrize(
    ("stored_ids", "reason"),
    [
        pytest.param(("other-1",), "wrong_panel", id="disjoint"),
        pytest.param((), "reconfigure_successful", id="empty-set-passes"),
    ],
)
async def test_reconfigure_same_panel_check(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_setup_entry: AsyncMock,
    stored_ids: tuple[str, ...],
    reason: str,
) -> None:
    entry = make_entry("stale.invalid:1", device_ids=stored_ids)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], entry_data(fake_panel.host)
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


async def test_reconfigure_host_used_by_another_entry_aborts(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    make_entry("taken.example:80").add_to_hass(hass)
    entry = make_entry("stale.invalid:1")
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with patch(GET_JSON, new=AsyncMock(side_effect=reachable_get_json)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], entry_data(" Taken.example:80 ")
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data["host"] == "stale.invalid:1"


MODES = {
    "home1": "armed_home",
    "home2": "armed_night",
    "home3": "armed_custom_bypass",
}


async def open_options(hass: HomeAssistant, entry: MockConfigEntry) -> Any:
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    return result


async def test_options_defaults(hass: HomeAssistant, fake_panel: FakePanel) -> None:
    result = await open_options(hass, make_entry(fake_panel.host))

    assert {"home1", "home2", "home3"} <= set(schema_keys(result))
    assert "code" in schema_keys(result)
    submitted = result["data_schema"]({})
    assert {k: submitted[k] for k in MODES} == MODES


@pytest.mark.parametrize(
    ("extra", "expected_options"),
    [
        pytest.param({}, MODES, id="defaults"),
        pytest.param(
            {"home1": "armed_vacation", "home2": "hidden", "home3": "hidden"},
            {"home1": "armed_vacation", "home2": "hidden", "home3": "hidden"},
            id="hidden-may-repeat",
        ),
        pytest.param(
            {"home1": "armed_night", "home2": "armed_home"},
            {"home1": "armed_night", "home2": "armed_home", "home3": MODES["home3"]},
            id="swapped",
        ),
    ],
)
async def test_options_saved_without_code(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    extra: dict[str, str],
    expected_options: dict[str, str],
) -> None:
    entry = make_entry(fake_panel.host)
    result = await open_options(hass, entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], MODES | extra
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == expected_options
    assert "code" not in entry.options


@pytest.mark.parametrize(
    "submitted",
    [
        pytest.param({"home1": "armed_home", "home2": "armed_home"}, id="1-and-2"),
        pytest.param({"home2": "armed_custom_bypass"}, id="2-and-3"),
        pytest.param({"home1": "armed_custom_bypass"}, id="1-and-3"),
    ],
)
async def test_options_duplicate_state_rejected(
    hass: HomeAssistant, fake_panel: FakePanel, submitted: dict[str, str]
) -> None:
    entry = make_entry(fake_panel.host)
    result = await open_options(hass, entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], MODES | submitted
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["errors"] == {"base": "duplicate_state"}
    assert entry.options == {}

    result = await hass.config_entries.options.async_configure(result["flow_id"], MODES)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize("code", ["1234", "12345678"])
async def test_options_valid_code_is_stored(
    hass: HomeAssistant, fake_panel: FakePanel, code: str
) -> None:
    entry = make_entry(fake_panel.host)
    result = await open_options(hass, entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], MODES | {"code": code}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["code"]
    assert {k: entry.options[k] for k in MODES} == MODES


@pytest.mark.parametrize(
    "code",
    [
        pytest.param("123", id="too-short"),
        pytest.param("123456789", id="too-long"),
        pytest.param("12a4", id="letters"),
        pytest.param("12 4", id="space"),
        pytest.param("-123", id="sign"),
        pytest.param("\u0661\u0662\u0663\u0664", id="non-ascii-digits"),
    ],
)
async def test_options_invalid_code_rejected(
    hass: HomeAssistant, fake_panel: FakePanel, code: str
) -> None:
    entry = make_entry(fake_panel.host)
    result = await open_options(hass, entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], MODES | {"code": code}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"code": "invalid_code"}
    assert "code" not in entry.options


@pytest.mark.parametrize(
    "submitted",
    [
        pytest.param({"code": ""}, id="empty"),
        pytest.param({}, id="missing"),
    ],
)
async def test_options_empty_or_missing_code_removes_it(
    hass: HomeAssistant, fake_panel: FakePanel, submitted: dict[str, str]
) -> None:
    entry = make_entry(fake_panel.host, options=MODES | {"code": "stored"})
    result = await open_options(hass, entry)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], MODES | submitted
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "code" not in entry.options


def lookup(document: dict[str, Any], path: str) -> Any:
    node: Any = document
    for part in path.split("."):
        node = node[part]
    return node


STEP_FIELDS = {
    "config.step.user.data": ["host", "username", "password", "ssl", "verify_ssl"],
    "config.step.reauth_confirm.data": ["password"],
    "config.step.reconfigure.data": [
        "host",
        "username",
        "password",
        "ssl",
        "verify_ssl",
    ],
    "options.step.init.data": ["home1", "home2", "home3", "code"],
    "config.error": ["cannot_connect", "invalid_auth", "unknown"],
    "config.abort": [
        "already_configured",
        "wrong_panel",
        "reauth_successful",
        "reconfigure_successful",
    ],
    "options.error": ["duplicate_state", "invalid_code"],
}


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize(("path", "keys"), STEP_FIELDS.items())
def test_translations_are_complete(language: str, path: str, keys: list[str]) -> None:
    document = json.loads((TRANSLATIONS / f"{language}.json").read_text())

    section = lookup(document, path)

    assert set(keys) <= set(section)
    assert all(section[key].strip() for key in keys)


@pytest.mark.parametrize(
    "path",
    [
        "config.step.user.title",
        "config.step.reauth_confirm.title",
        "config.step.reconfigure.title",
        "options.step.init.title",
    ],
)
@pytest.mark.parametrize("language", ["en", "de"])
def test_step_titles_exist(language: str, path: str) -> None:
    document = json.loads((TRANSLATIONS / f"{language}.json").read_text())

    assert lookup(document, path).strip()
