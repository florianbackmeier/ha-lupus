"""Command builders (API reference §6): pure, validated, raw form values."""

from __future__ import annotations

import copy
import dataclasses
import json
import re
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import lupus
from lupus import commands, parsers
from lupus.client import clean_json_text
from lupus.commands import Command, LockAction, ShutterAction
from lupus.models import ArmMode

FIXTURE = (
    Path(lupus.__file__).parent
    / "testing/fixtures/XT2_0.0.3.5L/deviceEditGet__dev-1.txt"
)
DEV = "dev-7"


def junk(value: object) -> Any:
    return value


def items(cmd: Command) -> list[tuple[str, str | int]]:
    return list(cmd.form.items())


def real_ssform() -> dict[str, Any]:
    body = json.loads(clean_json_text(FIXTURE.read_text()))
    return dict(parsers.parse_edit_form(body))


class TestExactRequests:
    @pytest.mark.parametrize(
        ("area", "mode", "form"),
        [
            pytest.param(1, ArmMode.ARMED, [("area", 1), ("mode", 1)], id="a1-armed"),
            pytest.param(2, ArmMode.DISARMED, [("area", 2), ("mode", 0)], id="a2-off"),
            pytest.param(1, ArmMode.HOME3, [("area", 1), ("mode", 4)], id="a1-home3"),
        ],
    )
    def test_set_mode(
        self, area: int, mode: ArmMode, form: list[tuple[str, int]]
    ) -> None:
        cmd = commands.set_mode(area, mode)
        assert cmd.endpoint == "/action/panelCondPost"
        assert items(cmd) == form

    @pytest.mark.parametrize(
        ("args", "exec_value"),
        [
            pytest.param((1, 5, True), "a=1&z=5&sw=on&pd=", id="on"),
            pytest.param((1, 5, False), "a=1&z=5&sw=off&pd=", id="off"),
            pytest.param((1, 5, True, 600), "a=1&z=5&sw=on&pd=:600", id="on-auto-off"),
            pytest.param((2, 0, True, 0), "a=2&z=0&sw=on&pd=", id="zero-auto-off"),
            pytest.param((2, 500, True, None), "a=2&z=500&sw=on&pd=", id="max-zone"),
            pytest.param((1, 5, False, 86400), "a=1&z=5&sw=off&pd=:86400", id="max-pd"),
        ],
    )
    def test_switch(self, args: tuple[Any, ...], exec_value: str) -> None:
        cmd = commands.switch(*args)
        assert cmd.endpoint == "/action/haExecutePost"
        assert items(cmd) == [("exec", exec_value)]

    @pytest.mark.parametrize(
        ("action", "token"),
        [
            pytest.param(ShutterAction.UP, "on", id="up"),
            pytest.param(ShutterAction.DOWN, "off", id="down"),
            pytest.param(ShutterAction.STOP, "stop", id="stop"),
        ],
    )
    def test_shutter(self, action: ShutterAction, token: str) -> None:
        cmd = commands.shutter(1, 5, action)
        assert cmd.endpoint == "/action/haExecutePost"
        assert items(cmd) == [("exec", f"a=1&z=5&shutter={token}")]

    @pytest.mark.parametrize(
        ("args", "hue", "sat", "pd"),
        [
            pytest.param((1, 5, 0, 0), 0, 0, "", id="zero"),
            pytest.param((1, 5, 360, 100), 254, 254, "", id="max"),
            pytest.param((2, 9, 120, 50, 600), 84, 127, ":600", id="auto-off"),
            pytest.param((1, 5, 200, 33, 0), 141, 83, "", id="zero-auto-off"),
            pytest.param((1, 5, 120, 33), 84, 83, "", id="floor-both"),
            pytest.param((1, 5, 1, 1), 0, 2, "", id="floor-one"),
            pytest.param((1, 5, 359, 99), 253, 251, "", id="floor-near-max"),
        ],
    )
    def test_hue_color(
        self, args: tuple[Any, ...], hue: int, sat: int, pd: str
    ) -> None:
        cmd = commands.hue_color(*args)
        a, z = args[:2]
        assert cmd.endpoint == "/action/haExecutePost"
        assert items(cmd) == [
            ("exec", f"a={a}&z={z}&dimmer=on&hue={hue},{sat},-1,-1,-1&pd={pd}")
        ]

    @pytest.mark.parametrize(
        ("args", "ctemp", "pd"),
        [
            pytest.param((1, 5, 2200), 500, "", id="warm"),
            pytest.param((1, 5, 6500), 169, "", id="cold"),
            pytest.param((2, 3, 4000, 600), 361, ":600", id="auto-off"),
            pytest.param((1, 5, 3000), 438, "", id="3000"),
            pytest.param((1, 5, 5000), 284, "", id="5000"),
            pytest.param((1, 5, 6000), 207, "", id="6000"),
            pytest.param((1, 5, 2201), 499, "", id="floor-above-warm"),
            pytest.param((1, 5, 6499), 169, "", id="floor-below-cold"),
        ],
    )
    def test_color_temp(self, args: tuple[Any, ...], ctemp: int, pd: str) -> None:
        cmd = commands.color_temp(*args)
        assert cmd.endpoint == "/action/haExecutePost"
        assert items(cmd) == [
            (
                "exec",
                f"a={args[0]}&z={args[1]}&dimmer=on&hue=-1,-1,{ctemp},-1,-1&pd={pd}",
            )
        ]

    @pytest.mark.parametrize("level", [0, 1, 50, 100])
    def test_set_level(self, level: int) -> None:
        cmd = commands.set_level(DEV, level)
        assert cmd.endpoint == "/action/deviceSwitchDimmerPost"
        assert items(cmd) == [("id", DEV), ("level", level)]

    @pytest.mark.parametrize(
        ("args", "form"),
        [
            pytest.param(
                (1.0, 2.0, 500),
                [("on_time", 10), ("off_time", 20), ("turn_time", 500)],
                id="plain",
            ),
            pytest.param(
                (0, 240, 0),
                [("on_time", 0), ("off_time", 2400), ("turn_time", 0)],
                id="bounds",
            ),
            pytest.param(
                (12.3, 0.4, 65535),
                [("on_time", 123), ("off_time", 4), ("turn_time", 65535)],
                id="tenths",
            ),
        ],
    )
    def test_set_shutter_times(
        self, args: tuple[Any, ...], form: list[tuple[str, int]]
    ) -> None:
        cmd = commands.set_shutter_times(DEV, *args)
        assert cmd.endpoint == "/action/deviceEditShutterPost"
        assert items(cmd) == [("id", DEV), *form]

    @pytest.mark.parametrize(
        ("celsius", "raw"),
        [
            pytest.param(21.0, 2100, id="whole"),
            pytest.param(21.3, 2150, id="rounds-to-half-up"),
            pytest.param(21.2, 2100, id="rounds-to-half-down"),
            pytest.param(20.25, 2050, id="half-step-rounds-up"),
            pytest.param(5.0, 500, id="min"),
            pytest.param(30.0, 3000, id="max"),
        ],
    )
    def test_thermostat_setpoint(self, celsius: float, raw: int) -> None:
        cmd = commands.thermostat_setpoint(DEV, celsius)
        assert cmd.endpoint == "/action/deviceEditThermoPost"
        assert items(cmd) == [
            ("id", DEV),
            ("act", "t_setpoint"),
            ("thermo_setpoint", raw),
        ]

    @pytest.mark.parametrize(("on", "raw"), [(True, 4), (False, 0)])
    def test_thermostat_mode(self, on: bool, raw: int) -> None:
        cmd = commands.thermostat_mode(DEV, on)
        assert cmd.endpoint == "/action/deviceEditThermoPost"
        assert items(cmd) == [("id", DEV), ("act", "t_mode"), ("thermo_mode", raw)]

    @pytest.mark.parametrize(("auto", "raw"), [(True, 1), (False, 0)])
    def test_thermostat_schedule(self, auto: bool, raw: int) -> None:
        cmd = commands.thermostat_schedule(DEV, auto)
        assert cmd.endpoint == "/action/deviceEditThermoPost"
        assert items(cmd) == [
            ("id", DEV),
            ("act", "t_schd_setting"),
            ("thermo_schd_setting", raw),
        ]

    @pytest.mark.parametrize(
        ("celsius", "raw"),
        [(-2.5, -25), (0.0, 0), (1.5, 15), (2.5, 25), (-1.0, -10)],
    )
    def test_thermostat_offset(self, celsius: float, raw: int) -> None:
        cmd = commands.thermostat_offset(DEV, celsius)
        assert cmd.endpoint == "/action/deviceEditThermoPost"
        assert items(cmd) == [("id", DEV), ("act", "t_offset"), ("thermo_offset", raw)]

    @pytest.mark.parametrize("factor", [1, 1000, 1_000_000])
    def test_set_meter_factor(self, factor: int) -> None:
        cmd = commands.set_meter_factor(DEV, factor)
        assert cmd.endpoint == "/action/deviceEditMeterPost"
        assert items(cmd) == [("id", DEV), ("factor", factor)]

    @pytest.mark.parametrize("mode", [1, 42, 99])
    def test_ir_command(self, mode: int) -> None:
        cmd = commands.ir_command(DEV, mode)
        assert cmd.endpoint == "/action/deviceDoUPICPost"
        assert items(cmd) == [("id", DEV), ("mode", mode)]

    def test_ir_led_query(self) -> None:
        cmd = commands.ir_led_query(DEV)
        assert cmd.endpoint == "/action/deviceDoUPICPost"
        assert items(cmd) == [("id", DEV), ("led", "query")]

    @pytest.mark.parametrize(
        ("action", "raw"),
        [(LockAction.UNLOCK, 1), (LockAction.LOCK, 2), (LockAction.OPEN, 3)],
    )
    def test_lock(self, action: LockAction, raw: int) -> None:
        cmd = commands.lock(DEV, action)
        assert cmd.endpoint == "/action/nukiCmd"
        assert items(cmd) == [("id", DEV), ("action", raw)]

    @pytest.mark.parametrize(
        ("number", "text"),
        [
            pytest.param("+4915112345678", "Alarm!", id="plus"),
            pytest.param("123", "x", id="min-lengths"),
            pytest.param("0" * 20, "a" * 500, id="max-lengths"),
            pytest.param(
                "0301234", "line1\nline2 & more = 100%", id="newline-and-specials"
            ),
        ],
    )
    def test_sms(self, number: str, text: str) -> None:
        sim = commands.send_sms(number, text)
        assert sim.endpoint == "/action/sendSMSPost"
        assert items(sim) == [("phone", number), ("smstext", text)]
        gw = commands.send_sms_gateway(number, text)
        assert gw.endpoint == "/action/smsgwTestPost"
        assert items(gw) == [("to", number), ("message", text)]

    @pytest.mark.parametrize(
        "device_id",
        [
            pytest.param("a&b=c:d", id="url-special-chars-are-legal"),
            pytest.param("x" * 64, id="max-length"),
            pytest.param("ü id", id="unicode"),
        ],
    )
    def test_device_id_legal(self, device_id: str) -> None:
        assert commands.set_level(device_id, 5).form["id"] == device_id


