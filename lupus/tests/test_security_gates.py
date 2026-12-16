"""Phase 1 gate security findings: hostile input, size caps, overload, snapshot leaks."""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from aiohttp import web
from helpers import names

from lupus import LupusOverloadError, LupusPanel, LupusResponseError
from lupus import parsers as p
from lupus.client import MAX_BODY_BYTES, MAX_RETRY_AFTER
from lupus.models import Camera
from lupus.redaction import find_leaks

if TYPE_CHECKING:
    from collections.abc import Callable

    from conftest import ClientFactory, PanelStarter, ServerStarter

    from lupus.testing import FakePanel

HUGE = "9" * 5000
BIG_FLOAT = "9" * 400
ENDPOINT = "/action/big"
HERE = Path(__file__).parent
SNAPSHOT_DIRS = [HERE / "__snapshots__", HERE.parents[1] / "tests" / "__snapshots__"]
SNAPSHOT_FILES = sorted(
    f for d in SNAPSHOT_DIRS if d.is_dir() for f in d.rglob("*") if f.is_file()
)

NUMERIC_PARSERS: list[tuple[Callable[[str | None], float | None], str]] = [
    (p.parse_power_w, "PSM_POWER"),
    (p.parse_energy_kwh, "POWER_METER_ENERGY"),
    (p.parse_temperature_c, "TS_DEGREE"),
    (p.parse_humidity_pct, "RH_HUMIDITY"),
    (p.parse_light, "LM_LUX"),
    (p.parse_wind_angle, "WIND_ANGLE"),
    (p.parse_wind_strength, "WIND_STRENGTH"),
    (p.parse_gust_strength, "GUST_STRENGTH"),
    (p.parse_pressure_mbar, "PRESSURE"),
    (p.parse_noise_db, "NOISE"),
    (p.parse_co2_ppm, "CO2"),
    (p.parse_valve_pct, "TRV_VALVE"),
    (p.parse_setpoint_c, "TRV_SETPOINT"),
]


def test_parse_rssi_with_an_oversized_digit_run_is_zero() -> None:
    assert p.parse_rssi("{WEB_MSG_X} " + HUGE) == 0


def test_device_row_with_oversized_rssi_equals_garbage_rssi() -> None:
    def parse(rssi: str) -> Any:
        row = {
            "sid": "d1",
            "name": "n",
            "type": "4",
            "area": "1",
            "zone": "1",
            "rssi": rssi,
        }
        return p.parse_device_rows({"senrows": [row]}, "senrows")

    assert parse("{WEB_MSG_X} " + HUGE) == parse("{WEB_MSG_X} x")


def test_panel_status_with_oversized_numbers_equals_garbage() -> None:
    def parse(value: str) -> Any:
        return p.parse_panel_status(
            {
                "updates": {
                    "rssi": value,
                    "alarm_ex": value,
                    "dc_ex": value,
                    "mode_a1": value,
                    "mode_a2": value,
                },
                "forms": {
                    "pcondform1": {"mode": value},
                    "pcondform2": {"mode": value},
                },
            }
        )

    assert parse(HUGE) == parse("x")


def test_log_rows_with_oversized_numbers_give_unparsed_fields() -> None:
    row = {
        "log_time": HUGE,
        "area": HUGE,
        "mode": "{AREA_MODE_" + HUGE + "}",
        "action": "a",
        "user": "",
        "source": "{WEB_MSG_DEVICE_AREA_ZONE}\t" + HUGE + "\t1",
        "msg": "m",
    }
    (entry,) = p.parse_log_rows({"logrows": [row]})
    assert (entry.time, entry.area, entry.zone) == (None, None, None)


@pytest.mark.parametrize(
    ("parser", "token"), [pytest.param(f, t, id=t) for f, t in NUMERIC_PARSERS]
)
def test_non_finite_numbers_are_rejected(
    parser: Callable[[str | None], float | None], token: str
) -> None:
    assert parser("{WEB_MSG_" + token + "} " + BIG_FLOAT) is None


