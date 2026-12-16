"""The ``LupusPanel`` facade (PLAN Phase 1 slice 5; testing-strategy §6)."""

from __future__ import annotations

import asyncio
import json
import math
from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest
from helpers import names

from lupus import (
    LupusAuthenticationError,
    LupusConnectionError,
    LupusError,
    LupusOverloadError,
    LupusPanel,
    LupusResponseError,
    LupusTimeoutError,
    clean_json_text,
)
from lupus.merge import assign_logs, merge_device_lists, merge_form
from lupus.models import Camera
from lupus.parsers import (
    parse_cameras,
    parse_device_rows,
    parse_edit_form,
    parse_log_rows,
    parse_panel_status,
    parse_system_info,
)
from lupus.testing.fake_panel import FIXTURES_DIR

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from conftest import ClientFactory, PanelStarter

    from lupus.testing import FakePanel

REAL = "XT2_0.0.3.5L"
FULL = "synthetic_xt2_full"
SMALL = "synthetic_xt2"
type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]

FIXTURE_NAMES = [REAL, FULL, SMALL]
FAST = ["panelCondGet", "deviceListGet", "deviceListPSSGet"]
SLOW_FIXED = {"deviceListUPICGet", "ipcamGet", "logsGet"}
FORM_ENDPOINTS = {
    "deviceEditGet",
    "deviceEditMeterGet",
    "deviceEditShutterGet",
    "deviceEditThermoGet",
}
# Jobs derived from the device types of FULL's fast lists (API reference §4.2).
FULL_JOBS = {
    ("deviceEditGet", "syn-01"),
    ("deviceEditGet", "syn-04"),
    ("deviceEditGet", "syn-05"),
    ("deviceEditGet", "syn-06"),
    ("deviceEditGet", "syn-10"),
    ("deviceEditGet", "syn-12"),
    ("deviceEditGet", "syn-13"),
    ("deviceEditGet", "syn-14"),
    ("deviceEditMeterGet", "syn-14"),
    ("deviceEditShutterGet", "syn-10"),
    ("deviceEditThermoGet", "syn-12"),
}
FORM_TYPES = {4, 7, 17, 37, 46, 50, 54, 76, 79, 81}
REAL_JOBS = {("deviceEditGet", f"dev-{n}") for n in (3, 4, 5)}
SMALL_JOBS = {("deviceEditGet", "dev-1")}


@pytest.fixture
def build(start_panel: PanelStarter, make_client: ClientFactory) -> Any:
    async def _build(
        fixture: str = REAL,
        *,
        form_budget: int | None = None,
        client_timeout: float = 5.0,
        **panel_kwargs: Any,
    ) -> Built:
        fake = await start_panel(fixture=fixture, **panel_kwargs)
        client = make_client(fake.host, timeout=client_timeout)
        facade = (
            LupusPanel(client)
            if form_budget is None
            else LupusPanel(client, form_budget=form_budget)
        )
        return fake, facade

    return _build


def load(fixture: str, endpoint: str) -> Any:
    return json.loads(
        clean_json_text((FIXTURES_DIR / fixture / f"{endpoint}.txt").read_text())
    )


def non_token(fake: FakePanel) -> list[str]:
    return [n for n in names(fake) if n != "tokenGet"]


def form_jobs(fake: FakePanel, start: int = 0) -> list[tuple[str, str]]:
    return [
        (r.endpoint.rsplit("/", 1)[-1], r.form["id"])
        for r in fake.request_log[start:]
        if r.endpoint.rsplit("/", 1)[-1] in FORM_ENDPOINTS
    ]


def expected_real_devices() -> dict[str, Any]:
    merged = merge_device_lists(
        parse_device_rows(load(REAL, "deviceListGet"), "senrows"),
        parse_device_rows(load(REAL, "deviceListPSSGet"), "pssrows"),
        parse_device_rows(load(REAL, "deviceListUPICGet"), "upicrows"),
    )
    for device_id, device in list(merged.items()):
        if device.type_raw not in FORM_TYPES:
            continue
        form = parse_edit_form(load(REAL, f"deviceEditGet__{device_id}"))
        merged[device_id] = merge_form(device, form)
    return assign_logs(merged, parse_log_rows(load(REAL, "logsGet")))


async def test_initial_state_is_empty(build: Builder) -> None:
    _, panel = await build()
    assert (
        panel.status,
        dict(panel.devices),
        panel.cameras,
        panel.new_log_entries,
        panel.devices_complete,
        panel.slow_errors,
    ) == (None, {}, (), (), False, 0)