class TestInvalidValues:
    @pytest.mark.parametrize(
        "call",
        [
            pytest.param(lambda: commands.set_mode(0, ArmMode.ARMED), id="mode-area-0"),
            pytest.param(lambda: commands.set_mode(3, ArmMode.ARMED), id="mode-area-3"),
            pytest.param(lambda: commands.switch(0, 5, True), id="switch-area-0"),
            pytest.param(lambda: commands.switch(3, 5, True), id="switch-area-3"),
            pytest.param(lambda: commands.switch(1, -1, True), id="switch-zone-neg"),
            pytest.param(lambda: commands.switch(1, 501, True), id="switch-zone-501"),
            pytest.param(lambda: commands.switch(1, 5, True, -1), id="switch-pd-neg"),
            pytest.param(
                lambda: commands.switch(1, 5, True, 86401), id="switch-pd-max+1"
            ),
            pytest.param(
                lambda: commands.shutter(1, 501, ShutterAction.UP), id="shutter-zone"
            ),
            pytest.param(
                lambda: commands.shutter(0, 5, ShutterAction.UP), id="shutter-area"
            ),
            pytest.param(lambda: commands.hue_color(1, 5, -1, 0), id="hue-deg-neg"),
            pytest.param(lambda: commands.hue_color(1, 5, 361, 0), id="hue-deg-361"),
            pytest.param(lambda: commands.hue_color(1, 5, 0, -1), id="hue-sat-neg"),
            pytest.param(lambda: commands.hue_color(1, 5, 0, 101), id="hue-sat-101"),
            pytest.param(lambda: commands.hue_color(1, 5, 0, 0, 86401), id="hue-pd"),
            pytest.param(lambda: commands.color_temp(1, 5, 2199), id="ct-low"),
            pytest.param(lambda: commands.color_temp(1, 5, 6501), id="ct-high"),
            pytest.param(lambda: commands.color_temp(1, 5, 4000, -5), id="ct-pd"),
            pytest.param(lambda: commands.set_level(DEV, -1), id="level-neg"),
            pytest.param(lambda: commands.set_level(DEV, 101), id="level-101"),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, -0.1, 1, 0), id="on-neg"
            ),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, 240.1, 1, 0), id="on-high"
            ),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, 1, 240.1, 0), id="off-high"
            ),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, 1, 1, -1), id="turn-neg"
            ),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, 1, 1, 65536), id="turn-high"
            ),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, float("nan"), 1, 0), id="on-nan"
            ),
            pytest.param(lambda: commands.thermostat_setpoint(DEV, 4.9), id="sp-low"),
            pytest.param(lambda: commands.thermostat_setpoint(DEV, 30.1), id="sp-high"),
            pytest.param(
                lambda: commands.thermostat_setpoint(DEV, float("nan")), id="sp-nan"
            ),
            pytest.param(
                lambda: commands.thermostat_setpoint(DEV, float("inf")), id="sp-inf"
            ),
            pytest.param(lambda: commands.thermostat_offset(DEV, -2.6), id="off-low"),
            pytest.param(lambda: commands.thermostat_offset(DEV, 2.6), id="off-high"),
            pytest.param(lambda: commands.set_meter_factor(DEV, 0), id="factor-0"),
            pytest.param(
                lambda: commands.set_meter_factor(DEV, 1_000_001), id="factor-high"
            ),
            pytest.param(lambda: commands.ir_command(DEV, 0), id="ir-0"),
            pytest.param(lambda: commands.ir_command(DEV, 100), id="ir-100"),
            pytest.param(lambda: commands.send_sms("12", "x"), id="sms-short-number"),
            pytest.param(
                lambda: commands.send_sms("1" * 21, "x"), id="sms-long-number"
            ),
            pytest.param(lambda: commands.send_sms("+", "x"), id="sms-plus-only"),
            pytest.param(lambda: commands.send_sms("12a45", "x"), id="sms-letters"),
            pytest.param(lambda: commands.send_sms("++123", "x"), id="sms-double-plus"),
            pytest.param(lambda: commands.send_sms("123 456", "x"), id="sms-space"),
            pytest.param(lambda: commands.send_sms("123", ""), id="sms-empty-text"),
            pytest.param(
                lambda: commands.send_sms("123", "a" * 501), id="sms-long-text"
            ),
            pytest.param(lambda: commands.send_sms("123", "a\x00b"), id="sms-nul"),
            pytest.param(lambda: commands.send_sms("123", "a\rb"), id="sms-cr"),
            pytest.param(lambda: commands.send_sms("123", "a\x1bb"), id="sms-esc"),
            pytest.param(
                lambda: commands.send_sms_gateway("12", "x"), id="gw-short-number"
            ),
            pytest.param(
                lambda: commands.send_sms_gateway("123", ""), id="gw-empty-text"
            ),
            pytest.param(
                lambda: commands.send_sms_gateway("123", "a\x00"), id="gw-nul"
            ),
            pytest.param(lambda: commands.set_level("", 5), id="id-empty"),
            pytest.param(lambda: commands.set_level("x" * 65, 5), id="id-long"),
            pytest.param(lambda: commands.set_level("a\nb", 5), id="id-newline"),
            pytest.param(lambda: commands.set_level("a\x00b", 5), id="id-nul"),
            pytest.param(lambda: commands.set_level("a\tb", 5), id="id-tab"),
            pytest.param(
                lambda: commands.lock("", LockAction.LOCK), id="lock-id-empty"
            ),
            pytest.param(lambda: commands.ir_led_query("a\rb"), id="ir-id-cr"),
            pytest.param(
                lambda: commands.thermostat_mode("", True), id="thermo-id-empty"
            ),
        ],
    )
    def test_value_errors(self, call: Any) -> None:
        with pytest.raises(ValueError, match=r"\S"):
            call()

    @pytest.mark.parametrize(
        "call",
        [
            pytest.param(lambda: commands.switch(True, 5, True), id="area-bool"),
            pytest.param(lambda: commands.switch(1, True, True), id="zone-bool"),
            pytest.param(lambda: commands.switch(1, 5, True, True), id="pd-bool"),
            pytest.param(lambda: commands.switch(junk("1"), 5, True), id="area-str"),
            pytest.param(lambda: commands.switch(junk(1.0), 5, True), id="area-float"),
            pytest.param(lambda: commands.switch(1, 5, junk(1)), id="on-int"),
            pytest.param(lambda: commands.set_level(DEV, True), id="level-bool"),
            pytest.param(lambda: commands.set_level(DEV, junk(5.0)), id="level-float"),
            pytest.param(lambda: commands.set_level(junk(5), 5), id="id-int"),
            pytest.param(lambda: commands.set_level(junk(None), 5), id="id-none"),
            pytest.param(lambda: commands.set_mode(1, junk(1)), id="mode-int"),
            pytest.param(lambda: commands.shutter(1, 5, junk("up")), id="shutter-str"),
            pytest.param(lambda: commands.lock(DEV, junk(1)), id="lock-int"),
            pytest.param(
                lambda: commands.hue_color(1, 5, junk(1.5), 0), id="hue-float"
            ),
            pytest.param(lambda: commands.color_temp(1, 5, True), id="ct-bool"),
            pytest.param(
                lambda: commands.set_meter_factor(DEV, True), id="factor-bool"
            ),
            pytest.param(lambda: commands.ir_command(DEV, True), id="ir-bool"),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, 1, 1, True), id="turn-bool"
            ),
            pytest.param(
                lambda: commands.set_shutter_times(DEV, junk("1"), 1, 0), id="on-str"
            ),
            pytest.param(
                lambda: commands.thermostat_setpoint(DEV, junk("21")), id="sp-str"
            ),
            pytest.param(
                lambda: commands.thermostat_mode(DEV, junk(1)), id="tmode-int"
            ),
            pytest.param(
                lambda: commands.send_sms(junk(123), "x"), id="sms-number-int"
            ),
            pytest.param(
                lambda: commands.send_sms("123", junk(None)), id="sms-text-none"
            ),
        ],
    )
    def test_type_errors(self, call: Any) -> None:
        with pytest.raises(TypeError):
            call()