def test_rssi_regex_is_not_quadratic_on_hostile_input() -> None:
    started = time.perf_counter()
    result = p.parse_rssi("{WEB_MSG_" * 50000)
    assert (result, time.perf_counter() - started < 0.5) == (0, True)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        pytest.param("1e308", MAX_RETRY_AFTER, id="huge-float"),
        pytest.param("99999", MAX_RETRY_AFTER, id="huge-int"),
        pytest.param("30", 30.0, id="normal"),
        pytest.param("-5", None, id="negative"),
        pytest.param("nan", None, id="nan"),
        pytest.param("inf", None, id="inf"),
    ],
)
async def test_retry_after_is_capped(
    start_server: ServerStarter,
    make_client: ClientFactory,
    header: str,
    expected: float | None,
) -> None:
    async def handler(_: web.Request) -> web.StreamResponse:
        return web.Response(status=429, headers={"Retry-After": header})

    client = make_client(await start_server({"big": handler}))
    with pytest.raises(LupusOverloadError) as error:
        await client.get_json(ENDPOINT)
    assert error.value.retry_after == expected


def test_limits_are_exported() -> None:
    assert (MAX_RETRY_AFTER, MAX_BODY_BYTES) == (300.0, 8 * 1024 * 1024)


async def test_oversized_body_is_a_response_error(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    async def handler(_: web.Request) -> web.StreamResponse:
        return web.Response(body=b" " * (9 * 1024 * 1024))

    client = make_client(await start_server({"big": handler}))
    with pytest.raises(LupusResponseError) as error:
        await client.get_json(ENDPOINT)
    assert error.value.status == 200


async def test_body_just_under_the_cap_works(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    padding = "x" * (MAX_BODY_BYTES - 100)

    async def handler(_: web.Request) -> web.StreamResponse:
        return web.json_response({"a": padding})

    client = make_client(await start_server({"big": handler}))
    assert len((await client.get_json(ENDPOINT))["a"]) == len(padding)


async def _fast_done(
    start_panel: PanelStarter, make_client: ClientFactory, fixture: str
) -> tuple[FakePanel, LupusPanel]:
    fake = await start_panel(fixture=fixture)
    panel = LupusPanel(make_client(fake.host), form_budget=50)
    await panel.async_update_fast()
    return fake, panel


async def test_overload_on_upic_aborts_the_slow_cycle(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake, panel = await _fast_done(start_panel, make_client, "synthetic_xt2_full")
    start = len(fake.request_log)
    fake.fail_endpoint("deviceListUPICGet", 503, headers={"Retry-After": "7"})
    with pytest.raises(LupusOverloadError) as error:
        await panel.async_update_slow()
    assert error.value.retry_after == 7.0
    assert names(fake)[start:][-1] == "deviceListUPICGet"
    assert fake.request_log[-1].status == 503


async def test_overload_on_a_form_job_aborts_but_keeps_earlier_results(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake, panel = await _fast_done(start_panel, make_client, "XT2_0.0.3.5L")
    start = len(fake.request_log)
    fake.fail_endpoint("deviceEditGet", 429, headers={"Retry-After": "9"})
    with pytest.raises(LupusOverloadError) as error:
        await panel.async_update_slow()
    cycle = names(fake)[start:]
    assert error.value.retry_after == 9.0
    assert (cycle[-1], fake.request_log[-1].status, cycle.count("deviceEditGet")) == (
        "deviceEditGet",
        429,
        1,
    )
    # Assumes the fixed requests (UPIC, cameras, logs) run before the form jobs.
    assert (len(panel.cameras), panel.devices_complete) == (1, True)


@pytest.mark.parametrize(
    "path", SNAPSHOT_FILES, ids=lambda f: f"{f.parent.parent.name}/{f.name}"
)
def test_snapshots_contain_no_leaks(path: Path) -> None:
    assert find_leaks(path.read_text()) == []


def test_snapshot_files_exist() -> None:
    assert SNAPSHOT_FILES


def test_camera_asdict_exposes_the_url() -> None:
    # Camera.url is hidden from repr only. Anything that serialises a Camera, such as
    # diagnostics, must redact the url itself.
    camera = Camera(1, "Front", "http://cam.invalid/stream", 2, False, False)
    assert dataclasses.asdict(camera)["url"] == "http://cam.invalid/stream"
