"""Setup and unload through Home Assistant against a real localhost FakePanel."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from lupus.testing import FakePanel
from pytest_homeassistant.common import MockConfigEntry

from lupus import (
    LupusAuthenticationError,
    LupusConnectionError,
    LupusResponseError,
    LupusTimeoutError,
)

from .conftest import DOMAIN, PASSWORD, USERNAME, WRONG_PASSWORD, entry_data
from .test_harness import basic


def logged(panel: FakePanel) -> list[tuple[str, str]]:
    """(method, endpoint name) of every request the panel received."""
    return [(r.method, r.endpoint.rsplit("/", 1)[-1]) for r in panel.request_log]


async def test_setup_and_unload(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """Harness spike: load against a real localhost panel, then unload cleanly."""
    mock_config_entry.add_to_hass(hass)

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert logged(fake_panel) == [("GET", "tokenGet"), ("GET", "panelCondGet")]
    token_request, cond_request = fake_panel.request_log
    headers = {k.lower(): v for k, v in cond_request.headers.items()}
    token_headers = {k.lower(): v for k, v in token_request.headers.items()}
    basic_ok = headers["authorization"] == basic(USERNAME, PASSWORD)
    token_basic_ok = token_headers["authorization"] == basic(USERNAME, PASSWORD)
    has_token = bool(headers.get("x-token"))
    token_request_has_no_token = "x-token" not in token_headers
    statuses = [r.status for r in fake_panel.request_log]
    assert basic_ok
    assert token_basic_ok
    assert has_token
    assert token_request_has_no_token
    assert statuses == [200, 200]

    fake_panel.request_log.clear()
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert ("GET", "logout") in logged(fake_panel)


async def test_wrong_password_sets_setup_error(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    """401 during setup: SETUP_ERROR."""
    entry = MockConfigEntry(
        domain=DOMAIN, data=entry_data(fake_panel.host, WRONG_PASSWORD)
    )
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    # The reauth-flow-in-progress assertion is added in Phase 3 (reauth + unique id).


async def test_unreachable_panel_retries(
    hass: HomeAssistant, closed_port_host: str
) -> None:
    """A refused connection during setup: SETUP_RETRY, no reauth flow."""
    entry = MockConfigEntry(domain=DOMAIN, data=entry_data(closed_port_host))
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []
    await hass.config_entries.async_unload(entry.entry_id)


async def test_panel_error_status_retries(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """HTTP 500 on panelCondGet (a LupusResponseError): SETUP_RETRY."""
    fake_panel.fail_next(500)
    mock_config_entry.add_to_hass(hass)

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("error", "state"),
    [
        pytest.param(
            LupusTimeoutError, ConfigEntryState.SETUP_RETRY, id="timeout-retries"
        ),
        pytest.param(
            LupusConnectionError, ConfigEntryState.SETUP_RETRY, id="connection-retries"
        ),
        pytest.param(
            LupusResponseError, ConfigEntryState.SETUP_RETRY, id="response-retries"
        ),
        pytest.param(
            LupusAuthenticationError,
            ConfigEntryState.SETUP_ERROR,
            id="auth-fails",
        ),
    ],
)
async def test_setup_error_mapping(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    error: type[Exception],
    state: ConfigEntryState,
) -> None:
    """Each library error maps to the specified entry state."""
    mock_config_entry.add_to_hass(hass)

    with patch("lupus.LupusClient.get_json", new=AsyncMock(side_effect=error("boom"))):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state is state
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