class TestCommandValue:
    def test_form_is_read_only(self) -> None:
        cmd = commands.set_level(DEV, 5)
        with pytest.raises(TypeError):
            junk(cmd.form)["level"] = 6
        with pytest.raises(TypeError):
            del junk(cmd.form)["level"]
        assert items(cmd) == [("id", DEV), ("level", 5)]

    def test_form_is_detached_from_the_source_mapping(self) -> None:
        source: dict[str, str | int] = {"a": 1}
        cmd = Command("/action/x", source)
        source["a"] = 2
        source["b"] = 3
        assert items(cmd) == [("a", 1)]

    def test_frozen(self) -> None:
        cmd = commands.set_level(DEV, 5)
        with pytest.raises(dataclasses.FrozenInstanceError):
            junk(cmd).endpoint = "/action/other"

    def test_equality_by_value(self) -> None:
        assert commands.set_level(DEV, 5) == commands.set_level(DEV, 5)
        assert commands.set_level(DEV, 5) != commands.set_level(DEV, 6)

    def test_hashable_by_value(self) -> None:
        a, b = commands.switch(1, 5, True), commands.switch(1, 5, True)
        assert hash(a) == hash(b)
        assert len({a, b, commands.switch(1, 5, False)}) == 2

    def test_slots(self) -> None:
        assert not hasattr(commands.set_level(DEV, 5), "__dict__")

    def test_enums(self) -> None:
        assert [a.value for a in ShutterAction] == ["up", "down", "stop"]
        assert [a.value for a in LockAction] == ["unlock", "lock", "open"]


