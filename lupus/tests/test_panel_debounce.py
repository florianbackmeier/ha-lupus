"""Write debounce for level, colour, colour temperature and setpoint (PLAN Phase 2 slice 4)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from write_helpers import FULL, Events, FakeSleep, sent, wire

from lupus import (
    LupusCommandError,
    LupusPanel,
    LupusResponseError,
    commands,
)
from lupus.models import ArmMode

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from conftest import ClientFactory, ManualClock, PanelStarter

    from lupus.testing import FakePanel

type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]

DEBOUNCE = 0.05
SETTLE = 0.4


@pytest.fixture
def build(
    start_panel: PanelStarter, make_client: ClientFactory, clock: ManualClock
) -> Builder:
    async def _build(
        fixture: str = FULL,
        *,
        fake_args: dict[str, Any] | None = None,
        **panel_kwargs: Any,
    ) -> Built:
        fake = await start_panel(fixture=fixture, **(fake_args or {}))
        options: dict[str, Any] = {
            "form_budget": 0,
            "debounce": DEBOUNCE,
            "clock": clock,
            "sleep": FakeSleep(),
        } | panel_kwargs
        panel = LupusPanel(make_client(fake.host), **options)
        await panel.async_update_fast()
        return fake, panel

    return _build


async def test_calls_in_one_burst_send_only_the_last_value_once(
    build: Builder,
) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_set_level("syn-08", 10),
        panel.async_set_level("syn-08", 20),
        panel.async_set_level("syn-08", 30),
    )
    assert sent(fake) == [wire(commands.set_level("syn-08", 30))]


async def test_every_caller_returns_only_after_the_send_completed(
    build: Builder,
) -> None:
    fake, panel = await build()
    seen: list[int] = []

    async def level(value: int) -> None:
        await panel.async_set_level("syn-08", value)
        seen.append(len(fake.writes))

    await asyncio.gather(level(10), level(20), level(30))
    assert seen == [1, 1, 1]


async def test_pending_is_set_at_call_time_with_the_latest_value(
    build: Builder,
) -> None:
    fake, panel = await build()
    first = asyncio.create_task(panel.async_set_level("syn-08", 10))
    await asyncio.sleep(0)
    early = (dict(panel.pending), fake.writes == [])
    second = asyncio.create_task(panel.async_set_level("syn-08", 55))
    await asyncio.sleep(0)
    latest = dict(panel.pending)
    await asyncio.gather(first, second)
    assert early == ({("syn-08", "level"): 10}, True)
    assert latest == {("syn-08", "level"): 55}
    assert dict(panel.pending) == {("syn-08", "level"): 55}


async def test_each_new_call_restarts_the_quiet_period(build: Builder) -> None:
    fake, panel = await build(debounce=0.3)
    tasks = [asyncio.create_task(panel.async_set_level("syn-08", 10))]
    await asyncio.sleep(0.2)
    tasks.append(asyncio.create_task(panel.async_set_level("syn-08", 20)))
    await asyncio.sleep(0.2)
    tasks.append(asyncio.create_task(panel.async_set_level("syn-08", 30)))
    await asyncio.gather(*tasks)
    assert sent(fake) == [wire(commands.set_level("syn-08", 30))]


async def test_calls_further_apart_than_the_debounce_are_both_sent(
    build: Builder,
) -> None:
    fake, panel = await build()
    await panel.async_set_level("syn-08", 10)
    await panel.async_set_level("syn-08", 20)
    assert sent(fake) == [
        wire(commands.set_level("syn-08", 10)),
        wire(commands.set_level("syn-08", 20)),
    ]


async def test_nothing_is_sent_before_the_debounce_has_passed(build: Builder) -> None:
    fake, panel = await build(debounce=0.3)
    task = asyncio.create_task(panel.async_set_level("syn-08", 10))
    await asyncio.sleep(0.1)
    early = list(fake.writes)
    await task
    assert (early, len(fake.writes)) == ([], 1)


async def test_the_default_debounce_is_half_a_second(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake = await start_panel(fixture=FULL)
    panel = LupusPanel(make_client(fake.host))
    await panel.async_update_fast()
    task = asyncio.create_task(panel.async_set_level("syn-08", 10))
    await asyncio.sleep(0.3)
    early = list(fake.writes)
    await task
    assert (early, len(fake.writes)) == ([], 1)


async def test_other_devices_and_attributes_do_not_collapse(build: Builder) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_set_level("syn-08", 10),
        panel.async_set_level("syn-10", 20),
        panel.async_set_level("syn-09", 30),
        panel.async_set_color_temp("syn-09", 3000),
        panel.async_set_hue_color("syn-09", 100, 50),
        panel.async_thermostat_setpoint("syn-12", 21),
    )
    assert sorted(sent(fake), key=repr) == sorted(
        [
            wire(commands.set_level("syn-08", 10)),
            wire(commands.set_level("syn-10", 20)),
            wire(commands.set_level("syn-09", 30)),
            wire(commands.color_temp(2, 3, 3000)),
            wire(commands.hue_color(2, 3, 100, 50)),
            wire(commands.thermostat_setpoint("syn-12", 21)),
        ],
        key=repr,
    )


async def test_hue_and_saturation_collapse_into_one_colour_command(
    build: Builder,
) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_set_hue_color("syn-09", 100, 10),
        panel.async_set_hue_color("syn-09", 200, 40),
    )
    assert sent(fake) == [wire(commands.hue_color(2, 3, 200, 40))]
    assert dict(panel.pending) == {("syn-09", "color"): (200, 40)}


async def test_colour_temperature_calls_collapse(build: Builder) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_set_color_temp("syn-09", 2500),
        panel.async_set_color_temp("syn-09", 5000),
    )
    assert sent(fake) == [wire(commands.color_temp(2, 3, 5000))]


async def test_setpoint_calls_collapse(build: Builder) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_thermostat_setpoint("syn-12", 20),
        panel.async_thermostat_setpoint("syn-12", 22.5),
    )
    assert sent(fake) == [wire(commands.thermostat_setpoint("syn-12", 22.5))]


async def test_other_commands_are_never_debounced(build: Builder) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_thermostat_mode("syn-12", True),
        panel.async_thermostat_mode("syn-12", False),
        panel.async_switch("syn-08", True),
        panel.async_switch("syn-08", False),
        panel.async_set_mode(1, ArmMode.ARMED),
        panel.async_set_mode(1, ArmMode.HOME1),
    )
    assert len(fake.writes) == 6


async def test_zero_debounce_sends_each_call_at_once_in_order(build: Builder) -> None:
    fake, panel = await build(debounce=0.0)
    await panel.async_set_level("syn-08", 10)
    first = list(fake.writes)
    await asyncio.gather(
        panel.async_set_level("syn-08", 20), panel.async_set_level("syn-08", 30)
    )
    assert len(first) == 1
    assert [w[2]["level"] for w in sent(fake)] == ["10", "20", "30"]


async def test_a_rejected_collapsed_write_fails_every_caller_and_reverts(
    build: Builder,
) -> None:
    fake, panel = await build()
    events = Events()
    panel.add_listener(events)
    fake.write_result(0)
    results = await asyncio.gather(
        panel.async_set_level("syn-08", 10),
        panel.async_set_level("syn-08", 20),
        panel.async_set_level("syn-08", 30),
        return_exceptions=True,
    )
    assert [type(r) for r in results] == [LupusCommandError] * 3
    assert len(fake.writes) == 1
    assert dict(panel.pending) == {}
    assert events.kinds == ["PENDING"] * 3 + ["REVERTED"]
    assert [e.requested for e in events.items] == [10, 20, 30, 30]


async def test_a_transport_error_fails_every_caller_and_reverts(
    build: Builder,
) -> None:
    fake, panel = await build()
    events = Events()
    panel.add_listener(events)
    fake.fail_next(500)
    results = await asyncio.gather(
        panel.async_thermostat_setpoint("syn-12", 20),
        panel.async_thermostat_setpoint("syn-12", 21),
        return_exceptions=True,
    )
    assert [type(r) for r in results] == [LupusResponseError] * 2
    assert (dict(panel.pending), events.kinds[-1]) == ({}, "REVERTED")


async def test_a_successful_debounced_write_stays_pending_until_expiry(
    build: Builder, clock: ManualClock
) -> None:
    _, panel = await build(fake_args={"apply_delay": 30.0})
    await panel.async_set_level("syn-08", 40)
    during = dict(panel.pending)
    clock.now += 10
    panel.expire_pending()
    assert (during, dict(panel.pending)) == ({("syn-08", "level"): 40}, {})


async def test_an_invalid_value_raises_at_call_time_and_does_not_spoil_the_burst(
    build: Builder,
) -> None:
    fake, panel = await build()
    good = asyncio.create_task(panel.async_set_level("syn-08", 10))
    await asyncio.sleep(0)
    with pytest.raises(ValueError, match=r"."):
        await panel.async_set_level("syn-08", 200)
    await good
    assert sent(fake) == [wire(commands.set_level("syn-08", 10))]
    assert dict(panel.pending) == {("syn-08", "level"): 10}


async def test_an_unknown_device_is_refused_at_call_time(build: Builder) -> None:
    fake, panel = await build()
    with pytest.raises(LupusCommandError):
        await panel.async_set_level("nope", 10)
    await asyncio.sleep(SETTLE)
    assert (fake.writes, dict(panel.pending)) == ([], {})


async def test_debounced_sends_keep_one_request_in_flight(build: Builder) -> None:
    fake, panel = await build(
        fake_args={"concurrent_request_error": True, "latency": 0.01}
    )
    await asyncio.gather(
        panel.async_set_level("syn-08", 10),
        panel.async_set_level("syn-10", 20),
        panel.async_thermostat_setpoint("syn-12", 21),
        panel.async_update_fast(),
    )
    assert (fake.max_concurrent, {r.status for r in fake.request_log}) == (1, {200})