async def test_fast_update_requests_the_three_endpoints_in_order(
    build: Builder,
) -> None:
    fake, panel = await build()
    await panel.async_update_fast()
    assert [
        (r.method, r.endpoint.rsplit("/", 1)[-1], r.form)
        for r in fake.request_log
        if not r.endpoint.endswith("tokenGet")
    ] == [
        ("GET", "panelCondGet", {}),
        ("GET", "deviceListGet", {}),
        ("GET", "deviceListPSSGet", {}),
    ]


async def test_fast_update_fills_status_and_devices(build: Builder) -> None:
    _, panel = await build()
    await panel.async_update_fast()
    expected = merge_device_lists(
        parse_device_rows(load(REAL, "deviceListGet"), "senrows"),
        parse_device_rows(load(REAL, "deviceListPSSGet"), "pssrows"),
    )
    assert panel.status == parse_panel_status(load(REAL, "panelCondGet"))
    assert dict(panel.devices) == expected
    assert len(panel.devices) == 23


async def test_devices_view_is_read_only(build: Builder) -> None:
    _, panel = await build()
    await panel.async_update_fast()
    with pytest.raises(TypeError):
        panel.devices["dev-1"] = panel.devices["dev-2"]  # type: ignore[index]


async def test_unchanged_polls_give_equal_models(build: Builder) -> None:
    _, panel = await build()
    await panel.async_update_fast()
    first_status, first_devices = panel.status, dict(panel.devices)
    await panel.async_update_fast()
    assert (panel.status, dict(panel.devices)) == (first_status, first_devices)


async def test_real_slow_cycle_request_counts(build: Builder) -> None:
    fake, panel = await build(form_budget=5)
    await panel.async_update_fast()
    start = len(fake.request_log)
    await panel.async_update_slow()
    cycle = [n for n in names(fake)[start:] if n != "tokenGet"]
    assert (len(cycle), Counter(cycle)) == (
        6,
        Counter(
            {"deviceListUPICGet": 1, "ipcamGet": 1, "logsGet": 1, "deviceEditGet": 3}
        ),
    )
    assert set(form_jobs(fake)) == REAL_JOBS


async def test_slow_requests_use_the_documented_methods_and_forms(
    build: Builder,
) -> None:
    fake, panel = await build(FULL, form_budget=20)
    await panel.async_update_fast()
    start = len(fake.request_log)
    await panel.async_update_slow()
    seen = {
        (r.method, r.endpoint.rsplit("/", 1)[-1], tuple(sorted(r.form.items())))
        for r in fake.request_log[start:]
        if not r.endpoint.endswith("tokenGet")
    }
    assert seen == {
        ("GET", "deviceListUPICGet", ()),
        ("GET", "ipcamGet", ()),
        ("POST", "logsGet", (("max_count", "10"),)),
        *{("POST", e, (("id", i),)) for e, i in FULL_JOBS},
    }


async def test_a_budget_of_zero_still_runs_the_fixed_requests(build: Builder) -> None:
    fake, panel = await build(form_budget=0)
    await panel.async_update_fast()
    start = len(fake.request_log)
    await panel.async_update_slow()
    cycle = [n for n in names(fake)[start:] if n != "tokenGet"]
    assert set(cycle) == SLOW_FIXED
    assert len(cycle) == 3


