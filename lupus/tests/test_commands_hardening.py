"""Hardening of the pure builders: repr, ASCII digits, Unicode, huge numbers, ssform checks."""

from __future__ import annotations

from typing import Any

import pytest

from lupus import commands
from lupus.models import ArmMode

DEV = "dev-1"
NUMBER = "+10000000001"
TEXT = "secret-text-xyz"
ARABIC_INDIC = "\u0661\u0662\u0663\u0664"
FULLWIDTH = "\uff11\uff12\uff13\uff14"


class SubInt(int):
    """An int subclass; only the exact type int is accepted."""


def ssform() -> dict[str, Any]:
    return {
        "id": DEV,
        "sarea": 1,
        "szone": 7,
        "sname": "Door",
        "scond_bypass": 0,
        "bypass_tamper": 1,
        "send_notify": "",
        "always_off": 0,
        "shutter_turn": 0,
        "sresp_panic": 10,
        "sresp_fire": 12,
        "sresp_medical": 7,
        "sresp_emergency": 11,
        "sresp_button_1": 0,
        "sresp_button_2": 0,
        "sresp_button_3": 0,
        "sresp_button_4": 0,
        "schar_latch_rpt": 1,
    }


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: commands.send_sms(NUMBER, TEXT), id="sms-sim"),
        pytest.param(lambda: commands.send_sms_gateway(NUMBER, TEXT), id="sms-gateway"),
    ],
)
def test_sms_command_repr_and_str_hide_number_and_text(
    build: Any,
) -> None:
    command = build()
    shown = repr(command) + str(command)
    assert [s in shown for s in (NUMBER, TEXT, "10000000001")] == [False] * 3
    assert command.endpoint in repr(command)


def test_command_repr_shows_endpoint_and_form_keys_only() -> None:
    command = commands.Command(
        "/action/x", {"visible_key": "hunter2value", "other": 424242}
    )
    shown = repr(command) + str(command)
    assert ("/action/x" in shown, "visible_key" in shown, "other" in shown) == (
        True,
        True,
        True,
    )
    assert ("hunter2value" in shown, "424242" in shown) == (False, False)


def test_device_edit_command_repr_hides_the_values() -> None:
    command = commands.build_device_edit_form(ssform(), {"name": "Hidden name"})
    assert "Hidden name" not in repr(command) + str(command)


@pytest.mark.parametrize("number", [ARABIC_INDIC, FULLWIDTH, "+" + ARABIC_INDIC])
@pytest.mark.parametrize("builder", [commands.send_sms, commands.send_sms_gateway])
def test_non_ascii_digits_are_not_a_phone_number(number: str, builder: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        builder(number, "x")


@pytest.mark.parametrize("value", [ARABIC_INDIC, FULLWIDTH])
def test_non_ascii_digit_text_is_not_an_int_change(value: str) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(ssform(), {"bypass": value})


@pytest.mark.parametrize("builder", [commands.send_sms, commands.send_sms_gateway])
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("a\u202eb", id="rtl-override"),
        pytest.param("a\u200bb", id="zero-width-space"),
        pytest.param("a\ufeffb", id="bom"),
        pytest.param("a\u2066b", id="isolate"),
    ],
)
def test_sms_text_rejects_unicode_format_characters(text: str, builder: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        builder(NUMBER, text)


@pytest.mark.parametrize("text", ["Gr\u00fc\u00dfe", "line\none", "\u00fc" * 500])
@pytest.mark.parametrize(
    ("builder", "field"),
    [
        pytest.param(commands.send_sms, "smstext", id="sim"),
        pytest.param(commands.send_sms_gateway, "message", id="gateway"),
    ],
)
def test_sms_text_still_accepts_ordinary_unicode(
    text: str, builder: Any, field: str
) -> None:
    assert builder(NUMBER, text).form[field] == text


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: commands.thermostat_setpoint(DEV, 10**400), id="setpoint"),
        pytest.param(lambda: commands.thermostat_setpoint(DEV, -(10**400)), id="neg"),
        pytest.param(lambda: commands.thermostat_offset(DEV, 10**400), id="offset"),
        pytest.param(
            lambda: commands.set_shutter_times(DEV, 10**400, 1, 1), id="on-seconds"
        ),
        pytest.param(
            lambda: commands.set_shutter_times(DEV, 1, 10**400, 1), id="off-seconds"
        ),
        pytest.param(lambda: commands.thermostat_setpoint(DEV, 1e308), id="huge-float"),
        pytest.param(lambda: commands.thermostat_offset(DEV, 1e308), id="huge-float-2"),
        pytest.param(
            lambda: commands.set_shutter_times(DEV, 1e308, 1, 1), id="huge-float-3"
        ),
        pytest.param(lambda: commands.thermostat_setpoint(DEV, 2.0**1000), id="2-1000"),
    ],
)
def test_huge_numbers_are_a_value_error_not_an_overflow(build: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        build()


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(
            lambda: commands.set_mode(ArmMode.ARMED, ArmMode.ARMED), id="area"
        ),
        pytest.param(lambda: commands.switch(ArmMode.ARMED, 1, True), id="switch-area"),
        pytest.param(lambda: commands.switch(1, ArmMode.ARMED, True), id="switch-zone"),
        pytest.param(lambda: commands.switch(1, 1, True, SubInt(5)), id="auto-off"),
        pytest.param(lambda: commands.set_level(DEV, ArmMode.ARMED), id="level-enum"),
        pytest.param(lambda: commands.set_level(DEV, SubInt(50)), id="level-subint"),
        pytest.param(lambda: commands.color_temp(1, 1, SubInt(3000)), id="kelvin"),
        pytest.param(lambda: commands.hue_color(1, 1, SubInt(10), 10), id="hue"),
        pytest.param(lambda: commands.set_meter_factor(DEV, SubInt(10)), id="factor"),
        pytest.param(lambda: commands.ir_command(DEV, SubInt(2)), id="ir-mode"),
        pytest.param(
            lambda: commands.set_shutter_times(DEV, 1, 1, SubInt(5)), id="turn-time"
        ),
    ],
)
def test_only_the_exact_type_int_is_accepted(build: Any) -> None:
    with pytest.raises(TypeError, match=r"\S"):
        build()


