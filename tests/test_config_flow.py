"""Config flow tests, driven through hass.config_entries.flow."""

from collections.abc import Callable
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from lupus.testing import FakePanel

from lupus import (
    LupusAuthenticationError,
    LupusConnectionError,
    LupusResponseError,
    LupusTimeoutError,
)

from .conftest import DOMAIN, WRONG_PASSWORD, entry_data

TITLE = "Lupus Electronics XT"
GET_JSON = "custom_components.lupus.config_flow.LupusClient.get_json"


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
    assert result["data"] == user_input
    assert [r.endpoint.rsplit("/", 1)[-1] for r in fake_panel.request_log] == [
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
        client_cls.return_value.get_json = AsyncMock(return_value={})
        result = await hass.config_entries.flow.async_configure(flow_id, submitted)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == submitted
    get_session.assert_called_once_with(hass, verify_ssl=submitted["verify_ssl"])
    client_cls.assert_called_once_with(
        get_session.return_value,
        submitted["host"],
        submitted["username"],
        submitted["password"],
        https=submitted["ssl"],
        verify_ssl=submitted["verify_ssl"],
    )
    client_cls.return_value.get_json.assert_awaited_once_with("/action/panelCondGet")