@pytest.mark.parametrize(
    ("fixture", "jobs"),
    [
        pytest.param(FULL, FULL_JOBS, id="full"),
        pytest.param(REAL, REAL_JOBS, id="real"),
        pytest.param(SMALL, SMALL_JOBS, id="small"),
    ],
)
async def test_budget_larger_than_jobs_requests_each_job_exactly_once(
    build: Builder, fixture: str, jobs: set[tuple[str, str]]
) -> None:
    fake, panel = await build(fixture, form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    assert Counter(form_jobs(fake)) == Counter(jobs)


@pytest.mark.parametrize("budget", [1, 2, 3, 5, 11])
async def test_round_robin_covers_every_job_once_per_round(
    build: Builder, budget: int
) -> None:
    fake, panel = await build(FULL, form_budget=budget)
    await panel.async_update_fast()
    cycles = math.ceil(len(FULL_JOBS) / budget)
    per_cycle: list[int] = []
    for _ in range(cycles):
        before = len(form_jobs(fake))
        await panel.async_update_slow()
        per_cycle.append(len(form_jobs(fake)) - before)
    requested = form_jobs(fake)
    assert per_cycle[:-1] == [budget] * (cycles - 1)
    assert Counter(requested[: len(FULL_JOBS)]) == Counter(FULL_JOBS)


async def test_cursor_wraps_after_a_full_round(build: Builder) -> None:
    fake, panel = await build(FULL, form_budget=4)
    await panel.async_update_fast()
    for _ in range(4):
        await panel.async_update_slow()
    requested = form_jobs(fake)
    assert len(requested) == 16
    assert requested[11:] == requested[:5]


async def test_slow_cycle_merges_forms_logs_and_lists(build: Builder) -> None:
    _, panel = await build(form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    expected = expected_real_devices()
    assert dict(panel.devices) == expected
    assert {i: dict(d.raw) for i, d in panel.devices.items()} == {
        i: dict(d.raw) for i, d in expected.items()
    }


async def test_edit_form_keys_land_in_raw_but_list_values_win(build: Builder) -> None:
    _, panel = await build(form_budget=50)
    await panel.async_update_fast()
    list_raw = dict(panel.devices["dev-3"].raw)
    await panel.async_update_slow()
    form = parse_edit_form(load(REAL, "deviceEditGet__dev-3"))
    raw = panel.devices["dev-3"].raw
    assert {k: raw[k] for k in list_raw} == list_raw
    assert {k: raw[k] for k in form if k not in list_raw} == {
        k: v for k, v in form.items() if k not in list_raw
    }
    assert set(form) - set(list_raw)


async def test_logmsg_comes_from_the_log_rows(build: Builder) -> None:
    _, panel = await build(form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    expected = expected_real_devices()
    assert {i: d.logmsg for i, d in panel.devices.items()} == {
        i: d.logmsg for i, d in expected.items()
    }
    assert any(d.logmsg for d in panel.devices.values())


async def test_cameras_from_ipcamget(build: Builder) -> None:
    _, panel = await build()
    await panel.async_update_fast()
    await panel.async_update_slow()
    assert panel.cameras == parse_cameras(load(REAL, "ipcamGet"))
    assert len(panel.cameras) == 1


async def test_upic_devices_join_the_merged_view(build: Builder) -> None:
    _, panel = await build(FULL, form_budget=50)
    await panel.async_update_fast()
    assert "syn-16" not in panel.devices
    await panel.async_update_slow()
    assert panel.devices["syn-16"].type_raw == 52
    assert len(panel.devices) == 16


async def test_devices_complete_lifecycle(build: Builder) -> None:
    fake, panel = await build(FULL, form_budget=50)
    trail = [panel.devices_complete]
    await panel.async_update_fast()
    trail.append(panel.devices_complete)
    fake.fail_endpoint("deviceListUPICGet", 500)
    await panel.async_update_slow()
    trail.append(panel.devices_complete)
    await panel.async_update_slow()
    trail.append(panel.devices_complete)
    fake.fail_endpoint("deviceListUPICGet", 500)
    await panel.async_update_slow()
    trail.append(panel.devices_complete)
    await panel.async_update_slow()
    trail.append(panel.devices_complete)
    assert trail == [False, False, False, True, False, True]


async def test_upic_devices_survive_a_failed_upic_request_and_fast_updates(
    build: Builder,
) -> None:
    fake, panel = await build(FULL, form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    fake.fail_endpoint("deviceListUPICGet", 500)
    await panel.async_update_slow()
    assert "syn-16" in panel.devices
    await panel.async_update_fast()
    assert "syn-16" in panel.devices


async def test_system_info(build: Builder) -> None:
    fake, panel = await build(FULL)
    info = await panel.async_get_system_info()
    assert dict(info) == dict(parse_system_info(load(FULL, "systemGet")))
    assert info
    assert [
        (r.method, r.endpoint)
        for r in fake.request_log
        if not r.endpoint.endswith("tokenGet")
    ] == [("GET", "/action/systemGet")]


async def test_system_info_without_sysform_is_empty(build: Builder) -> None:
    fake, panel = await build()
    fake.set_response("systemGet", {"forms": {}})
    assert dict(await panel.async_get_system_info()) == {}


async def test_system_info_error_propagates(build: Builder) -> None:
    fake, panel = await build()
    fake.set_response("systemGet", "not json")
    with pytest.raises(LupusResponseError):
        await panel.async_get_system_info()


def _log_body(*rows: tuple[int, str]) -> dict[str, Any]:
    return {
        "logrows": [
            {
                "log_time": str(stamp),
                "area": "1",
                "mode": "{AREA_MODE_0}",
                "action": "{LOG_MSG_DEVICE_LB}",
                "user": "",
                "source": "{WEB_MSG_DEVICE_AREA_ZONE}\t1\t20(Device 1)",
                "device_type": "{D_TYPE_93}",
                "msg": msg,
            }
            for stamp, msg in rows
        ]
    }


async def test_log_baseline_then_new_rows(build: Builder) -> None:
    fake, panel = await build(form_budget=0)
    await panel.async_update_fast()
    await panel.async_update_slow()
    first = panel.new_log_entries
    newest = 946728000
    fake.set_response(
        "logsGet",
        {
            "logrows": [
                *_log_body((newest + 100, "{LOG_MSG_TRIGGER}"))["logrows"],
                *load(REAL, "logsGet")["logrows"],
            ]
        },
    )
    await panel.async_update_slow()
    second = panel.new_log_entries
    await panel.async_update_slow()
    third = panel.new_log_entries
    assert (first, [e.time for e in second], third) == (
        (),
        [datetime(2000, 1, 1, 12, 1, 40, tzinfo=UTC)],
        (),
    )


async def test_new_log_entries_is_a_tuple_of_the_last_cycle(build: Builder) -> None:
    fake, panel = await build(form_budget=0)
    await panel.async_update_fast()
    await panel.async_update_slow()
    fake.set_response(
        "logsGet", _log_body((946728200, "a"), (946728300, "b"), (946727000, "old"))
    )
    await panel.async_update_slow()
    assert isinstance(panel.new_log_entries, tuple)
    assert sorted(e.message for e in panel.new_log_entries) == ["a", "b"]


async def test_fast_update_failure_keeps_previous_state(build: Builder) -> None:
    fake, panel = await build()
    await panel.async_update_fast()
    status, devices = panel.status, dict(panel.devices)
    fake.fail_endpoint("deviceListPSSGet", 500)
    with pytest.raises(LupusError):
        await panel.async_update_fast()
    assert (panel.status, dict(panel.devices)) == (status, devices)


async def test_fast_failure_on_first_update_leaves_nothing_committed(
    build: Builder,
) -> None:
    fake, panel = await build()
    fake.fail_endpoint("deviceListPSSGet", 500)
    with pytest.raises(LupusError):
        await panel.async_update_fast()
    assert (panel.status, dict(panel.devices)) == (None, {})


@pytest.mark.parametrize("endpoint", FAST)
async def test_any_failing_fast_request_is_an_error_and_commits_nothing(
    build: Builder, endpoint: str
) -> None:
    fake, panel = await build()
    fake.fail_endpoint(endpoint, 500)
    with pytest.raises(LupusResponseError):
        await panel.async_update_fast()
    assert panel.status is None


async def test_fast_overload_carries_retry_after(build: Builder) -> None:
    fake, panel = await build()
    fake.fail_endpoint("deviceListGet", 429, headers={"Retry-After": "7"})
    with pytest.raises(LupusOverloadError) as error:
        await panel.async_update_fast()
    assert error.value.retry_after == 7


async def test_fast_malformed_json_is_a_response_error(build: Builder) -> None:
    fake, panel = await build()
    fake.set_response("deviceListGet", "{not json")
    with pytest.raises(LupusResponseError):
        await panel.async_update_fast()


async def test_fast_401_after_retry_is_an_authentication_error(build: Builder) -> None:
    fake, panel = await build()
    fake.fail_endpoint("panelCondGet", 401, times=2)
    with pytest.raises(LupusAuthenticationError):
        await panel.async_update_fast()


async def test_fast_connection_error(build: Builder) -> None:
    fake, panel = await build()
    await fake.stop()
    with pytest.raises(LupusConnectionError):
        await panel.async_update_fast()


async def test_fast_timeout(build: Builder) -> None:
    _, panel = await build(latency=0.5, client_timeout=0.05)
    with pytest.raises(LupusTimeoutError):
        await panel.async_update_fast()


@pytest.mark.parametrize(
    "endpoint", ["deviceListUPICGet", "ipcamGet", "logsGet", "deviceEditGet"]
)
async def test_a_failed_slow_job_is_counted_and_others_continue(
    build: Builder, endpoint: str
) -> None:
    fake, panel = await build(form_budget=50)
    await panel.async_update_fast()
    fake.fail_endpoint(endpoint, 500)
    await panel.async_update_slow()
    cycle = Counter(non_token(fake))
    assert panel.slow_errors == 1
    assert {n: cycle[n] for n in SLOW_FIXED} == dict.fromkeys(SLOW_FIXED, 1)
    assert cycle["deviceEditGet"] == 3


async def test_slow_errors_reset_on_the_next_clean_cycle(build: Builder) -> None:
    fake, panel = await build(form_budget=50)
    await panel.async_update_fast()
    fake.fail_endpoint("ipcamGet", 500)
    fake.fail_endpoint("logsGet", 500)
    await panel.async_update_slow()
    during = panel.slow_errors
    await panel.async_update_slow()
    assert (during, panel.slow_errors) == (2, 0)


async def test_slow_malformed_json_is_counted(build: Builder) -> None:
    fake, panel = await build(form_budget=50)
    await panel.async_update_fast()
    fake.set_response("ipcamGet", "garbage")
    await panel.async_update_slow()
    assert (panel.slow_errors, panel.cameras) == (1, ())


async def test_failed_camera_request_keeps_previous_cameras(build: Builder) -> None:
    fake, panel = await build(form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    fake.fail_endpoint("ipcamGet", 500)
    await panel.async_update_slow()
    assert len(panel.cameras) == 1


async def test_slow_authentication_error_propagates(build: Builder) -> None:
    fake, panel = await build(form_budget=50)
    await panel.async_update_fast()
    fake.fail_endpoint("ipcamGet", 401, times=2)
    with pytest.raises(LupusAuthenticationError):
        await panel.async_update_slow()


async def test_slow_raises_when_every_job_failed(build: Builder) -> None:
    fake, panel = await build(SMALL, form_budget=50)
    await panel.async_update_fast()
    for endpoint in (*SLOW_FIXED, "deviceEditGet"):
        fake.fail_endpoint(endpoint, 500)
    with pytest.raises(LupusResponseError):
        await panel.async_update_slow()


async def test_slow_connection_loss_with_every_job_failing_raises(
    build: Builder,
) -> None:
    fake, panel = await build(SMALL, form_budget=50)
    await panel.async_update_fast()
    await fake.stop()
    with pytest.raises(LupusConnectionError):
        await panel.async_update_slow()


async def test_one_request_in_flight_with_gathered_fast_and_slow(
    build: Builder,
) -> None:
    fake, panel = await build(FULL, form_budget=5, latency=0.01)
    await panel.async_update_fast()
    await asyncio.gather(
        panel.async_update_slow(), panel.async_update_fast(), panel.async_update_fast()
    )
    assert fake.max_concurrent == 1


async def test_fast_requests_overtake_the_running_slow_cycle(build: Builder) -> None:
    fake, panel = await build(FULL, form_budget=5, latency=0.05)
    await panel.async_update_fast()
    start = len(fake.request_log)
    slow = asyncio.create_task(panel.async_update_slow())
    await asyncio.sleep(0.08)
    fast = asyncio.create_task(panel.async_update_fast())
    await asyncio.gather(slow, fast)
    sequence = [n for n in names(fake)[start:] if n != "tokenGet"]
    first = sequence.index("panelCondGet")
    assert sequence[first : first + 3] == FAST
    assert first <= 2
    assert len(sequence) == 3 + 8


async def test_repr_never_leaks_urls_or_credentials(build: Builder) -> None:
    fake, panel = await build(form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    text = repr(panel) + str(panel) + "".join(repr(c) + str(c) for c in panel.cameras)
    assert [secret in text for secret in ("camera-1.invalid", fake.host, "pass")] == [
        False,
        False,
        False,
    ]
    assert isinstance(panel.cameras[0], Camera)


@pytest.mark.parametrize("fixture", [pytest.param(f, id=f) for f in FIXTURE_NAMES])
async def test_every_fixture_parses_through_the_facade(
    build: Builder, fixture: str
) -> None:
    fake, panel = await build(fixture, form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    ids = {
        row.get("sid") or row.get("id")
        for endpoint, key in (
            ("deviceListGet", "senrows"),
            ("deviceListPSSGet", "pssrows"),
            ("deviceListUPICGet", "upicrows"),
        )
        for row in load(fixture, endpoint)[key]
    }
    assert (
        panel.status is not None,
        set(panel.devices) == ids,
        panel.slow_errors,
        panel.devices_complete,
        {r.status for r in fake.request_log},
    ) == (True, True, 0, True, {200})