def test_set_mode_still_takes_arm_mode_and_returns_plain_ints() -> None:
    command = commands.set_mode(1, ArmMode.HOME2)
    assert [type(v) for v in command.form.values()] == [int, int]
    assert dict(command.form) == {"area": 1, "mode": 3}


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(None, id="none"),
        pytest.param([1], id="list"),
        pytest.param({"a": 1}, id="dict"),
        pytest.param((1, 2), id="tuple"),
        pytest.param(object(), id="object"),
    ],
)
def test_ssform_values_must_be_scalars(bad: Any) -> None:
    form = ssform()
    form["extra"] = bad
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(form, {})


@pytest.mark.parametrize(
    "key", ["bypass", "bypass_tamper", "always_off", "schar_latch_rpt", "shutter_turn"]
)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(0, 0, id="zero"),
        pytest.param(1, 1, id="one"),
        pytest.param(True, 1, id="true"),
        pytest.param(False, 0, id="false"),
        pytest.param("0", 0, id="str-zero"),
        pytest.param("1", 1, id="str-one"),
    ],
)
def test_flags_accept_only_zero_and_one(key: str, value: Any, expected: int) -> None:
    form = commands.build_device_edit_form(ssform(), {key: value})
    target = {"bypass": "scond_bypass"}.get(key, key)
    assert form.form[target] == expected


@pytest.mark.parametrize(
    "key", ["bypass", "bypass_tamper", "always_off", "schar_latch_rpt", "shutter_turn"]
)
@pytest.mark.parametrize("value", [2, -1, 255, 10**9, "2", "-1", "255"])
def test_flags_reject_other_numbers(key: str, value: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(ssform(), {key: value})


@pytest.mark.parametrize(
    ("key", "target"),
    [
        pytest.param("sresp_button_123", "sresp_panic", id="panic"),
        pytest.param("sresp_button_456", "sresp_fire", id="fire"),
        pytest.param("sresp_button_789", "sresp_medical", id="medical"),
        pytest.param("sresp_emergency", "sresp_emergency", id="emergency"),
        pytest.param("sresp_button_1", "sresp_button_1", id="button-1"),
        pytest.param("sresp_button_4", "sresp_button_4", id="button-4"),
    ],
)
@pytest.mark.parametrize("value", [0, 1, 50, 99, 100, 107, 115, 150, 158, 165])
def test_sresp_values_accept_the_three_documented_ranges(
    key: str, target: str, value: int
) -> None:
    assert commands.build_device_edit_form(ssform(), {key: value}).form[target] == value


@pytest.mark.parametrize(
    "key",
    [
        "sresp_button_123",
        "sresp_button_456",
        "sresp_button_789",
        "sresp_emergency",
        "sresp_button_1",
        "sresp_button_4",
    ],
)
# Numeric text ("100") and bools are coerced to int before the range check, so they
# are judged by their number and are not listed here.
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(-1, id="negative"),
        pytest.param(116, id="gap-start"),
        pytest.param(130, id="gap-middle"),
        pytest.param(149, id="gap-end"),
        pytest.param(166, id="above-scenes"),
        pytest.param(255, id="255"),
        pytest.param(10**9, id="huge"),
        pytest.param("abc", id="non-numeric-text"),
    ],
)
def test_sresp_values_reject_out_of_range(key: str, value: Any) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(ssform(), {key: value})


@pytest.mark.parametrize("value", ["", "abc", "x" * 64, "Gr\u00fc\u00dfe"])
def test_send_notify_accepts_up_to_64_characters(value: str) -> None:
    form = commands.build_device_edit_form(ssform(), {"send_notify": value})
    assert form.form["send_notify"] == value


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("x" * 65, id="65-chars"),
        pytest.param("a\x00b", id="nul"),
        pytest.param("a\nb", id="newline"),
        pytest.param("a\x7fb", id="del"),
        pytest.param("a\x85b", id="c1"),
    ],
)
def test_send_notify_rejects_long_or_control_text(value: str) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(ssform(), {"send_notify": value})


@pytest.mark.parametrize("value", ["A", "Door", "x" * 64, "K\u00fcche", "Front door 2"])
def test_name_accepts_one_to_64_ordinary_characters(value: str) -> None:
    assert (
        commands.build_device_edit_form(ssform(), {"name": value}).form["sname"]
        == value
    )


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("", id="empty"),
        pytest.param("x" * 65, id="65-chars"),
        pytest.param("a\x00b", id="nul"),
        pytest.param("a\nb", id="newline"),
        pytest.param("a\tb", id="tab"),
        pytest.param("a\x7fb", id="del"),
        pytest.param("a\u202eb", id="rtl-override"),
        pytest.param("a\u200bb", id="zero-width-space"),
        pytest.param("\ufeff", id="bom"),
    ],
)
def test_name_rejects_bad_length_control_and_format_characters(value: str) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(ssform(), {"name": value})
