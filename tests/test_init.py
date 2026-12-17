"""Setup and unload through Home Assistant against a real localhost FakePanel."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus import PLATFORMS, LupusData
from lupus import (
    LupusAuthenticationError,
    LupusCommandError,
    LupusConnectionError,
    LupusPanel,
    LupusResponseError,
    LupusTimeoutError,
)
from lupus.models import ArmMode
from lupus.testing import FakePanel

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
    # Phase 3: the fast coordinator's first refresh reads all three fast endpoints.
    assert logged(fake_panel)[:4] == [
        ("GET", "tokenGet"),
        ("GET", "panelCondGet"),
        ("GET", "deviceListGet"),
        ("GET", "deviceListPSSGet"),
    ]
    token_request, cond_request = fake_panel.request_log[:2]
    headers = {k.lower(): v for k, v in cond_request.headers.items()}
    token_headers = {k.lower(): v for k, v in token_request.headers.items()}
    basic_ok = headers["authorization"] == basic(USERNAME, PASSWORD)
    token_basic_ok = token_headers["authorization"] == basic(USERNAME, PASSWORD)
    has_token = bool(headers.get("x-token"))
    token_request_has_no_token = "x-token" not in token_headers
    statuses = [r.status for r in fake_panel.request_log[:2]]
    assert basic_ok
    assert token_basic_ok
    assert has_token
    assert token_request_has_no_token
    assert statuses == [200, 200]

    fake_panel.request_log.clear()
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert logged(fake_panel)[-1] == ("GET", "logout")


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
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [(f["context"]["source"], f["context"]["entry_id"]) for f in flows] == [
        ("reauth", entry.entry_id)
    ]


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


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def test_platforms() -> None:
    assert set(PLATFORMS) == {
        Platform.ALARM_CONTROL_PANEL,
        Platform.BINARY_SENSOR,
        Platform.EVENT,
        Platform.SENSOR,
    }


async def test_runtime_data(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """runtime_data holds client, panel and both coordinators."""
    # Imported here so the unchanged tests of this module do not fail on the import.
    from custom_components.lupus.coordinator import (
        LupusFastCoordinator,
        LupusSlowCoordinator,
    )

    await setup_entry(hass, mock_config_entry)

    data = mock_config_entry.runtime_data
    assert isinstance(data, LupusData)
    assert isinstance(data.panel, LupusPanel)
    assert isinstance(data.fast, LupusFastCoordinator)
    assert isinstance(data.slow, LupusSlowCoordinator)
    assert data.client is not None
    assert data.fast.last_update_success
    assert data.slow.last_update_success
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_slow_first_refresh_does_not_block_setup(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A slow cycle that never finishes leaves the entry LOADED; unload cancels it."""
    never = asyncio.Event()

    async def hang(self: LupusPanel) -> None:
        await never.wait()

    with patch("lupus.LupusPanel.async_update_slow", new=hang):
        await setup_entry(hass, mock_config_entry)
        assert mock_config_entry.state is ConfigEntryState.LOADED
        assert mock_config_entry.runtime_data.slow.data is None
        await hass.config_entries.async_unload(mock_config_entry.entry_id)

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_slow_failure_does_not_fail_setup(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """A failing slow-only endpoint never affects the entry state."""
    fake_panel.fail_endpoint("deviceListUPICGet", 500, times=20)

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data.fast.last_update_success
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_unload_shuts_the_panel_down_then_logs_out(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """After unload writes are refused (async_shutdown ran) and logout was sent last."""
    await setup_entry(hass, mock_config_entry)
    panel = mock_config_entry.runtime_data.panel
    fake_panel.request_log.clear()

    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert logged(fake_panel)[-1] == ("GET", "logout")
    with pytest.raises(LupusCommandError):
        await panel.async_set_mode(1, ArmMode.ARMED)
    assert list(fake_panel.writes) == []


async def test_options_update_reloads_entry(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """Changing the options sets the entry up a second time."""
    await setup_entry(hass, mock_config_entry)
    assert logged(fake_panel).count(("GET", "tokenGet")) == 1

    hass.config_entries.async_update_entry(mock_config_entry, options={"code": "1234"})
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert logged(fake_panel).count(("GET", "tokenGet")) == 2
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_migrate_current_version_loads(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    """Version 1.1 entries load through the migration skeleton."""
    entry = MockConfigEntry(
        domain=DOMAIN, data=entry_data(fake_panel.host), version=1, minor_version=1
    )

    await setup_entry(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)


async def test_migrate_future_version_is_refused(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    """A newer major version cannot be downgraded: MIGRATION_ERROR."""
    entry = MockConfigEntry(
        domain=DOMAIN, data=entry_data(fake_panel.host), version=2, minor_version=1
    )

    await setup_entry(hass, entry)

    assert entry.state is ConfigEntryState.MIGRATION_ERROR
