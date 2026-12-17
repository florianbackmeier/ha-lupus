"""Pending state and the hold window of LupusPanel (D-8, PLAN Phase 2 slice 3)."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import pytest
from write_helpers import FULL, REAL, Events, FakeSleep, load

import lupus
from lupus import LupusPanel
from lupus.commands import LockAction, ShutterAction
from lupus.models import ArmMode

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from conftest import ClientFactory, ManualClock, PanelStarter

    from lupus.testing import FakePanel

type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]
type Call = Callable[[Any], Awaitable[Any]]

STALE = {"apply_delay": 30.0}
NUMBER = "+10000000001"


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
            "debounce": 0.0,
            "clock": clock,
            "sleep": FakeSleep(),
        } | panel_kwargs
        panel = LupusPanel(make_client(fake.host), **options)
        await panel.async_update_fast()
        await panel.async_update_slow()
        return fake, panel

    return _build


PENDING_CASES: list[Any] = [
    pytest.param(
        lambda p: p.async_set_mode(2, ArmMode.HOME2),
        ("area:2", "mode"),
        ArmMode.HOME2,
        id="mode",
    ),
    pytest.param(
        lambda p: p.async_switch("syn-08", False),
        ("syn-08", "is_on"),
        False,
        id="switch",
    ),
    pytest.param(
        lambda p: p.async_set_level("syn-08", 40),
        ("syn-08", "level"),
        40,
        id="level",
    ),
    pytest.param(
        lambda p: p.async_set_hue_color("syn-09", 200, 30),
        ("syn-09", "color"),
        (200, 30),
        id="color",
    ),
    pytest.param(
        lambda p: p.async_set_color_temp("syn-09", 3500),
        ("syn-09", "color_temp"),
        3500,
        id="color-temp",
    ),
    pytest.param(
        lambda p: p.async_thermostat_setpoint("syn-12", 21.5),
        ("syn-12", "setpoint"),
        21.5,
        id="setpoint",
    ),
    pytest.param(
        lambda p: p.async_thermostat_mode("syn-12", True),
        ("syn-12", "thermostat_on"),
        True,
        id="thermostat-on",
    ),
    pytest.param(
        lambda p: p.async_thermostat_schedule("syn-12", False),
        ("syn-12", "thermostat_auto"),
        False,
        id="thermostat-auto",
    ),
    pytest.param(
        lambda p: p.async_lock("syn-07", LockAction.UNLOCK),
        ("syn-07", "lock"),
        LockAction.UNLOCK,
        id="lock",
    ),
]


@pytest.mark.parametrize(("call", "key", "requested"), PENDING_CASES)
async def test_a_successful_write_sets_pending_and_fires_one_event(
    build: Builder, call: Call, key: tuple[str, str], requested: Any
) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    await call(panel)
    assert dict(panel.pending) == {key: requested}
    assert events.kinds == ["PENDING"]
    assert (events.items[0].key, events.items[0].requested) == (key, requested)


NOT_PENDING: list[Any] = [
    pytest.param(lambda p: p.async_cover("syn-10", ShutterAction.UP), id="cover"),
    pytest.param(lambda p: p.async_thermostat_offset("syn-12", 1.0), id="offset"),
    pytest.param(lambda p: p.async_ir_command("syn-16", 2), id="ir"),
    pytest.param(lambda p: p.async_ir_led_query("syn-16"), id="ir-led"),
    pytest.param(lambda p: p.async_set_meter_factor("syn-14", 500), id="meter"),
    pytest.param(
        lambda p: p.async_set_shutter_times("syn-10", 5, 5, 100), id="shutter-times"
    ),
    pytest.param(
        lambda p: p.async_set_device_config("syn-01", {"bypass": True}), id="config"
    ),
    pytest.param(
        lambda p: p.async_send_sms(lupus.SmsProvider.SIM, NUMBER, "hi"), id="sms"
    ),
]


@pytest.mark.parametrize("call", NOT_PENDING)
async def test_commands_without_an_optimistic_state_set_no_pending(
    build: Builder, call: Call
) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    await call(panel)
    assert (dict(panel.pending), events.items) == ({}, [])


async def test_pending_is_a_read_only_snapshot(build: Builder) -> None:
    _, panel = await build()
    before = panel.pending
    await panel.async_set_mode(1, ArmMode.ARMED)
    with pytest.raises(TypeError):
        panel.pending[("x", "y")] = 1  # type: ignore[index]
    assert (dict(before), dict(panel.pending)) == (
        {},
        {("area:1", "mode"): ArmMode.ARMED},
    )


async def test_effective_returns_the_requested_value_only_while_pending(
    build: Builder,
) -> None:
    _, panel = await build()
    key = ("syn-08", "level")
    other = ("syn-08", "color")
    before = panel.effective(key, 10)
    await panel.async_set_level("syn-08", 70)
    assert (before, panel.effective(key, 10), panel.effective(other, 5)) == (
        10,
        70,
        5,
    )


@pytest.mark.parametrize(
    ("fixture", "device", "on"),
    [
        pytest.param(FULL, "syn-15", True, id="53-on"),
        pytest.param(FULL, "syn-08", False, id="66-off"),
        pytest.param(REAL, "dev-19", True, id="24-on"),
        pytest.param(REAL, "dev-17", False, id="48-off"),
    ],
)
async def test_switch_is_confirmed_when_the_panel_reports_it(
    build: Builder, fixture: str, device: str, on: bool
) -> None:
    _, panel = await build(fixture)
    events = Events()
    panel.add_listener(events)
    await panel.async_switch(device, on)
    await panel.async_update_fast()
    confirmed = events.items[-1]
    assert (dict(panel.pending), events.kinds) == ({}, ["PENDING", "CONFIRMED"])
    assert (confirmed.key, confirmed.requested, confirmed.actual) == (
        (device, "is_on"),
        on,
        on,
    )
    assert (panel.devices[device].is_on, panel.effective_is_on(device)) == (on, on)


@pytest.mark.parametrize("area", [1, 2])
@pytest.mark.parametrize("mode", [ArmMode.DISARMED, ArmMode.HOME1, ArmMode.HOME3])
async def test_mode_is_confirmed_when_the_panel_reports_it(
    build: Builder, area: int, mode: ArmMode
) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(area, mode)
    await panel.async_update_fast()
    confirmed = events.items[-1]
    assert (dict(panel.pending), events.kinds) == ({}, ["PENDING", "CONFIRMED"])
    assert (confirmed.key, confirmed.requested, confirmed.actual) == (
        (f"area:{area}", "mode"),
        mode,
        mode,
    )
    assert panel.effective_mode(area) == mode


async def test_stale_polls_keep_the_requested_state_visible(build: Builder) -> None:
    _, panel = await build(fake_args=STALE)
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    await panel.async_switch("syn-15", True)
    await panel.async_update_fast()
    await panel.async_update_fast()
    assert panel.status is not None
    assert panel.status.mode_a1 == ArmMode.DISARMED
    assert panel.devices["syn-15"].is_on is False
    assert (
        panel.effective_mode(1),
        panel.effective_is_on("syn-15"),
        panel.effective_mode(2),
        panel.effective_is_on("syn-08"),
        events.kinds,
    ) == (ArmMode.ARMED, True, ArmMode.ARMED, True, ["PENDING", "PENDING"])


async def test_effective_without_pending_is_the_panel_value(build: Builder) -> None:
    _, panel = await build()
    assert (
        panel.effective_mode(1),
        panel.effective_mode(2),
        panel.effective_is_on("syn-08"),
        panel.effective_is_on("syn-15"),
        panel.effective_is_on("no-such-device"),
    ) == (ArmMode.DISARMED, ArmMode.ARMED, True, False, None)


async def test_keys_that_cannot_be_observed_stay_pending_after_a_poll(
    build: Builder,
) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    await panel.async_set_level("syn-08", 40)
    await panel.async_update_fast()
    assert (dict(panel.pending), events.kinds) == (
        {("syn-08", "level"): 40},
        ["PENDING"],
    )


async def test_a_failed_poll_confirms_nothing(build: Builder) -> None:
    fake, panel = await build()
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.HOME1)
    fake.fail_endpoint("panelCondGet", 500)
    with pytest.raises(lupus.LupusError):
        await panel.async_update_fast()
    assert (dict(panel.pending), events.kinds) == (
        {("area:1", "mode"): ArmMode.HOME1},
        ["PENDING"],
    )


@pytest.mark.parametrize(
    ("elapsed", "expired"),
    [
        pytest.param(0.0, False, id="at-once"),
        pytest.param(9.99, False, id="just-before"),
        pytest.param(10.0, True, id="exactly"),
        pytest.param(60.0, True, id="long-after"),
    ],
)
async def test_default_hold_window_is_ten_seconds(
    start_panel: PanelStarter,
    make_client: ClientFactory,
    clock: ManualClock,
    elapsed: float,
    expired: bool,
) -> None:
    fake = await start_panel(fixture=FULL, **STALE)
    panel = LupusPanel(make_client(fake.host), clock=clock, debounce=0.0)
    await panel.async_update_fast()
    await panel.async_set_mode(1, ArmMode.ARMED)
    clock.now += elapsed
    panel.expire_pending()
    assert (dict(panel.pending) == {}) is expired


@pytest.mark.parametrize(
    ("elapsed", "expired"),
    [
        pytest.param(2.49, False, id="before"),
        pytest.param(2.5, True, id="at"),
    ],
)
async def test_hold_window_is_configurable(
    build: Builder, clock: ManualClock, elapsed: float, expired: bool
) -> None:
    _, panel = await build(fake_args=STALE, hold_window=2.5)
    await panel.async_set_mode(1, ArmMode.ARMED)
    clock.now += elapsed
    panel.expire_pending()
    assert (dict(panel.pending) == {}) is expired


async def test_expiry_reverts_to_the_panel_value_and_fires_reverted(
    build: Builder, clock: ManualClock
) -> None:
    _, panel = await build(fake_args=STALE)
    events = Events()
    await panel.async_set_mode(1, ArmMode.ARMED)
    await panel.async_switch("syn-15", True)
    panel.add_listener(events)
    clock.now += 10
    panel.expire_pending()
    by_key = {e.key: e for e in events.items}
    assert (
        dict(panel.pending),
        events.kinds,
        panel.effective_mode(1),
        panel.effective_is_on("syn-15"),
    ) == ({}, ["REVERTED", "REVERTED"], ArmMode.DISARMED, False)
    assert (
        by_key[("area:1", "mode")].requested,
        by_key[("area:1", "mode")].actual,
        by_key[("syn-15", "is_on")].requested,
        by_key[("syn-15", "is_on")].actual,
    ) == (ArmMode.ARMED, ArmMode.DISARMED, True, False)


async def test_expiry_of_an_unobservable_key_reports_no_actual_value(
    build: Builder, clock: ManualClock
) -> None:
    """``async_thermostat_mode`` is sent without an observer, so nothing can be read back.

    Level, colour, colour-temperature and setpoint requests have observers (API
    reference 7), so they no longer serve as the example of an unobservable key.
    """
    _, panel = await build(fake_args=STALE)
    events = Events()
    await panel.async_thermostat_mode("syn-12", True)
    panel.add_listener(events)
    clock.now += 10
    panel.expire_pending()
    event = events.items[0]
    assert (events.kinds, event.key, event.requested, event.actual) == (
        ["REVERTED"],
        ("syn-12", "thermostat_on"),
        True,
        None,
    )


OBSERVED_CASES: list[Any] = [
    pytest.param(
        lambda p: p.async_set_level("syn-08", 40),
        ("syn-08", "level"),
        40,
        id="level",
    ),
    pytest.param(
        lambda p: p.async_set_hue_color("syn-09", 200, 30),
        ("syn-09", "color"),
        (200, 30),
        id="color",
    ),
    pytest.param(
        lambda p: p.async_set_color_temp("syn-09", 3500),
        ("syn-09", "color_temp"),
        3500,
        id="color-temp",
    ),
    pytest.param(
        lambda p: p.async_thermostat_setpoint("syn-12", 21.5),
        ("syn-12", "setpoint"),
        21.5,
        id="setpoint",
    ),
]


# (request, key, sid, row fields the panel reports afterwards); the values round-trip
# through the parsers exactly (0 degrees / 100 % = raw 0 / 254, 2200 K = raw 500).
CONFIRMING_CASES: list[Any] = [
    pytest.param(
        lambda p: p.async_set_level("syn-08", 40),
        ("syn-08", "level"),
        "syn-08",
        {"level": 40},
        id="level",
    ),
    pytest.param(
        lambda p: p.async_set_hue_color("syn-09", 0, 100),
        ("syn-09", "color"),
        "syn-09",
        {"hue": "0", "sat": "254"},
        id="color",
    ),
    pytest.param(
        lambda p: p.async_set_color_temp("syn-09", 2200),
        ("syn-09", "color_temp"),
        "syn-09",
        {"ctemp": "500"},
        id="color-temp",
    ),
    pytest.param(
        lambda p: p.async_thermostat_setpoint("syn-12", 21.5),
        ("syn-12", "setpoint"),
        "syn-12",
        {
            "status": "{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35 {WEB_MSG_TRV_SETPOINT} 21.5 {WEB_MSG_TS_DEGREE} 20.5"
        },
        id="setpoint",
    ),
]


@pytest.mark.parametrize(("call", "key", "sid", "reported"), CONFIRMING_CASES)
async def test_observed_request_is_confirmed_when_the_panel_reports_it(
    build: Builder, call: Call, key: tuple[str, str], sid: str, reported: dict[str, Any]
) -> None:
    fake, panel = await build()
    events = Events()
    panel.add_listener(events)
    await call(panel)
    document = load(FULL, "deviceListGet")
    for row in document["senrows"]:
        if row["sid"] == sid:
            row.update(reported)
    fake.set_response("deviceListGet", document)
    await panel.async_update_fast()
    assert (dict(panel.pending), events.kinds) == ({}, ["PENDING", "CONFIRMED"])
    assert events.items[-1].key == key


@pytest.mark.parametrize(("call", "key", "requested"), OBSERVED_CASES)
async def test_observed_request_stays_pending_while_the_panel_reports_another_value(
    build: Builder, call: Call, key: tuple[str, str], requested: Any
) -> None:
    """STALE: the panel accepts the write but keeps reporting the old value."""
    _, panel = await build(fake_args=STALE)
    events = Events()
    panel.add_listener(events)
    await call(panel)
    await panel.async_update_fast()
    assert (set(panel.pending), events.kinds) == ({key}, ["PENDING"])
    assert panel.pending[key] == requested


async def test_expiry_only_removes_entries_that_are_old_enough(
    build: Builder, clock: ManualClock
) -> None:
    _, panel = await build(fake_args=STALE)
    await panel.async_set_mode(1, ArmMode.ARMED)
    clock.now += 6
    await panel.async_switch("syn-15", True)
    clock.now += 4
    panel.expire_pending()
    assert set(panel.pending) == {("syn-15", "is_on")}


async def test_a_poll_after_the_hold_window_expires_entries(
    build: Builder, clock: ManualClock
) -> None:
    _, panel = await build(fake_args=STALE)
    events = Events()
    await panel.async_set_mode(1, ArmMode.ARMED)
    panel.add_listener(events)
    clock.now += 10
    await panel.async_update_fast()
    assert (dict(panel.pending), events.kinds, panel.effective_mode(1)) == (
        {},
        ["REVERTED"],
        ArmMode.DISARMED,
    )


async def test_writing_the_same_key_again_replaces_the_entry_and_its_expiry(
    build: Builder, clock: ManualClock
) -> None:
    _, panel = await build(fake_args=STALE)
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    clock.now += 6
    await panel.async_set_mode(1, ArmMode.HOME1)
    clock.now += 6
    panel.expire_pending()
    still = dict(panel.pending)
    clock.now += 4
    panel.expire_pending()
    assert still == {("area:1", "mode"): ArmMode.HOME1}
    assert (dict(panel.pending), events.kinds) == (
        {},
        ["PENDING", "PENDING", "REVERTED"],
    )
    assert events.items[-1].requested == ArmMode.HOME1


async def test_a_confirmed_entry_does_not_expire_later(
    build: Builder, clock: ManualClock
) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    await panel.async_update_fast()
    clock.now += 100
    panel.expire_pending()
    assert events.kinds == ["PENDING", "CONFIRMED"]


async def test_expire_pending_without_entries_is_harmless(build: Builder) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    panel.expire_pending()
    assert (dict(panel.pending), events.items) == ({}, [])


async def test_listeners_can_unsubscribe_twice(build: Builder) -> None:
    _, panel = await build()
    kept, dropped = Events(), Events()
    panel.add_listener(kept)
    unsubscribe = panel.add_listener(dropped)
    unsubscribe()
    unsubscribe()
    await panel.async_set_mode(1, ArmMode.ARMED)
    assert (kept.kinds, dropped.items) == (["PENDING"], [])


async def test_a_raising_listener_neither_stops_others_nor_leaks_its_message(
    build: Builder, caplog: pytest.LogCaptureFixture
) -> None:
    _, panel = await build()
    after = Events()

    def boom(_: Any) -> None:
        raise RuntimeError("boom-secret-text")

    panel.add_listener(boom)
    panel.add_listener(after)
    with caplog.at_level(logging.DEBUG):
        await panel.async_set_mode(1, ArmMode.ARMED)
    assert after.kinds == ["PENDING"]
    assert "boom-secret-text" not in caplog.text
    assert any(
        r.levelno == logging.DEBUG and r.name.startswith("lupus")
        for r in caplog.records
    )
    assert not any(r.levelno >= logging.WARNING for r in caplog.records)


async def test_events_are_frozen_with_the_documented_fields(build: Builder) -> None:
    _, panel = await build()
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    event = events.items[0]
    assert isinstance(event, lupus.PendingEvent)
    assert event.kind is lupus.PendingKind.PENDING
    assert [k.value for k in lupus.PendingKind] == ["pending", "confirmed", "reverted"]
    with pytest.raises(AttributeError):
        event.requested = 1  # type: ignore[misc]


async def test_a_failed_write_after_a_pending_one_leaves_the_event_stream_alone(
    build: Builder,
) -> None:
    fake, panel = await build()
    events = Events()
    panel.add_listener(events)
    fake.write_result(0)
    with pytest.raises(lupus.LupusCommandError):
        await panel.async_set_mode(1, ArmMode.ARMED)
    assert (dict(panel.pending), events.items) == ({}, [])


async def test_the_hold_window_timer_reverts_without_any_poll(
    build: Builder,
) -> None:
    _, panel = await build(fake_args=STALE, clock=time.monotonic, hold_window=0.2)
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    await asyncio.sleep(0.6)
    assert (dict(panel.pending), events.kinds) == ({}, ["PENDING", "REVERTED"])


async def test_the_timer_of_a_confirmed_entry_stays_quiet(build: Builder) -> None:
    _, panel = await build(clock=time.monotonic, hold_window=0.2)
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    await panel.async_update_fast()
    await asyncio.sleep(0.6)
    assert events.kinds == ["PENDING", "CONFIRMED"]


async def test_the_timer_of_a_replaced_entry_does_not_fire_early(
    build: Builder,
) -> None:
    _, panel = await build(fake_args=STALE, clock=time.monotonic, hold_window=0.6)
    events = Events()
    panel.add_listener(events)
    await panel.async_set_mode(1, ArmMode.ARMED)
    await asyncio.sleep(0.4)
    await panel.async_set_mode(1, ArmMode.HOME1)
    await asyncio.sleep(0.4)
    midway = (dict(panel.pending), events.kinds)
    await asyncio.sleep(0.8)
    assert midway == ({("area:1", "mode"): ArmMode.HOME1}, ["PENDING", "PENDING"])
    assert (dict(panel.pending), events.kinds) == (
        {},
        ["PENDING", "PENDING", "REVERTED"],
    )
