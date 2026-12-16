"""LupusPanel write methods: exact requests, answers and refusals (API reference §6, §10)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from aiohttp import web
from write_helpers import FULL, REAL, FakeSleep, load, non_token, sent, wire

import lupus
from lupus import (
    LupusAuthenticationError,
    LupusCommandError,
    LupusConnectionError,
    LupusOverloadError,
    LupusPanel,
    LupusResponseError,
    LupusTimeoutError,
    commands,
)
from lupus.commands import LockAction, ShutterAction
from lupus.models import ArmMode
from lupus.parsers import parse_edit_form

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from conftest import ClientFactory, PanelStarter, ServerStarter

    from lupus.testing import FakePanel

type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]
type Call = Callable[[Any], Awaitable[Any]]

NUMBER = "+10000000001"
TEXT = "secret-text-xyz"


@pytest.fixture
def sleep() -> FakeSleep:
    return FakeSleep()


@pytest.fixture
def build(
    start_panel: PanelStarter, make_client: ClientFactory, sleep: FakeSleep
) -> Builder:
    async def _build(
        fixture: str = FULL,
        *,
        stages: tuple[str, ...] = ("fast", "slow"),
        fake_args: dict[str, Any] | None = None,
        client_timeout: float = 5.0,
        **panel_kwargs: Any,
    ) -> Built:
        fake = await start_panel(fixture=fixture, **(fake_args or {}))
        client = make_client(fake.host, timeout=client_timeout)
        options: dict[str, Any] = {
            "form_budget": 0,
            "debounce": 0.0,
            "sleep": sleep,
        } | panel_kwargs
        panel = LupusPanel(client, **options)
        for stage in stages:
            await getattr(panel, f"async_update_{stage}")()
        return fake, panel

    return _build


def case(id_: str, fixture: str, call: Call, expected: commands.Command) -> Any:
    return pytest.param(fixture, call, expected, id=id_)


CASES = [
    case(
        "mode-arm-a1",
        FULL,
        lambda p: p.async_set_mode(1, ArmMode.ARMED),
        commands.set_mode(1, ArmMode.ARMED),
    ),
    case(
        "mode-disarm-a2",
        FULL,
        lambda p: p.async_set_mode(2, ArmMode.DISARMED),
        commands.set_mode(2, ArmMode.DISARMED),
    ),
    case(
        "mode-home3-a1",
        FULL,
        lambda p: p.async_set_mode(1, ArmMode.HOME3),
        commands.set_mode(1, ArmMode.HOME3),
    ),
    case(
        "switch-53-on",
        FULL,
        lambda p: p.async_switch("syn-15", True),
        commands.switch(2, 4, True),
    ),
    case(
        "switch-53-on-auto-off",
        FULL,
        lambda p: p.async_switch("syn-15", True, 90),
        commands.switch(2, 4, True, 90),
    ),
    case(
        "switch-66-on",
        FULL,
        lambda p: p.async_switch("syn-08", True),
        commands.switch(1, 6, True),
    ),
    case(
        "switch-74-off",
        FULL,
        lambda p: p.async_switch("syn-09", False),
        commands.switch(2, 3, False),
    ),
    case(
        "switch-24-on",
        REAL,
        lambda p: p.async_switch("dev-19", True),
        commands.switch(1, 2, True),
    ),
    case(
        "switch-48-off",
        REAL,
        lambda p: p.async_switch("dev-17", False),
        commands.switch(1, 7, False),
    ),
    case(
        "cover-up",
        FULL,
        lambda p: p.async_cover("syn-10", ShutterAction.UP),
        commands.shutter(1, 7, ShutterAction.UP),
    ),
    case(
        "cover-down",
        FULL,
        lambda p: p.async_cover("syn-10", ShutterAction.DOWN),
        commands.shutter(1, 7, ShutterAction.DOWN),
    ),
    case(
        "cover-stop",
        FULL,
        lambda p: p.async_cover("syn-10", ShutterAction.STOP),
        commands.shutter(1, 7, ShutterAction.STOP),
    ),
    case(
        "level-66",
        FULL,
        lambda p: p.async_set_level("syn-08", 40),
        commands.set_level("syn-08", 40),
    ),
    case(
        "level-74",
        FULL,
        lambda p: p.async_set_level("syn-09", 100),
        commands.set_level("syn-09", 100),
    ),
    case(
        "level-76",
        FULL,
        lambda p: p.async_set_level("syn-10", 0),
        commands.set_level("syn-10", 0),
    ),
    case(
        "hue-color",
        FULL,
        lambda p: p.async_set_hue_color("syn-09", 120, 50),
        commands.hue_color(2, 3, 120, 50),
    ),
    case(
        "hue-color-auto-off",
        FULL,
        lambda p: p.async_set_hue_color("syn-09", 300, 100, 30),
        commands.hue_color(2, 3, 300, 100, 30),
    ),
    case(
        "color-temp",
        FULL,
        lambda p: p.async_set_color_temp("syn-09", 3000),
        commands.color_temp(2, 3, 3000),
    ),
    case(
        "color-temp-auto-off",
        FULL,
        lambda p: p.async_set_color_temp("syn-09", 6500, 60),
        commands.color_temp(2, 3, 6500, 60),
    ),
    case(
        "shutter-times",
        FULL,
        lambda p: p.async_set_shutter_times("syn-10", 12.5, 13, 500),
        commands.set_shutter_times("syn-10", 12.5, 13, 500),
    ),
    case(
        "thermostat-setpoint",
        FULL,
        lambda p: p.async_thermostat_setpoint("syn-12", 21.3),
        commands.thermostat_setpoint("syn-12", 21.3),
    ),
    case(
        "thermostat-on",
        FULL,
        lambda p: p.async_thermostat_mode("syn-12", True),
        commands.thermostat_mode("syn-12", True),
    ),
    case(
        "thermostat-off",
        FULL,
        lambda p: p.async_thermostat_mode("syn-12", False),
        commands.thermostat_mode("syn-12", False),
    ),
    case(
        "thermostat-auto",
        FULL,
        lambda p: p.async_thermostat_schedule("syn-12", True),
        commands.thermostat_schedule("syn-12", True),
    ),
    case(
        "thermostat-manual",
        FULL,
        lambda p: p.async_thermostat_schedule("syn-12", False),
        commands.thermostat_schedule("syn-12", False),
    ),
    case(
        "thermostat-offset",
        FULL,
        lambda p: p.async_thermostat_offset("syn-12", -1.5),
        commands.thermostat_offset("syn-12", -1.5),
    ),
    case(
        "meter-factor",
        FULL,
        lambda p: p.async_set_meter_factor("syn-14", 1000),
        commands.set_meter_factor("syn-14", 1000),
    ),
    case(
        "lock-unlock",
        FULL,
        lambda p: p.async_lock("syn-07", LockAction.UNLOCK),
        commands.lock("syn-07", LockAction.UNLOCK),
    ),
    case(
        "lock-lock",
        FULL,
        lambda p: p.async_lock("syn-07", LockAction.LOCK),
        commands.lock("syn-07", LockAction.LOCK),
    ),
    case(
        "lock-open",
        FULL,
        lambda p: p.async_lock("syn-07", LockAction.OPEN),
        commands.lock("syn-07", LockAction.OPEN),
    ),
    case(
        "ir-command",
        FULL,
        lambda p: p.async_ir_command("syn-16", 3),
        commands.ir_command("syn-16", 3),
    ),
    case(
        "ir-led-query",
        FULL,
        lambda p: p.async_ir_led_query("syn-16"),
        commands.ir_led_query("syn-16"),
    ),
    case(
        "sms-sim",
        FULL,
        lambda p: p.async_send_sms(lupus.SmsProvider.SIM, NUMBER, TEXT),
        commands.send_sms(NUMBER, TEXT),
    ),
    case(
        "sms-gateway",
        FULL,
        lambda p: p.async_send_sms(lupus.SmsProvider.GATEWAY, NUMBER, TEXT),
        commands.send_sms_gateway(NUMBER, TEXT),
    ),
]
CASE_IDS = {c.id: c for c in CASES}
ERROR_CALLS = [
    CASE_IDS[i] for i in ("mode-arm-a1", "switch-53-on", "cover-up", "sms-sim")
]


@pytest.mark.parametrize(("fixture", "call", "expected"), CASES)
async def test_command_sends_exactly_the_documented_request(
    build: Builder, fixture: str, call: Call, expected: commands.Command
) -> None:
    fake, panel = await build(fixture)
    start = len(fake.request_log)
    await call(panel)
    assert sent(fake) == [wire(expected)]
    assert non_token(fake, start) == [expected.endpoint.rsplit("/", 1)[-1]]


@pytest.mark.parametrize(("fixture", "call", "expected"), CASES)
async def test_a_result_of_zero_raises_and_sets_no_pending_state(
    build: Builder, fixture: str, call: Call, expected: commands.Command
) -> None:
    fake, panel = await build(fixture, lock_retries=1)
    fake.write_result(0)
    with pytest.raises(LupusCommandError):
        await call(panel)
    assert dict(panel.pending) == {}


async def serve(
    start_server: ServerStarter, make_client: ClientFactory, body: str
) -> LupusPanel:
    async def handler(_: web.Request) -> web.StreamResponse:
        return web.Response(text=body, content_type="application/json")

    host = await start_server({"panelCondPost": handler})
    return LupusPanel(make_client(host))


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('{"result":0,"message":"x"}', id="int-zero"),
        pytest.param('{"result":"0"}', id="string-zero"),
        pytest.param('{"result":false}', id="false"),
    ],
)
async def test_failure_shapes_of_the_answer_raise_command_error(
    start_server: ServerStarter, make_client: ClientFactory, body: str
) -> None:
    panel = await serve(start_server, make_client, body)
    with pytest.raises(LupusCommandError):
        await panel.async_set_mode(1, ArmMode.ARMED)
    assert dict(panel.pending) == {}


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('{"result":1,"message":""}', id="int-one"),
        pytest.param('{"result":"1"}', id="string-one"),
        pytest.param('{"message":"no result"}', id="no-result"),
        pytest.param("[]", id="list"),
        pytest.param('"ok"', id="string"),
        pytest.param("null", id="null"),
    ],
)
async def test_other_json_answers_count_as_success_verify(
    start_server: ServerStarter, make_client: ClientFactory, body: str
) -> None:
    panel = await serve(start_server, make_client, body)
    await panel.async_set_mode(1, ArmMode.ARMED)
    assert dict(panel.pending) == {("area:1", "mode"): ArmMode.ARMED}


@pytest.mark.parametrize("body", ["{not json", "<html>"])
async def test_malformed_json_answer_is_a_response_error(
    start_server: ServerStarter, make_client: ClientFactory, body: str
) -> None:
    panel = await serve(start_server, make_client, body)
    with pytest.raises(LupusResponseError):
        await panel.async_set_mode(1, ArmMode.ARMED)
    assert dict(panel.pending) == {}


async def _http_500(fake: FakePanel) -> None:
    fake.fail_next(500)


async def _http_429(fake: FakePanel) -> None:
    fake.fail_next(429)


async def _http_401(fake: FakePanel) -> None:
    fake.fail_next(401)
    fake.fail_next(401)


async def _slow(fake: FakePanel) -> None:
    fake.latency = 1.0


async def _down(fake: FakePanel) -> None:
    await fake.stop()


@pytest.mark.parametrize(("fixture", "call", "expected"), ERROR_CALLS)
@pytest.mark.parametrize(
    ("inject", "error"),
    [
        pytest.param(_http_500, LupusResponseError, id="500"),
        pytest.param(_http_429, LupusOverloadError, id="429"),
        pytest.param(_http_401, LupusAuthenticationError, id="401"),
        pytest.param(_slow, LupusTimeoutError, id="timeout"),
        pytest.param(_down, LupusConnectionError, id="connection"),
    ],
)
async def test_transport_errors_propagate_and_set_no_pending_state(
    build: Builder,
    fixture: str,
    call: Call,
    expected: commands.Command,
    inject: Callable[[FakePanel], Awaitable[None]],
    error: type[Exception],
) -> None:
    fake, panel = await build(fixture, client_timeout=0.2)
    await inject(fake)
    with pytest.raises(error):
        await call(panel)
    assert dict(panel.pending) == {}


@pytest.mark.parametrize("provider", ["SIM", "GATEWAY"])
async def test_command_error_does_not_leak_secrets(
    build: Builder, provider: str
) -> None:
    fake, panel = await build()
    fake.write_result(0)
    with pytest.raises(LupusCommandError) as error:
        await panel.async_send_sms(getattr(lupus.SmsProvider, provider), NUMBER, TEXT)
    shown = str(error.value) + repr(error.value)
    assert [s in shown for s in (NUMBER, TEXT, fake.host, "pass")] == [False] * 4


async def test_mode_command_error_does_not_leak_host_or_password(
    build: Builder,
) -> None:
    fake, panel = await build()
    fake.write_result(0)
    with pytest.raises(LupusCommandError) as error:
        await panel.async_set_mode(1, ArmMode.ARMED)
    shown = str(error.value) + repr(error.value)
    assert [s in shown for s in (fake.host, "pass")] == [False, False]


async def test_lock_retries_until_result_is_one_with_the_given_delay(
    build: Builder, sleep: FakeSleep
) -> None:
    fake, panel = await build(lock_retry_delay=2.5)
    fake.write_result(0, times=2, endpoint="nukiCmd")
    fake.write_result(2, times=1, endpoint="nukiCmd")
    await panel.async_lock("syn-07", LockAction.UNLOCK)
    expected = wire(commands.lock("syn-07", LockAction.UNLOCK))
    assert (sent(fake), sleep.calls) == ([expected] * 4, [2.5] * 3)
    assert dict(panel.pending) == {("syn-07", "lock"): LockAction.UNLOCK}


async def test_lock_default_delay_is_one_second_and_first_success_does_not_sleep(
    build: Builder, sleep: FakeSleep
) -> None:
    fake, panel = await build()
    await panel.async_lock("syn-07", LockAction.LOCK)
    fake.write_result(0, times=1, endpoint="nukiCmd")
    await panel.async_lock("syn-07", LockAction.UNLOCK)
    assert (len(fake.writes), sleep.calls) == (3, [1.0])


@pytest.mark.parametrize(
    ("retries", "attempts"),
    [
        pytest.param(None, 10, id="default-ten"),
        pytest.param(3, 3, id="three"),
        pytest.param(1, 1, id="one"),
    ],
)
async def test_lock_gives_up_after_the_configured_attempts(
    build: Builder, sleep: FakeSleep, retries: int | None, attempts: int
) -> None:
    fake, panel = await build(**({} if retries is None else {"lock_retries": retries}))
    fake.write_result(0, times=50, endpoint="nukiCmd")
    with pytest.raises(LupusCommandError):
        await panel.async_lock("syn-07", LockAction.LOCK)
    assert (len(fake.writes), len(sleep.calls)) == (attempts, attempts - 1)
    assert dict(panel.pending) == {}


async def test_commands_keep_one_request_in_flight(build: Builder) -> None:
    fake, panel = await build(
        fake_args={"concurrent_request_error": True, "latency": 0.01}
    )
    fake.write_result(0, times=2, endpoint="nukiCmd")
    await asyncio.gather(
        panel.async_set_mode(1, ArmMode.ARMED),
        panel.async_switch("syn-15", True),
        panel.async_lock("syn-07", LockAction.LOCK),
        panel.async_update_fast(),
        panel.async_send_sms(lupus.SmsProvider.SIM, NUMBER, TEXT),
    )
    assert (fake.max_concurrent, {r.status for r in fake.request_log}) == (1, {200})


async def test_device_config_reads_the_form_then_posts_the_merged_one(
    build: Builder,
) -> None:
    fake, panel = await build(form_budget=50)
    changes = {"bypass": True, "name": "Front door"}
    start = len(fake.request_log)
    await panel.async_set_device_config("syn-01", changes)
    form = parse_edit_form(load(FULL, "deviceEditGet__syn-01"))
    expected = commands.build_device_edit_form(form, changes)
    seen = [
        (r.method, r.endpoint, r.form)
        for r in fake.request_log[start:]
        if not r.endpoint.endswith("tokenGet")
    ]
    assert seen == [
        ("POST", "/action/deviceEditGet", {"id": "syn-01"}),
        wire(expected),
    ]
    assert dict(panel.pending) == {}


async def test_device_config_replaces_the_cached_form(build: Builder) -> None:
    _, panel = await build(form_budget=50)
    before = panel.devices["syn-01"].raw["scond_bypass"]
    await panel.async_set_device_config("syn-01", {"bypass": True})
    raw = panel.devices["syn-01"].raw
    assert (str(before), str(raw["scond_bypass"])) == ("0", "1")


async def test_device_config_is_visible_in_the_next_edit_read(build: Builder) -> None:
    fake, panel = await build()
    await panel.async_set_device_config("syn-01", {"always_off": 1})
    await panel.async_set_device_config("syn-01", {"bypass": True})
    second_post = sent(fake)[-1][2]
    assert (second_post["always_off"], second_post["scond_bypass"]) == ("1", "1")


async def test_device_config_without_ssform_sends_no_post(build: Builder) -> None:
    fake, panel = await build()
    fake.set_response("deviceEditGet", {"forms": {}}, device_id="syn-01")
    with pytest.raises(LupusCommandError):
        await panel.async_set_device_config("syn-01", {"bypass": True})
    assert sent(fake) == []


async def test_device_config_rejected_by_panel_keeps_the_cached_form(
    build: Builder,
) -> None:
    fake, panel = await build(form_budget=50)
    fake.write_result(0, endpoint="deviceEditPost")
    with pytest.raises(LupusCommandError):
        await panel.async_set_device_config("syn-01", {"bypass": True})
    assert str(panel.devices["syn-01"].raw["scond_bypass"]) == "0"


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"nonsense": 1}, id="unknown-key"),
        pytest.param({"bypass": "maybe"}, id="wrong-type"),
    ],
)
async def test_device_config_invalid_changes_send_no_post(
    build: Builder, changes: dict[str, Any]
) -> None:
    fake, panel = await build()
    with pytest.raises(ValueError, match=r"."):
        await panel.async_set_device_config("syn-01", changes)
    assert sent(fake) == []


UNKNOWN_DEVICE_CALLS: list[Any] = [
    pytest.param(lambda p: p.async_switch("nope", True), id="switch"),
    pytest.param(lambda p: p.async_cover("nope", ShutterAction.UP), id="cover"),
    pytest.param(lambda p: p.async_set_level("nope", 10), id="level"),
    pytest.param(lambda p: p.async_set_hue_color("nope", 10, 10), id="hue"),
    pytest.param(lambda p: p.async_set_color_temp("nope", 3000), id="ctemp"),
    pytest.param(
        lambda p: p.async_set_shutter_times("nope", 1, 1, 1), id="shutter-times"
    ),
    pytest.param(lambda p: p.async_thermostat_setpoint("nope", 20), id="setpoint"),
    pytest.param(lambda p: p.async_thermostat_mode("nope", True), id="thermo-mode"),
    pytest.param(
        lambda p: p.async_thermostat_schedule("nope", True), id="thermo-schedule"
    ),
    pytest.param(lambda p: p.async_thermostat_offset("nope", 1), id="thermo-offset"),
    pytest.param(lambda p: p.async_set_meter_factor("nope", 10), id="meter"),
    pytest.param(lambda p: p.async_lock("nope", LockAction.LOCK), id="lock"),
    pytest.param(lambda p: p.async_ir_command("nope", 1), id="ir"),
    pytest.param(lambda p: p.async_ir_led_query("nope"), id="ir-led"),
    pytest.param(lambda p: p.async_set_device_config("nope", {}), id="config"),
]


@pytest.mark.parametrize("call", UNKNOWN_DEVICE_CALLS)
async def test_unknown_device_is_refused_before_any_request(
    build: Builder, call: Call
) -> None:
    fake, panel = await build(debounce=0.05)
    start = len(fake.request_log)
    with pytest.raises(LupusCommandError):
        await call(panel)
    assert (len(fake.request_log), dict(panel.pending)) == (start, {})


@pytest.mark.parametrize("call", UNKNOWN_DEVICE_CALLS)
async def test_device_commands_need_a_first_read(build: Builder, call: Call) -> None:
    fake, panel = await build(stages=())
    with pytest.raises(LupusCommandError):
        await call(panel)
    assert fake.request_log == []


UNSUPPORTED: list[Any] = [
    pytest.param(lambda p: p.async_switch("syn-02", True), id="switch-on-water"),
    pytest.param(lambda p: p.async_switch("syn-10", True), id="switch-on-shutter"),
    pytest.param(lambda p: p.async_switch("syn-12", True), id="switch-on-thermostat"),
    pytest.param(lambda p: p.async_cover("syn-08", ShutterAction.UP), id="cover-on-66"),
    pytest.param(lambda p: p.async_set_level("syn-12", 10), id="level-on-thermostat"),
    pytest.param(lambda p: p.async_set_level("syn-15", 10), id="level-on-53"),
    pytest.param(lambda p: p.async_set_hue_color("syn-08", 10, 10), id="hue-on-66"),
    pytest.param(lambda p: p.async_set_color_temp("syn-08", 3000), id="ctemp-on-66"),
    pytest.param(
        lambda p: p.async_set_shutter_times("syn-08", 1, 1, 1), id="times-on-66"
    ),
    pytest.param(lambda p: p.async_thermostat_setpoint("syn-14", 20), id="setpoint-14"),
    pytest.param(lambda p: p.async_thermostat_mode("syn-02", True), id="mode-water"),
    pytest.param(lambda p: p.async_thermostat_schedule("syn-10", True), id="auto-10"),
    pytest.param(lambda p: p.async_thermostat_offset("syn-02", 1), id="offset-water"),
    pytest.param(lambda p: p.async_set_meter_factor("syn-12", 10), id="meter-on-79"),
    pytest.param(lambda p: p.async_lock("syn-12", LockAction.LOCK), id="lock-on-79"),
    pytest.param(lambda p: p.async_ir_command("syn-07", 1), id="ir-on-lock"),
    pytest.param(lambda p: p.async_ir_led_query("syn-02"), id="ir-led-on-water"),
]


@pytest.mark.parametrize("call", UNSUPPORTED)
async def test_unsupported_device_type_is_refused_before_any_request(
    build: Builder, call: Call
) -> None:
    fake, panel = await build(debounce=0.05)
    start = len(fake.request_log)
    with pytest.raises(LupusCommandError):
        await call(panel)
    assert (len(fake.request_log), dict(panel.pending)) == (start, {})


INVALID: list[Any] = [
    pytest.param(lambda p: p.async_set_mode(3, ArmMode.ARMED), ValueError, id="area-3"),
    pytest.param(lambda p: p.async_set_mode(0, ArmMode.ARMED), ValueError, id="area-0"),
    pytest.param(
        lambda p: p.async_set_mode(True, ArmMode.ARMED), TypeError, id="area-bool"
    ),
    pytest.param(lambda p: p.async_set_mode(1, 1), TypeError, id="mode-int"),
    pytest.param(lambda p: p.async_switch("syn-08", "yes"), TypeError, id="on-str"),
    pytest.param(
        lambda p: p.async_switch("syn-08", True, -1), ValueError, id="auto-off-neg"
    ),
    pytest.param(
        lambda p: p.async_switch("syn-08", True, 86401), ValueError, id="auto-off-big"
    ),
    pytest.param(lambda p: p.async_cover("syn-10", "up"), TypeError, id="cover-str"),
    pytest.param(
        lambda p: p.async_set_level("syn-08", 101), ValueError, id="level-101"
    ),
    pytest.param(lambda p: p.async_set_level("syn-08", -1), ValueError, id="level-neg"),
    pytest.param(
        lambda p: p.async_set_level("syn-08", 50.5), TypeError, id="level-float"
    ),
    pytest.param(
        lambda p: p.async_set_level("syn-08", "50"), TypeError, id="level-str"
    ),
    pytest.param(
        lambda p: p.async_set_hue_color("syn-09", 361, 50), ValueError, id="hue-361"
    ),
    pytest.param(
        lambda p: p.async_set_hue_color("syn-09", 10, 101), ValueError, id="sat-101"
    ),
    pytest.param(
        lambda p: p.async_set_color_temp("syn-09", 2199), ValueError, id="ctemp-low"
    ),
    pytest.param(
        lambda p: p.async_set_color_temp("syn-09", 6501), ValueError, id="ctemp-high"
    ),
    pytest.param(
        lambda p: p.async_set_shutter_times("syn-10", 241, 1, 1),
        ValueError,
        id="times-on-241",
    ),
    pytest.param(
        lambda p: p.async_set_shutter_times("syn-10", 1, 1, -1),
        ValueError,
        id="times-turn-neg",
    ),
    pytest.param(
        lambda p: p.async_thermostat_setpoint("syn-12", 31),
        ValueError,
        id="setpoint-31",
    ),
    pytest.param(
        lambda p: p.async_thermostat_setpoint("syn-12", float("nan")),
        ValueError,
        id="setpoint-nan",
    ),
    pytest.param(
        lambda p: p.async_thermostat_mode("syn-12", "on"), TypeError, id="mode-str"
    ),
    pytest.param(
        lambda p: p.async_thermostat_offset("syn-12", 3), ValueError, id="offset-3"
    ),
    pytest.param(
        lambda p: p.async_set_meter_factor("syn-14", 0), ValueError, id="factor-0"
    ),
    pytest.param(lambda p: p.async_ir_command("syn-16", 0), ValueError, id="ir-0"),
    pytest.param(lambda p: p.async_ir_command("syn-16", 100), ValueError, id="ir-100"),
    pytest.param(lambda p: p.async_lock("syn-07", "lock"), TypeError, id="lock-str"),
    pytest.param(
        lambda p: p.async_send_sms(lupus.SmsProvider.SIM, "abc", "x"),
        ValueError,
        id="sms-number",
    ),
    pytest.param(
        lambda p: p.async_send_sms(lupus.SmsProvider.SIM, NUMBER, ""),
        ValueError,
        id="sms-empty",
    ),
    pytest.param(
        lambda p: p.async_send_sms(lupus.SmsProvider.GATEWAY, NUMBER, "a\x00b"),
        ValueError,
        id="sms-control",
    ),
    pytest.param(
        lambda p: p.async_send_sms(lupus.SmsProvider.SIM, NUMBER, "x" * 501),
        ValueError,
        id="sms-long",
    ),
    pytest.param(
        lambda p: p.async_send_sms(lupus.SmsProvider.SIM, 123, "x"),
        TypeError,
        id="sms-number-int",
    ),
]


@pytest.mark.parametrize(("call", "error"), INVALID)
async def test_invalid_arguments_raise_before_any_request(
    build: Builder, call: Call, error: type[Exception]
) -> None:
    fake, panel = await build(debounce=0.05)
    start = len(fake.request_log)
    with pytest.raises(error):
        await call(panel)
    assert (len(fake.request_log), dict(panel.pending)) == (start, {})
