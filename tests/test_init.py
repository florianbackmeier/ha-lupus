"""Setup and unload through Home Assistant against a real localhost FakePanel."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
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
from .helpers import save_options, set_sensors, tick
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
        Platform.BUTTON,
        Platform.CAMERA,
        Platform.CLIMATE,
        Platform.COVER,
        Platform.EVENT,
        Platform.LIGHT,
        Platform.LOCK,
        Platform.NUMBER,
        Platform.SELECT,
        Platform.SENSOR,
        Platform.SWITCH,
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


async def test_saving_options_reloads_the_entry_exactly_once(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The options flow is a reload flow; there is no update listener on top of it."""
    await setup_entry(hass, mock_config_entry)
    assert logged(fake_panel).count(("GET", "tokenGet")) == 1

    await save_options(hass, mock_config_entry, code="1234")

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert logged(fake_panel).count(("GET", "tokenGet")) == 2
    assert mock_config_entry.update_listeners == []
    assert "update listener" not in caplog.text
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_options_flow_without_changes_does_not_reload(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, mock_config_entry)
    await save_options(hass, mock_config_entry)
    before = logged(fake_panel).count(("GET", "tokenGet"))

    await save_options(hass, mock_config_entry)

    assert logged(fake_panel).count(("GET", "tokenGet")) == before
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


def test_config_schema_rejects_yaml_setup(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    from custom_components.lupus import CONFIG_SCHEMA

    assert CONFIG_SCHEMA({}) == {}
    assert CONFIG_SCHEMA({"other": 1}) == {"other": 1}
    assert "does not support YAML setup" not in caplog.text

    assert CONFIG_SCHEMA({DOMAIN: {}}) == {DOMAIN: {}}

    assert "does not support YAML setup" in caplog.text
    assert ir.async_get(hass).async_get_issue(
        "homeassistant", f"config_entry_only_{DOMAIN}"
    )


async def test_yaml_key_is_reported_when_home_assistant_sets_the_domain_up(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    await async_setup_component(hass, DOMAIN, {DOMAIN: {"x": 1}})

    assert "does not support YAML setup" in caplog.text


@pytest.mark.parametrize(
    ("fault", "state"),
    [
        pytest.param(500, ConfigEntryState.SETUP_RETRY, id="response-error-retries"),
        pytest.param(401, ConfigEntryState.SETUP_ERROR, id="auth-error-fails"),
    ],
)
async def test_failed_first_refresh_shuts_the_panel_down_and_logs_out(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    fault: int,
    state: ConfigEntryState,
) -> None:
    original = LupusPanel.async_shutdown
    fake_panel.fail_endpoint("panelCondGet", fault, times=5)
    mock_config_entry.add_to_hass(hass)

    with patch.object(
        LupusPanel, "async_shutdown", autospec=True, side_effect=original
    ) as shutdown:
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state is state
    shutdown.assert_awaited_once()
    assert logged(fake_panel)[-1] == ("GET", "logout")
    assert fake_panel.max_concurrent == 1
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


def stored_ids(entry: MockConfigEntry) -> list[str] | None:
    ids: list[str] | None = entry.data.get("device_ids")
    return ids


async def test_the_first_poll_fills_an_empty_device_id_set(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    assert "device_ids" not in mock_config_entry.data

    await setup_entry(hass, mock_config_entry)

    assert stored_ids(mock_config_entry) == ["dev-1", "dev-2", "dev-3"]
    assert logged(fake_panel).count(("GET", "tokenGet")) == 1  # updated, not reloaded
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_a_stale_device_id_set_is_replaced_without_a_reload(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=entry_data(fake_panel.host) | {"device_ids": ["old-1", "dev-2"]},
    )

    await setup_entry(hass, entry)

    assert stored_ids(entry) == ["dev-1", "dev-2", "dev-3"]
    assert logged(fake_panel).count(("GET", "tokenGet")) == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_new_device_updates_the_stored_ids_once(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    from .helpers import sensor_row

    await setup_entry(hass, mock_config_entry)
    with patch.object(
        hass.config_entries,
        "async_update_entry",
        wraps=hass.config_entries.async_update_entry,
    ) as update:
        set_sensors(fake_panel, add=[sensor_row("dev-9", 9)])
        for _ in range(4):
            await tick(hass, freezer)

    assert stored_ids(mock_config_entry) == ["dev-1", "dev-2", "dev-3", "dev-9"]
    assert update.call_count == 1
    assert logged(fake_panel).count(("GET", "tokenGet")) == 1
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_unchanged_device_ids_cause_no_entry_updates(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, mock_config_entry)
    with patch.object(
        hass.config_entries,
        "async_update_entry",
        wraps=hass.config_entries.async_update_entry,
    ) as update:
        for _ in range(4):
            await tick(hass, freezer)

    assert update.call_count == 0
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_an_empty_live_device_set_never_replaces_the_stored_one(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, mock_config_entry)
    before = stored_ids(mock_config_entry)

    fake_panel.set_response("deviceListGet", {"senrows": [], "unixtime": 0})
    fake_panel.set_response("deviceListPSSGet", {"pssrows": []})
    for _ in range(4):
        await tick(hass, freezer)

    assert before == ["dev-1", "dev-2", "dev-3"]
    assert stored_ids(mock_config_entry) == before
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
