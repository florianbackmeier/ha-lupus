"""parse_panel_status over panelCondGet bodies (API reference §4.1, §4.4, §9.1)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from lupus import clean_json_text
from lupus.models import AreaStatus, ArmMode, PanelStatus
from lupus.parsers import parse_panel_status
from lupus.testing.fake_panel import FIXTURES_DIR


def load(fixture: str) -> dict[str, Any]:
    text = (FIXTURES_DIR / fixture / "panelCondGet.txt").read_text()
    body: dict[str, Any] = json.loads(clean_json_text(text))
    return body


def body(
    mode_a1: Any = "0",
    mode_a2: Any = "0",
    alarm_ex: Any = "0",
    **updates: Any,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "dc_ex": "1",
        "alarm_ex": alarm_ex,
        "battery_ok": "1",
        "tamper_ok": "1",
        "interference_ok": "1",
        "ac_activation_ok": "1",
        "rssi": "1",
        "sig_gsm_ok": "1",
    }
    return {
        "updates": base | updates,
        "forms": {"pcondform1": {"mode": mode_a1}, "pcondform2": {"mode": mode_a2}},
    }


class TestRealCapture:
    def test_idle_xt2(self) -> None:
        assert parse_panel_status(load("XT2_0.0.3.5L")) == PanelStatus(
            mode_a1=0,
            mode_a2=0,
            alarm_ex=0,
            doors_open=False,
            battery_ok=True,
            tamper_ok=True,
            interference_ok=True,
            ac_ok=True,
            gsm_ok=True,
            rssi=1,
            reachable=True,
        )

    def test_synthetic_area_2_armed_and_triggered(self) -> None:
        status = parse_panel_status(load("synthetic_xt2_full"))
        assert status.areas == (
            AreaStatus(area=1, mode=ArmMode.DISARMED, triggered=False),
            AreaStatus(area=2, mode=ArmMode.ARMED, triggered=True),
        )
        assert status.doors_open is True

    def test_synthetic_with_integer_values_and_no_mode_tokens(self) -> None:
        status = parse_panel_status(load("synthetic_xt2"))
        assert (status.mode_a1, status.mode_a2, status.alarm_ex) == (0, 0, 0)
        assert (status.doors_open, status.rssi, status.reachable) == (False, 6, True)


class TestAlarmMatrix:
    @pytest.mark.parametrize(
        "area", [pytest.param(1, id="area-1"), pytest.param(2, id="area-2")]
    )
    @pytest.mark.parametrize(
        "alarm_ex", [pytest.param(a, id=f"alarm{a}") for a in (0, 1, 2)]
    )
    @pytest.mark.parametrize("mode", [pytest.param(m, id=f"mode{m}") for m in range(5)])
    def test_triggered_iff_alarm_ex_equals_area_in_any_mode(
        self, mode: int, alarm_ex: int, area: int
    ) -> None:
        other_mode = (mode + 1) % 5
        modes = {1: (mode, other_mode), 2: (other_mode, mode)}[area]
        status = parse_panel_status(
            body(mode_a1=str(modes[0]), mode_a2=str(modes[1]), alarm_ex=str(alarm_ex))
        )
        area_status = status.areas[area - 1]
        assert area_status == AreaStatus(
            area=area, mode=ArmMode(mode), triggered=alarm_ex == area
        )
        assert status.areas[2 - area].mode == ArmMode(other_mode)
        assert status.areas[2 - area].triggered is (alarm_ex == 3 - area)

    @pytest.mark.parametrize(
        "alarm_ex",
        [pytest.param(2, id="int"), pytest.param("2", id="string")],
    )
    def test_alarm_ex_accepts_strings_and_ints(self, alarm_ex: Any) -> None:
        status = parse_panel_status(body(alarm_ex=alarm_ex))
        assert [a.triggered for a in status.areas] == [False, True]

    @pytest.mark.parametrize(
        "alarm_ex",
        [
            pytest.param("abc", id="letters"),
            pytest.param("", id="empty"),
            pytest.param(None, id="none"),
            pytest.param("3", id="out-of-range"),
        ],
    )
    def test_unparseable_or_out_of_range_alarm_ex_triggers_no_area(
        self, alarm_ex: Any
    ) -> None:
        status = parse_panel_status(body(alarm_ex=alarm_ex))
        assert [a.triggered for a in status.areas] == [False, False]

    def test_mode_comes_from_the_forms_when_update_tokens_are_absent(self) -> None:
        status = parse_panel_status(body(mode_a1="3", mode_a2="4"))
        assert (status.mode_a1, status.mode_a2) == (3, 4)

    def test_mode_matches_update_tokens_when_both_are_present(self) -> None:
        payload = body(mode_a1="2", mode_a2="1")
        payload["updates"]["mode_a1"] = "{AREA_MODE_2}"
        payload["updates"]["mode_a2"] = "{AREA_MODE_1}"
        status = parse_panel_status(payload)
        assert (status.mode_a1, status.mode_a2) == (2, 1)


class TestStatusFlags:
    @pytest.mark.parametrize(
        ("dc_ex", "doors_open"),
        [
            pytest.param("0", True, id="string-zero-means-open"),
            pytest.param(0, True, id="int-zero-means-open"),
            pytest.param("1", False, id="string-one-closed"),
            pytest.param(1, False, id="int-one-closed"),
        ],
    )
    def test_doors_open_is_dc_ex_zero(self, dc_ex: Any, doors_open: bool) -> None:
        assert parse_panel_status(body(dc_ex=dc_ex)).doors_open is doors_open

    @pytest.mark.parametrize(
        ("key", "attribute"),
        [
            pytest.param("battery_ok", "battery_ok", id="battery"),
            pytest.param("tamper_ok", "tamper_ok", id="tamper"),
            pytest.param("interference_ok", "interference_ok", id="interference"),
            pytest.param("ac_activation_ok", "ac_ok", id="ac"),
            pytest.param("sig_gsm_ok", "gsm_ok", id="gsm"),
        ],
    )
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("1", True, id="string-one"),
            pytest.param(1, True, id="int-one"),
            pytest.param("0", False, id="string-zero"),
            pytest.param(0, False, id="int-zero"),
        ],
    )
    def test_ok_flags(self, key: str, attribute: str, raw: Any, expected: bool) -> None:
        assert getattr(parse_panel_status(body(**{key: raw})), attribute) is expected

    @pytest.mark.parametrize(
        ("key", "attribute"),
        [
            pytest.param("battery_ok", "battery_ok", id="battery"),
            pytest.param("tamper_ok", "tamper_ok", id="tamper"),
            pytest.param("interference_ok", "interference_ok", id="interference"),
            pytest.param("ac_activation_ok", "ac_ok", id="ac"),
            pytest.param("sig_gsm_ok", "gsm_ok", id="gsm"),
        ],
    )
    def test_missing_flag_is_none(self, key: str, attribute: str) -> None:
        payload = body()
        del payload["updates"][key]
        assert getattr(parse_panel_status(payload), attribute) is None

    @pytest.mark.parametrize(
        ("rssi", "expected", "reachable"),
        [
            pytest.param("1", 1, True, id="string"),
            pytest.param(6, 6, True, id="int"),
            pytest.param("9", 9, True, id="max"),
            pytest.param("0", 0, False, id="zero-is-unreachable"),
            pytest.param(0, 0, False, id="int-zero"),
        ],
    )
    def test_rssi_and_reachable(
        self, rssi: Any, expected: int, reachable: bool
    ) -> None:
        status = parse_panel_status(body(rssi=rssi))
        assert (status.rssi, status.reachable) == (expected, reachable)


class TestMalformed:
    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param({}, id="empty-object"),
            pytest.param({"updates": "x", "forms": 5}, id="wrong-container-types"),
            pytest.param({"updates": None, "forms": None}, id="nulls"),
            pytest.param(body(mode_a1="abc", mode_a2=None), id="garbage-modes"),
            pytest.param(body(rssi="abc", dc_ex="x"), id="garbage-numbers"),
            pytest.param(body(mode_a1="99"), id="mode-out-of-range"),
        ],
    )
    def test_never_raises_and_returns_a_panel_status(self, payload: Any) -> None:
        assert isinstance(parse_panel_status(payload), PanelStatus)

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param(None, id="none"),
            pytest.param([], id="list"),
            pytest.param("text", id="string"),
            pytest.param(7, id="int"),
        ],
    )
    def test_non_object_bodies_do_not_raise(self, payload: Any) -> None:
        assert isinstance(parse_panel_status(payload), PanelStatus)


class TestModeFromTokenOnly:
    @pytest.mark.parametrize(
        ("form_mode", "expected"),
        [
            pytest.param(None, 3, id="form-missing"),
            pytest.param("abc", 3, id="form-garbage"),
        ],
    )
    def test_token_used_when_form_mode_is_unusable(
        self, form_mode: Any, expected: int
    ) -> None:
        payload = body(mode_a1=form_mode)
        payload["updates"]["mode_a1"] = "{AREA_MODE_3}"
        assert parse_panel_status(payload).mode_a1 == expected

    @pytest.mark.parametrize(
        "mode", [pytest.param(True, id="bool"), pytest.param("9", id="out-of-range")]
    )
    def test_unrepresentable_mode_is_not_an_exception(self, mode: Any) -> None:
        assert parse_panel_status(body(mode_a1=mode)).areas[0].mode in set(ArmMode)
