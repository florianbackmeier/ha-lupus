"""LupusPanel.async_shutdown: timers, flush tasks, retry loops, late errors."""

from __future__ import annotations

import asyncio
import gc
import time
from typing import TYPE_CHECKING, Any

import pytest
from write_helpers import FULL, Events, FakeSleep

import lupus
from lupus import LupusCommandError, LupusPanel
from lupus.commands import LockAction, ShutterAction
from lupus.models import ArmMode

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from conftest import ClientFactory, PanelStarter

    from lupus.testing import FakePanel

type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]
type Call = Callable[[Any], Awaitable[Any]]

STALE = {"apply_delay": 30.0}
NUMBER = "+10000000001"


@pytest.fixture
def build(start_panel: PanelStarter, make_client: ClientFactory) -> Builder:
    async def _build(
        fixture: str = FULL,
        *,
        fake_args: dict[str, Any] | None = None,
        **panel_kwargs: Any,
    ) -> Built:
        fake = await start_panel(fixture=fixture, **(fake_args or {}))
        options: dict[str, Any] = {
            "form_budget": 0,
            "debounce": 0.0,
            "sleep": FakeSleep(),
        } | panel_kwargs
        panel = LupusPanel(make_client(fake.host), **options)
        await panel.async_update_fast()
        await panel.async_update_slow()
        return fake, panel

    return _build


@pytest.fixture
async def loop_errors() -> AsyncIterator[list[dict[str, Any]]]:
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()
    errors: list[dict[str, Any]] = []
    loop.set_exception_handler(lambda _loop, context: errors.append(context))
    yield errors
    loop.set_exception_handler(previous)


def level_writes(fake: FakePanel) -> list[str]:
    return [
        r.endpoint for r in fake.writes if r.endpoint.endswith("deviceSwitchDimmerPost")
    ]


async def test_shutdown_cancels_the_debounce_timer(build: Builder) -> None:
    fake, panel = await build(debounce=0.3)
    task = asyncio.create_task(panel.async_set_level("syn-08", 40))
    await asyncio.sleep(0)
    await panel.async_shutdown()
    await asyncio.sleep(0.6)
    assert level_writes(fake) == []
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_every_waiting_caller_is_cancelled(build: Builder) -> None:
    _, panel = await build(debounce=0.3)
    tasks = [
        asyncio.create_task(panel.async_set_level("syn-08", 10)),
        asyncio.create_task(panel.async_set_level("syn-08", 20)),
        asyncio.create_task(panel.async_thermostat_setpoint("syn-12", 21)),
    ]
    await asyncio.sleep(0)
    await panel.async_shutdown()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert [isinstance(r, asyncio.CancelledError) for r in results] == [True] * 3


async def test_shutdown_twice_and_without_work_is_fine(build: Builder) -> None:
    _, panel = await build()
    await panel.async_shutdown()
    await panel.async_shutdown()


async def test_shutdown_cancels_the_flush_in_flight_and_leaves_no_task_behind(
    build: Builder,
) -> None:
    fake, panel = await build(debounce=0.05)
    before = asyncio.all_tasks()
    fake.latency = 0.5
    caller = asyncio.create_task(panel.async_set_level("syn-08", 40))
    await asyncio.sleep(0.2)
    await panel.async_shutdown()
    await asyncio.gather(caller, return_exceptions=True)
    await asyncio.sleep(0.05)
    assert asyncio.all_tasks() - before == set()


async def test_the_lock_retry_loop_ends_at_shutdown(build: Builder) -> None:
    fake, panel = await build(sleep=asyncio.sleep, lock_retry_delay=0.05)
    fake.write_result(0, times=50, endpoint="nukiCmd")
    caller = asyncio.create_task(panel.async_lock("syn-07", LockAction.LOCK))
    await asyncio.sleep(0.12)
    await panel.async_shutdown()
    attempts = len(fake.writes)
    await asyncio.sleep(0.4)
    result = (await asyncio.gather(caller, return_exceptions=True))[0]
    assert 0 < attempts < 10
    assert len(fake.writes) == attempts
    assert isinstance(result, asyncio.CancelledError | LupusCommandError)


async def test_no_pending_event_fires_after_shutdown(build: Builder) -> None:
    _, panel = await build(fake_args=STALE, clock=time.monotonic, hold_window=0.2)
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    await panel.async_shutdown()
    await asyncio.sleep(0.5)
    panel.expire_pending()
    assert events.kinds == ["PENDING"]


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda p: p.async_set_mode(1, ArmMode.ARMED), id="mode"),
        pytest.param(lambda p: p.async_switch("syn-15", True), id="switch"),
        pytest.param(lambda p: p.async_cover("syn-10", ShutterAction.UP), id="cover"),
        pytest.param(lambda p: p.async_set_level("syn-08", 10), id="level"),
        pytest.param(lambda p: p.async_set_hue_color("syn-09", 10, 10), id="hue"),
        pytest.param(lambda p: p.async_set_color_temp("syn-09", 3000), id="ctemp"),
        pytest.param(
            lambda p: p.async_thermostat_setpoint("syn-12", 21), id="setpoint"
        ),
        pytest.param(lambda p: p.async_thermostat_mode("syn-12", True), id="thermo"),
        pytest.param(lambda p: p.async_set_meter_factor("syn-14", 10), id="meter"),
        pytest.param(lambda p: p.async_lock("syn-07", LockAction.LOCK), id="lock"),
        pytest.param(lambda p: p.async_ir_command("syn-16", 1), id="ir"),
        pytest.param(
            lambda p: p.async_set_device_config("syn-01", {"bypass": True}), id="config"
        ),
        pytest.param(
            lambda p: p.async_send_sms(lupus.SmsProvider.SIM, NUMBER, "hi"), id="sms"
        ),
    ],
)
async def test_writes_after_shutdown_are_refused_without_a_request(
    build: Builder, call: Call
) -> None:
    fake, panel = await build(debounce=0.05)
    await panel.async_shutdown()
    start = len(fake.request_log)
    with pytest.raises(LupusCommandError, match="The panel object was shut down"):
        await call(panel)
    assert len(fake.request_log) == start


async def test_a_late_failure_of_an_abandoned_flush_is_not_reported_to_the_loop(
    build: Builder,
    loop_errors: list[dict[str, Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake, panel = await build(debounce=0.05)
    fake.latency = 0.3
    fake.fail_next(500)
    caller = asyncio.create_task(panel.async_set_level("syn-08", 40))
    await asyncio.sleep(0.15)
    caller.cancel()
    await asyncio.gather(caller, return_exceptions=True)
    await asyncio.sleep(0.7)
    gc.collect()
    await asyncio.sleep(0)
    await panel.async_shutdown()
    gc.collect()
    assert loop_errors == []
    assert "never retrieved" not in caplog.text