AREA = st.integers(1, 2)
ZONE = st.integers(0, 500)
PD = st.one_of(st.none(), st.integers(0, 86400))
NUM = r"(?:0|[1-9][0-9]*)"
SWITCH_RE = re.compile(rf"a=[12]&z={NUM}&sw=(?:on|off)&pd=(?::{NUM})?")
SHUTTER_RE = re.compile(rf"a=[12]&z={NUM}&shutter=(?:on|off|stop)")
HUE_RE = re.compile(
    rf"a=[12]&z={NUM}&dimmer=on&hue={NUM},{NUM},-1,-1,-1&pd=(?::{NUM})?"
)
CT_RE = re.compile(rf"a=[12]&z={NUM}&dimmer=on&hue=-1,-1,{NUM},-1,-1&pd=(?::{NUM})?")


def exec_of(cmd: Command) -> str:
    assert cmd.endpoint == "/action/haExecutePost"
    assert list(cmd.form) == ["exec"]
    value = cmd.form["exec"]
    assert isinstance(value, str)
    return value


def assert_clean(value: str, ampersands: int, equals: int) -> None:
    assert "%" not in value
    assert "\n" not in value
    assert "\r" not in value
    assert value.count("&") == ampersands
    assert value.count("=") == equals


class TestExecShapeProperties:
    @given(AREA, ZONE, st.booleans(), PD)
    def test_switch(self, area: int, zone: int, on: bool, pd: int | None) -> None:
        value = exec_of(commands.switch(area, zone, on, pd))
        assert SWITCH_RE.fullmatch(value)
        assert_clean(value, 3, 4)

    @given(AREA, ZONE, st.sampled_from(ShutterAction))
    def test_shutter(self, area: int, zone: int, action: ShutterAction) -> None:
        value = exec_of(commands.shutter(area, zone, action))
        assert SHUTTER_RE.fullmatch(value)
        assert_clean(value, 2, 3)

    @given(AREA, ZONE, st.integers(0, 360), st.integers(0, 100), PD)
    def test_hue_color(
        self, area: int, zone: int, deg: int, pct: int, pd: int | None
    ) -> None:
        value = exec_of(commands.hue_color(area, zone, deg, pct, pd))
        assert HUE_RE.fullmatch(value)
        assert_clean(value, 4, 5)

    @given(AREA, ZONE, st.integers(2200, 6500), PD)
    def test_color_temp(
        self, area: int, zone: int, kelvin: int, pd: int | None
    ) -> None:
        value = exec_of(commands.color_temp(area, zone, kelvin, pd))
        assert CT_RE.fullmatch(value)
        assert_clean(value, 4, 5)

    @given(AREA, ZONE, st.integers(0, 360), st.integers(0, 100))
    def test_hue_values_are_floored(
        self, area: int, zone: int, deg: int, pct: int
    ) -> None:
        value = exec_of(commands.hue_color(area, zone, deg, pct))
        expected = f"{254 * deg // 360},{254 * pct // 100},-1,-1,-1"
        assert f"hue={expected}&" in value

    @given(st.integers(2200, 6500))
    def test_ctemp_is_floored(self, kelvin: int) -> None:
        ceil_div = -(-331 * (kelvin - 2200) // 4300)
        value = exec_of(commands.color_temp(1, 1, kelvin))
        assert f"hue=-1,-1,{500 - ceil_div},-1,-1&" in value


NOT_INT = st.one_of(
    st.text(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.booleans(),
    st.none(),
    st.binary(),
    st.lists(st.integers()),
)


def bad_int(low: int, high: int) -> st.SearchStrategy[Any]:
    return st.one_of(
        NOT_INT,
        st.integers(max_value=low - 1),
        st.integers(min_value=high + 1),
    )


BAD = (ValueError, TypeError)


class TestHostileInputsNeverBuild:
    @given(bad_int(1, 2))
    def test_area(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.switch(value, 1, True)
        with pytest.raises(BAD):
            commands.shutter(value, 1, ShutterAction.UP)
        with pytest.raises(BAD):
            commands.hue_color(value, 1, 0, 0)
        with pytest.raises(BAD):
            commands.color_temp(value, 1, 3000)

    @given(bad_int(0, 500))
    def test_zone(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.switch(1, value, True)
        with pytest.raises(BAD):
            commands.shutter(1, value, ShutterAction.DOWN)
        with pytest.raises(BAD):
            commands.hue_color(1, value, 0, 0)
        with pytest.raises(BAD):
            commands.color_temp(1, value, 3000)

    @given(bad_int(0, 86400).filter(lambda v: v is not None))
    def test_auto_off(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.switch(1, 1, True, value)
        with pytest.raises(BAD):
            commands.hue_color(1, 1, 0, 0, value)
        with pytest.raises(BAD):
            commands.color_temp(1, 1, 3000, value)

    @given(bad_int(0, 360))
    def test_hue_degrees(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.hue_color(1, 1, value, 0)

    @given(bad_int(0, 100))
    def test_saturation(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.hue_color(1, 1, 0, value)

    @given(bad_int(2200, 6500))
    def test_kelvin(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.color_temp(1, 1, value)

    @given(bad_int(0, 100))
    def test_level(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.set_level(DEV, value)

    @given(st.one_of(NOT_INT.filter(lambda v: not isinstance(v, bool)), st.integers()))
    def test_switch_on_flag(self, value: Any) -> None:
        with pytest.raises(BAD):
            commands.switch(1, 1, value)

    @given(
        st.text(max_size=30).filter(
            lambda t: (
                not t
                or any(ord(c) < 32 or ord(c) == 127 or 0x80 <= ord(c) < 0xA0 for c in t)
            )
        )
    )
    def test_invalid_device_id_text(self, device_id: str) -> None:
        with pytest.raises(ValueError, match=r"\S"):
            commands.set_level(device_id, 1)

    @given(
        st.text(
            st.characters(min_codepoint=0x20, max_codepoint=0x7E),
            min_size=1,
            max_size=64,
        )
    )
    def test_printable_device_id_is_passed_raw(self, device_id: str) -> None:
        assert commands.set_level(device_id, 1).form["id"] == device_id


def synthetic() -> dict[str, Any]:
    return {
        "id": "dev-9",
        "sarea": 1,
        "szone": 7,
        "sname": "Door",
        "scond_bypass": 0,
        "bypass_tamper": 1,
        "send_notify": "",
        "always_off": False,
        "shutter_turn": 0,
        "sresp_panic": 10,
        "sresp_fire": 12,
        "sresp_medical": 7,
        "sresp_emergency": 11,
        "sresp_button_1": 0,
        "schar_latch_rpt": 1,
        "extra": 0,
    }


class TestDeviceEditForm:
    def test_no_changes_keeps_every_field_including_falsy(self) -> None:
        ssform = synthetic()
        cmd = commands.build_device_edit_form(ssform, {})
        assert cmd.endpoint == "/action/deviceEditPost"
        assert dict(cmd.form) == {
            k: (int(v) if isinstance(v, bool) else v) for k, v in ssform.items()
        }

    def test_key_order_follows_the_ssform(self) -> None:
        cmd = commands.build_device_edit_form(synthetic(), {"name": "X"})
        assert list(cmd.form) == list(synthetic())

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            pytest.param({"name": "Front"}, {"sname": "Front"}, id="name"),
            pytest.param({"bypass": 1}, {"scond_bypass": 1}, id="bypass"),
            pytest.param({"sresp_button_123": 3}, {"sresp_panic": 3}, id="panic"),
            pytest.param({"sresp_button_456": 4}, {"sresp_fire": 4}, id="fire"),
            pytest.param({"sresp_button_789": 5}, {"sresp_medical": 5}, id="medical"),
            pytest.param(
                {"bypass_tamper": 0}, {"bypass_tamper": 0}, id="to-falsy-kept"
            ),
            pytest.param({"send_notify": "abc"}, {"send_notify": "abc"}, id="str-1to1"),
            pytest.param({"schar_latch_rpt": 0}, {"schar_latch_rpt": 0}, id="latch"),
            pytest.param({"shutter_turn": 1}, {"shutter_turn": 1}, id="shutter-turn"),
            pytest.param(
                {"sresp_emergency": 2}, {"sresp_emergency": 2}, id="emergency"
            ),
            pytest.param({"sresp_button_1": 9}, {"sresp_button_1": 9}, id="button1"),
            pytest.param({"always_off": True}, {"always_off": 1}, id="bool-to-01"),
            pytest.param({"always_off": 1}, {"always_off": 1}, id="bool-from-int"),
            pytest.param({"bypass": "1"}, {"scond_bypass": 1}, id="int-from-digit-str"),
            pytest.param({"bypass": True}, {"scond_bypass": 1}, id="int-from-bool"),
            pytest.param({"bypass": False}, {"scond_bypass": 0}, id="int-from-false"),
            pytest.param(
                {"name": "Door", "bypass": 1},
                {"sname": "Door", "scond_bypass": 1},
                id="two",
            ),
        ],
    )
    def test_changes(self, changes: dict[str, Any], expected: dict[str, Any]) -> None:
        base = synthetic()
        cmd = commands.build_device_edit_form(base, changes)
        want = {k: (int(v) if isinstance(v, bool) else v) for k, v in base.items()}
        want.update(expected)
        assert dict(cmd.form) == want
        assert all(
            isinstance(v, (int, str)) and not isinstance(v, bool)
            for v in cmd.form.values()
        )

    @pytest.mark.parametrize(
        "changes",
        [
            pytest.param({"nope": 1}, id="unknown-key"),
            pytest.param({"id": "other"}, id="id"),
            pytest.param({"sid": "x"}, id="sid"),
            pytest.param({"sname": "x"}, id="raw-name-not-an-alias"),
            pytest.param({"scond_bypass": 1}, id="raw-sname-key"),
            pytest.param({"bypass": "abc"}, id="int-from-garbage"),
            pytest.param({"bypass": 1.5}, id="int-from-float"),
            pytest.param({"bypass": None}, id="int-from-none"),
            pytest.param({"name": 5}, id="str-from-int"),
            pytest.param({"name": None}, id="str-from-none"),
            pytest.param({"always_off": 2}, id="bool-from-2"),
            pytest.param({"name": "ok", "nope": 1}, id="partly-unknown"),
        ],
    )
    def test_rejected_changes(self, changes: dict[str, Any]) -> None:
        with pytest.raises(ValueError, match=r"\S"):
            commands.build_device_edit_form(synthetic(), changes)

    def test_key_missing_from_ssform_is_unknown(self) -> None:
        ssform = synthetic()
        del ssform["sresp_fire"]
        with pytest.raises(ValueError, match=r"\S"):
            commands.build_device_edit_form(ssform, {"sresp_button_456": 1})

    def test_does_not_mutate_inputs(self) -> None:
        ssform, changes = synthetic(), {"name": "N", "always_off": True, "bypass": "1"}
        ssform_before, changes_before = copy.deepcopy(ssform), copy.deepcopy(changes)
        cmd = commands.build_device_edit_form(ssform, changes)
        assert ssform == ssform_before
        assert changes == changes_before
        assert cmd.form is not ssform

    def test_result_is_detached_from_the_ssform(self) -> None:
        ssform = synthetic()
        cmd = commands.build_device_edit_form(ssform, {})
        ssform["sname"] = "mutated afterwards"
        assert cmd.form["sname"] == "Door"

    def test_accepts_any_mapping(self) -> None:
        cmd = commands.build_device_edit_form(MappingProxyType(synthetic()), {})
        assert cmd.form["szone"] == 7

    def test_real_fixture_round_trips_every_key(self) -> None:
        ssform = real_ssform()
        cmd = commands.build_device_edit_form(ssform, {})
        assert cmd.endpoint == "/action/deviceEditPost"
        assert list(cmd.form) == list(ssform)
        assert dict(cmd.form) == ssform
        assert cmd.form["sarea"] == 1
        assert cmd.form["szone"] == 20
        assert cmd.form["id"] == "dev-1"
        assert cmd.form["send_notify"] == ""
        assert cmd.form["scond_bypass"] == 0

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            pytest.param({"name": "Hall"}, {"sname": "Hall"}, id="name"),
            pytest.param({"bypass": 1}, {"scond_bypass": 1}, id="bypass"),
            pytest.param({"sresp_button_123": 4}, {"sresp_panic": 4}, id="panic"),
        ],
    )
    def test_real_fixture_changes(
        self, changes: dict[str, Any], expected: dict[str, Any]
    ) -> None:
        ssform = real_ssform()
        cmd = commands.build_device_edit_form(ssform, changes)
        assert dict(cmd.form) == {**ssform, **expected}

    def test_real_fixture_id_cannot_change(self) -> None:
        with pytest.raises(ValueError, match=r"\S"):
            commands.build_device_edit_form(real_ssform(), {"id": "dev-2"})


def test_command_signature_exports() -> None:
    assert isinstance(commands.set_level(DEV, 1).form, Mapping)
