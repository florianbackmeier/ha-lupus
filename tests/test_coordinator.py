"""Fast and slow coordinators and the pending-state bridge, driven through HA."""

import asyncio
import dataclasses
import importlib.resources
import logging
from datetime import timedelta
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.lupus.coordinator import (
    LupusFastCoordinator,
    LupusSlowCoordinator,
    PanelSnapshot,
)
from lupus import (
    LupusAuthenticationError,
    LupusConnectionError,
    LupusError,
    LupusOverloadError,
    LupusPanel,
    LupusResponseError,
    LupusTimeoutError,
)
from lupus.models import ArmMode
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import load as load_all
from .helpers import set_sensors

FAST_INTERVAL = timedelta(seconds=2)
DEAD = "{WEB_MSG_RSSI}\t0"
COORDINATOR_LOGGER = "custom_components.lupus"


async def load(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float = 2
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    # Loopback HTTP I/O is not awaited by block_till_done; the loop clock is frozen,
    # so only zero sleeps let the refresh task finish.
    for _ in range(200):
        await asyncio.sleep(0)


def panel_cond_with_alarm(alarm_ex: int) -> str:
    fixture = (
        importlib.resources.files("lupus.testing")
        / "fixtures"
        / "synthetic_xt2"
        / "panelCondGet.txt"
    )
    return fixture.read_text().replace('"alarm_ex":0', f'"alarm_ex":{alarm_ex}')


def polls(panel: FakePanel) -> int:
    return sum(r.endpoint.endswith("panelCondGet") for r in panel.request_log)


def slow_polls(panel: FakePanel) -> int:
    return sum(r.endpoint.endswith("logsGet") for r in panel.request_log)


def lupus_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    # HA's own coordinator records reuse our logger name; count only ours.
    return [
        r
        for r in caplog.records
        if r.pathname.endswith("custom_components/lupus/coordinator.py")
    ]


async def test_coordinator_configuration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Intervals and always_update per the polling budget (testing strategy §6)."""
    await load(hass, mock_config_entry)
    fast = mock_config_entry.runtime_data.fast
    slow = mock_config_entry.runtime_data.slow

    assert isinstance(fast, LupusFastCoordinator)
    assert isinstance(slow, LupusSlowCoordinator)
    assert isinstance(fast, DataUpdateCoordinator)
    assert isinstance(slow, DataUpdateCoordinator)
    assert fast.update_interval == FAST_INTERVAL
    assert slow.update_interval == timedelta(seconds=60)
    assert fast.always_update is False
    assert slow.always_update is False
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_data_is_a_frozen_snapshot_of_the_panel(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    data = mock_config_entry.runtime_data
    snapshot = data.fast.data

    assert isinstance(snapshot, PanelSnapshot)
    assert snapshot.status == data.panel.status
    assert dict(snapshot.devices) == dict(data.panel.devices)
    assert snapshot.devices
    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.status = None  # type: ignore[misc]
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_unchanged_poll_fires_no_listener_changed_poll_does(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    fast = mock_config_entry.runtime_data.fast
    # The first poll can still merge slow-cycle form data into the devices; awaiting the
    # refresh itself avoids racing the loopback I/O of a timed tick.
    await fast.async_refresh()
    await tick(hass, freezer)
    calls: list[int] = []
    unsubscribe = fast.async_add_listener(lambda: calls.append(1))
    before = polls(fake_panel)

    await tick(hass, freezer)

    assert polls(fake_panel) == before + 1
    assert calls == []

    fake_panel.set_response("panelCondGet", panel_cond_with_alarm(1))
    await tick(hass, freezer)

    assert polls(fake_panel) == before + 2
    assert calls == [1]
    unsubscribe()
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_pending_event_updates_listeners_without_a_poll(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    data = mock_config_entry.runtime_data
    calls: list[int] = []
    unsubscribe = data.fast.async_add_listener(lambda: calls.append(1))
    before = polls(fake_panel)

    await data.panel.async_set_mode(1, ArmMode.ARMED)

    assert calls
    assert polls(fake_panel) == before
    unsubscribe()
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(LupusTimeoutError("t"), id="timeout"),
        pytest.param(LupusConnectionError("c"), id="connection"),
        pytest.param(LupusResponseError("r"), id="response"),
        pytest.param(LupusError("e"), id="generic"),
    ],
)
@pytest.mark.parametrize("method", ["async_update_fast", "async_update_slow"])
async def test_library_errors_become_translated_update_failed(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    method: str,
    error: LupusError,
) -> None:
    await load(hass, mock_config_entry)
    data = mock_config_entry.runtime_data
    coordinator = data.fast if method == "async_update_fast" else data.slow

    with patch.object(LupusPanel, method, side_effect=error):
        await coordinator.async_refresh()

    assert coordinator.last_update_success is False
    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert coordinator.last_exception.translation_domain == DOMAIN
    assert coordinator.last_exception.translation_key == "cannot_connect"
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [
        pytest.param(7.0, 7.0, id="hint"),
        pytest.param(None, None, id="no-hint"),
    ],
)
@pytest.mark.parametrize("method", ["async_update_fast", "async_update_slow"])
async def test_overload_carries_retry_after(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    method: str,
    retry_after: float | None,
    expected: float | None,
) -> None:
    await load(hass, mock_config_entry)
    data = mock_config_entry.runtime_data
    coordinator = data.fast if method == "async_update_fast" else data.slow
    error = LupusOverloadError("busy", status=429, retry_after=retry_after)

    with patch.object(LupusPanel, method, side_effect=error):
        await coordinator.async_refresh()

    assert coordinator.last_update_success is False
    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert coordinator.last_exception.retry_after == expected
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize("method", ["async_update_fast", "async_update_slow"])
async def test_auth_error_starts_reauth(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, method: str
) -> None:
    await load(hass, mock_config_entry)
    data = mock_config_entry.runtime_data
    coordinator = data.fast if method == "async_update_fast" else data.slow

    with patch.object(LupusPanel, method, side_effect=LupusAuthenticationError("no")):
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    assert coordinator.last_update_success is False
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_real_http_error_marks_update_failed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    mock_config_entry.runtime_data.fast.async_add_listener(lambda: None)
    fast = mock_config_entry.runtime_data.fast
    fake_panel.fail_endpoint("panelCondGet", 500)

    await tick(hass, freezer)

    assert fast.last_update_success is False
    assert mock_config_entry.state is ConfigEntryState.LOADED
    await tick(hass, freezer)
    assert fast.last_update_success is True
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_overload_status_sets_retry_after_from_header(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    mock_config_entry.runtime_data.fast.async_add_listener(lambda: None)
    fast = mock_config_entry.runtime_data.fast
    fake_panel.fail_endpoint("panelCondGet", 429, headers={"Retry-After": "7"})

    await tick(hass, freezer)

    assert isinstance(fast.last_exception, UpdateFailed)
    assert fast.last_exception.retry_after == 7.0
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_unavailable_and_recovery_are_logged_once_at_info(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only the fast coordinator logs, at INFO, when it drops and when it recovers."""
    caplog.set_level(logging.DEBUG)
    await load(hass, mock_config_entry)
    mock_config_entry.runtime_data.fast.async_add_listener(lambda: None)
    assert lupus_records(caplog) == []  # no log on the first success

    fake_panel.fail_endpoint("panelCondGet", 500, times=3)
    for _ in range(3):
        await tick(hass, freezer)
    assert [r.levelno for r in lupus_records(caplog)] == [logging.INFO]

    await tick(hass, freezer)
    assert mock_config_entry.runtime_data.fast.last_update_success is True
    assert [r.levelno for r in lupus_records(caplog)] == [logging.INFO, logging.INFO]

    await tick(hass, freezer)
    assert len(lupus_records(caplog)) == 2
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(LupusConnectionError("down"), id="connection"),
        pytest.param(LupusTimeoutError("slow"), id="timeout"),
    ],
)
async def test_slow_coordinator_logs_nothing_of_its_own(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    error: LupusError,
) -> None:
    caplog.set_level(logging.DEBUG)
    await load_all(hass, mock_config_entry)
    slow = mock_config_entry.runtime_data.slow
    caplog.clear()

    with patch.object(LupusPanel, "async_update_slow", side_effect=error):
        await slow.async_refresh()
    assert slow.last_update_success is False
    await slow.async_refresh()
    assert slow.last_update_success is True

    assert lupus_records(caplog) == []
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_device_reachability_changes_are_logged_once_without_the_name(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    await load_all(hass, mock_config_entry)
    assert lupus_records(caplog) == []

    set_sensors(fake_panel, update={"dev-1": {"rssi": DEAD}})
    await tick(hass, freezer)
    await tick(hass, freezer)
    await tick(hass, freezer)

    dropped = lupus_records(caplog)
    assert [r.levelno for r in dropped] == [logging.INFO]
    assert "dev-1" in dropped[0].getMessage()
    assert "Device 1" not in dropped[0].getMessage()

    set_sensors(fake_panel)
    await tick(hass, freezer)
    await tick(hass, freezer)

    recovered = lupus_records(caplog)
    assert [r.levelno for r in recovered] == [logging.INFO, logging.INFO]
    assert "dev-1" in recovered[1].getMessage()
    assert "Device 1" not in recovered[1].getMessage()
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_slow_coordinator_keeps_polling_with_every_slow_entity_disabled(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The event entity is disabled by default; its absence must not stop the cycle."""
    await load_all(hass, mock_config_entry)
    first = slow_polls(fake_panel)
    assert first >= 1

    await tick(hass, freezer, 61)
    second = slow_polls(fake_panel)
    await tick(hass, freezer, 61)

    assert second == first + 1
    assert slow_polls(fake_panel) == second + 1
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
