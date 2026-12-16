"""FakePanel write endpoints: stateful reads, apply_delay, write_result, writes log."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

import aiohttp
import pytest
from helpers import basic, call, get_token
from write_helpers import FULL, REAL, load

from lupus import clean_json_text

if TYPE_CHECKING:
    from conftest import PanelStarter

    from lupus.testing import FakePanel

OK = {"result": 1, "message": ""}
REJECTED = {"result": 0, "message": "nope"}


async def exchange(
    session: aiohttp.ClientSession,
    panel: FakePanel,
    token: str,
    endpoint: str,
    form: dict[str, str] | None = None,
) -> tuple[int, Any]:
    status, body = await call(
        session,
        panel,
        "GET" if form is None else "POST",
        endpoint,
        token=token,
        authorization=basic(),
        form=form,
    )
    return status, json.loads(clean_json_text(body.decode()))


async def started(
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    fixture: str = FULL,
    **kw: Any,
) -> tuple[FakePanel, str]:
    panel = await start_panel(fixture=fixture, **kw)
    return panel, await get_token(session, panel)


def row(body: Any, key: str, sid: str) -> dict[str, Any]:
    return next(r for r in body[key] if (r.get("sid") or r.get("id")) == sid)


async def test_panel_cond_post_changes_the_mode_in_later_reads(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    answer = await exchange(
        session, panel, token, "panelCondPost", {"area": "1", "mode": "2"}
    )
    _, cond = await exchange(session, panel, token, "panelCondGet")
    assert answer == (200, OK)
    assert (cond["forms"]["pcondform1"]["mode"], cond["updates"]["mode_a1"]) == (
        "2",
        "{AREA_MODE_2}",
    )


async def test_panel_cond_post_leaves_the_other_area_alone(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    before = await exchange(session, panel, token, "panelCondGet")
    await exchange(session, panel, token, "panelCondPost", {"area": "1", "mode": "3"})
    _, after = await exchange(session, panel, token, "panelCondGet")
    assert (after["forms"]["pcondform2"], after["updates"]["mode_a2"]) == (
        before[1]["forms"]["pcondform2"],
        before[1]["updates"]["mode_a2"],
    )


async def test_panel_cond_post_for_area_two(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    await exchange(session, panel, token, "panelCondPost", {"area": "2", "mode": "0"})
    _, cond = await exchange(session, panel, token, "panelCondGet")
    assert (cond["forms"]["pcondform2"]["mode"], cond["updates"]["mode_a2"]) == (
        "0",
        "{AREA_MODE_0}",
    )


@pytest.mark.parametrize(
    ("sw", "status_ex"),
    [pytest.param("on", "1", id="on"), pytest.param("off", "0", id="off")],
)
async def test_ha_execute_post_switches_the_device_row_by_area_and_zone(
    start_panel: PanelStarter, session: aiohttp.ClientSession, sw: str, status_ex: str
) -> None:
    panel, token = await started(start_panel, session)
    answer = await exchange(
        session, panel, token, "haExecutePost", {"exec": f"a=1&z=6&sw={sw}&pd="}
    )
    _, devices = await exchange(session, panel, token, "deviceListGet")
    others_before = [
        r for r in load(FULL, "deviceListGet")["senrows"] if r["sid"] != "syn-08"
    ]
    others_after = [r for r in devices["senrows"] if r["sid"] != "syn-08"]
    assert answer == (200, OK)
    assert row(devices, "senrows", "syn-08")["status_ex"] == status_ex
    assert others_after == others_before


@pytest.mark.parametrize(
    ("sw", "present", "absent", "status_ex"),
    [
        pytest.param("on", "{WEB_MSG_PSS_ON}", "{WEB_MSG_PSS_OFF}", "1", id="on"),
        pytest.param("off", "{WEB_MSG_PSS_OFF}", "{WEB_MSG_PSS_ON}", "0", id="off"),
    ],
)
async def test_ha_execute_post_rewrites_the_pss_token(
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    sw: str,
    present: str,
    absent: str,
    status_ex: str,
) -> None:
    panel, token = await started(start_panel, session, REAL)
    await exchange(
        session, panel, token, "haExecutePost", {"exec": f"a=1&z=7&sw={sw}&pd=:60"}
    )
    _, pss = await exchange(session, panel, token, "deviceListPSSGet")
    _, devices = await exchange(session, panel, token, "deviceListGet")
    status = row(pss, "pssrows", "dev-17")["status"]
    assert (present in status, absent in status) == (True, False)
    assert row(devices, "senrows", "dev-17")["status_ex"] == status_ex


async def test_ha_execute_post_on_a_pss_only_device(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    await exchange(
        session, panel, token, "haExecutePost", {"exec": "a=2&z=4&sw=on&pd="}
    )
    _, pss = await exchange(session, panel, token, "deviceListPSSGet")
    assert "{WEB_MSG_PSS_ON}" in row(pss, "pssrows", "syn-15")["status"]


async def test_ha_execute_post_for_an_unknown_zone_changes_no_read(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    await exchange(
        session, panel, token, "haExecutePost", {"exec": "a=1&z=499&sw=on&pd="}
    )
    _, devices = await exchange(session, panel, token, "deviceListGet")
    assert devices == load(FULL, "deviceListGet")


@pytest.mark.parametrize(
    ("endpoint", "form"),
    [
        pytest.param(
            "deviceSwitchDimmerPost", {"id": "syn-08", "level": "40"}, id="dimmer"
        ),
        pytest.param(
            "deviceEditShutterPost",
            {"id": "syn-10", "on_time": "125", "off_time": "130", "turn_time": "5"},
            id="shutter",
        ),
        pytest.param(
            "deviceEditThermoPost",
            {"id": "syn-12", "act": "t_mode", "thermo_mode": "4"},
            id="thermo",
        ),
        pytest.param(
            "deviceEditMeterPost", {"id": "syn-14", "factor": "1000"}, id="meter"
        ),
        pytest.param("nukiCmd", {"id": "syn-07", "action": "2"}, id="nuki"),
        pytest.param("deviceDoUPICPost", {"id": "syn-16", "mode": "3"}, id="ir"),
        pytest.param(
            "sendSMSPost", {"phone": "+10000000001", "smstext": "hi"}, id="sms"
        ),
        pytest.param(
            "smsgwTestPost", {"to": "+10000000001", "message": "hi"}, id="sms-gw"
        ),
        pytest.param("deviceEditPost", {"id": "syn-01", "sname": "X"}, id="edit"),
    ],
)
async def test_other_writes_are_accepted_logged_and_change_no_list_or_status_read(
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    endpoint: str,
    form: dict[str, str],
) -> None:
    panel, token = await started(start_panel, session)
    answer = await exchange(session, panel, token, endpoint, form)
    reads = [
        (await exchange(session, panel, token, name))[1]
        for name in ("panelCondGet", "deviceListGet", "deviceListPSSGet")
    ]
    assert answer == (200, OK)
    assert [(r.method, r.endpoint, r.form) for r in panel.writes] == [
        ("POST", f"/action/{endpoint}", form)
    ]
    assert reads == [
        load(FULL, name)
        for name in ("panelCondGet", "deviceListGet", "deviceListPSSGet")
    ]


async def test_device_edit_post_stores_the_posted_form_as_the_new_ssform(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    posted = {
        "id": "syn-01",
        "sarea": "1",
        "szone": "1",
        "sname": "Renamed",
        "scond_bypass": "1",
    }
    await exchange(session, panel, token, "deviceEditPost", posted)
    _, form = await exchange(session, panel, token, "deviceEditGet", {"id": "syn-01"})
    _, other = await exchange(session, panel, token, "deviceEditGet", {"id": "syn-02"})
    expected = {
        "id": "syn-01",
        "sarea": 1,
        "szone": 1,
        "sname": "Renamed",
        "scond_bypass": 1,
    }
    assert form == {"forms": {"ssform": expected}}
    assert other == load(FULL, "deviceEditGet__syn-02")


async def test_writes_lists_only_write_endpoints_in_order(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    await exchange(session, panel, token, "panelCondGet")
    await exchange(session, panel, token, "panelCondPost", {"area": "1", "mode": "1"})
    await exchange(session, panel, token, "deviceEditGet", {"id": "syn-01"})
    await exchange(session, panel, token, "nukiCmd", {"id": "syn-07", "action": "1"})
    assert [r.endpoint for r in panel.writes] == [
        "/action/panelCondPost",
        "/action/nukiCmd",
    ]
    assert {r.endpoint for r in panel.writes} <= {r.endpoint for r in panel.request_log}


async def test_a_write_without_a_token_is_unauthorized(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, _ = await started(start_panel, session)
    status, _body = await call(
        session,
        panel,
        "POST",
        "panelCondPost",
        token=None,
        authorization=basic(),
        form={"area": "1", "mode": "1"},
    )
    assert (status, panel.writes) == (401, [])


async def test_fail_endpoint_applies_to_write_endpoints(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    panel.fail_endpoint("panelCondPost", 500)
    status, _ = await call(
        session,
        panel,
        "POST",
        "panelCondPost",
        token=token,
        authorization=basic(),
        form={"area": "1", "mode": "1"},
    )
    _, cond = await exchange(session, panel, token, "panelCondGet")
    assert (status, cond["updates"]["mode_a1"]) == (500, "{AREA_MODE_0}")


async def test_write_result_answers_the_next_write_and_applies_nothing(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    panel.write_result(0)
    first = await exchange(
        session, panel, token, "panelCondPost", {"area": "1", "mode": "1"}
    )
    _, cond = await exchange(session, panel, token, "panelCondGet")
    second = await exchange(
        session, panel, token, "panelCondPost", {"area": "1", "mode": "1"}
    )
    assert (first, second) == ((200, REJECTED), (200, OK))
    assert cond == load(FULL, "panelCondGet")


async def test_write_result_times_and_custom_result(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    panel.write_result(2, times=2)
    answers = [
        (
            await exchange(
                session, panel, token, "nukiCmd", {"id": "syn-07", "action": "1"}
            )
        )[1]
        for _ in range(3)
    ]
    assert answers == [{"result": 2, "message": "nope"}] * 2 + [OK]


async def test_write_result_for_one_endpoint_only(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    panel.write_result(0, endpoint="nukiCmd")
    other = await exchange(
        session, panel, token, "panelCondPost", {"area": "1", "mode": "1"}
    )
    target = await exchange(
        session, panel, token, "nukiCmd", {"id": "syn-07", "action": "1"}
    )
    assert (other, target) == ((200, OK), (200, REJECTED))


async def test_write_result_does_not_touch_reads(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session)
    panel.write_result(0)
    _, cond = await exchange(session, panel, token, "panelCondGet")
    answer = await exchange(
        session, panel, token, "panelCondPost", {"area": "1", "mode": "1"}
    )
    assert (cond, answer) == (load(FULL, "panelCondGet"), (200, REJECTED))


async def test_apply_delay_keeps_reads_old_until_it_has_passed(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session, apply_delay=0.3)
    answer = await exchange(
        session, panel, token, "panelCondPost", {"area": "1", "mode": "1"}
    )
    _, early = await exchange(session, panel, token, "panelCondGet")
    await asyncio.sleep(0.6)
    _, late = await exchange(session, panel, token, "panelCondGet")
    assert answer == (200, OK)
    assert (early["updates"]["mode_a1"], late["updates"]["mode_a1"]) == (
        "{AREA_MODE_0}",
        "{AREA_MODE_1}",
    )


async def test_apply_delay_holds_back_device_switching_too(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel, token = await started(start_panel, session, apply_delay=0.3)
    await exchange(
        session, panel, token, "haExecutePost", {"exec": "a=1&z=6&sw=off&pd="}
    )
    _, early = await exchange(session, panel, token, "deviceListGet")
    await asyncio.sleep(0.6)
    _, late = await exchange(session, panel, token, "deviceListGet")
    assert (
        row(early, "senrows", "syn-08")["status_ex"],
        row(late, "senrows", "syn-08")["status_ex"],
    ) == ("1", "0")
