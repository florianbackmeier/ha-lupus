"""Pure command builders for every write (API reference §6).

Each builder validates its arguments and returns the endpoint with a raw form; the client
url-encodes it once. The ``exec`` field is a query string built by concatenation, so it is
assembled only from validated integers and enums, never from free text.

Nothing here talks to a panel.
"""

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from .models import ArmMode
from .parsers import degrees_to_hue, kelvin_to_ctemp, percent_to_saturation

type FormValue = str | int

MAX_AUTO_OFF_SECONDS = 86_400
MAX_DEVICE_ID = 64
MAX_SMS_TEXT = 500
_NUMBER = re.compile(r"\+?\d{3,20}", re.ASCII)
_INT_TEXT = re.compile(r"-?\d{1,18}", re.ASCII)


class ShutterAction(StrEnum):
    """Shutter movement."""

    UP = "up"
    DOWN = "down"
    STOP = "stop"


class LockAction(StrEnum):
    """Nuki lock action."""

    UNLOCK = "unlock"
    LOCK = "lock"
    OPEN = "open"


@dataclass(frozen=True, slots=True, repr=False)
class Command:
    """An endpoint and its form, in the order the panel expects."""

    endpoint: str
    form: Mapping[str, FormValue] = field(hash=False)

    def __post_init__(self) -> None:
        """Keep a read-only copy of the form."""
        object.__setattr__(self, "form", MappingProxyType(dict(self.form)))

    def __repr__(self) -> str:
        """Show the field names only: values can hold phone numbers and SMS text."""
        return f"Command(endpoint={self.endpoint!r}, fields={list(self.form)!r})"

    __str__ = __repr__


def _int(value: object, name: str, low: int, high: int) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an int")
    if not low <= value <= high:
        raise ValueError(f"{name} must be {low}..{high}, got {value}")
    return value


def _number(value: object, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a number")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError(f"{name} must be {low}..{high}") from None
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{name} must be {low}..{high}")
    return number


def _flag(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a bool")
    return value


def _is_control(char: str) -> bool:
    code = ord(char)
    return code < 32 or 127 <= code <= 159


# Control, format, surrogate, private use, unassigned, line and paragraph separators.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


def _is_hidden(char: str) -> bool:
    """Control or invisible format characters (bidi overrides, zero-width, BOM)."""
    return unicodedata.category(char) in _HIDDEN_CATEGORIES


def _device_id(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("device id must be a string")
    if not 1 <= len(value) <= MAX_DEVICE_ID or any(_is_control(c) for c in value):
        raise ValueError(
            "device id must be 1..64 characters without control characters"
        )
    return value


def _round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def _area(area: object) -> int:
    return _int(area, "area", 1, 2)


def _zone(zone: object) -> int:
    return _int(zone, "zone", 0, 500)


def _auto_off(seconds: object) -> str:
    if seconds is None:
        return ""
    value = _int(seconds, "auto_off_seconds", 0, MAX_AUTO_OFF_SECONDS)
    return f":{value}" if value else ""


def _exec(area: object, zone: object, rest: str) -> Command:
    return Command(
        "/action/haExecutePost", {"exec": f"a={_area(area)}&z={_zone(zone)}&{rest}"}
    )


def set_mode(area: int, mode: ArmMode) -> Command:
    """Arm or disarm an area."""
    if not isinstance(mode, ArmMode):
        raise TypeError("mode must be an ArmMode")
    return Command("/action/panelCondPost", {"area": _area(area), "mode": int(mode)})


def switch(
    area: int, zone: int, on: bool, auto_off_seconds: int | None = None
) -> Command:
    """Switch a power switch on or off, optionally with an automatic switch-off."""
    state = "on" if _flag(on, "on") else "off"
    return _exec(area, zone, f"sw={state}&pd={_auto_off(auto_off_seconds)}")


def shutter(area: int, zone: int, action: ShutterAction) -> Command:
    """Move a shutter up, down or stop it."""
    if not isinstance(action, ShutterAction):
        raise TypeError("action must be a ShutterAction")
    token = {
        ShutterAction.UP: "on",
        ShutterAction.DOWN: "off",
        ShutterAction.STOP: "stop",
    }[action]
    return _exec(area, zone, f"shutter={token}")


def hue_color(
    area: int,
    zone: int,
    hue_degrees: int,
    saturation_percent: int,
    auto_off_seconds: int | None = None,
) -> Command:
    """Set a Hue light colour."""
    hue = degrees_to_hue(_int(hue_degrees, "hue_degrees", 0, 360))
    saturation = percent_to_saturation(_int(saturation_percent, "saturation", 0, 100))
    return _exec(
        area,
        zone,
        f"dimmer=on&hue={hue},{saturation},-1,-1,-1&pd={_auto_off(auto_off_seconds)}",
    )


def color_temp(
    area: int, zone: int, kelvin: int, auto_off_seconds: int | None = None
) -> Command:
    """Set a Hue light colour temperature (⚠ VERIFY the formula, see parsers)."""
    ctemp = kelvin_to_ctemp(_int(kelvin, "kelvin", 2200, 6500))
    return _exec(
        area,
        zone,
        f"dimmer=on&hue=-1,-1,{ctemp},-1,-1&pd={_auto_off(auto_off_seconds)}",
    )


def set_level(device_id: str, level: int) -> Command:
    """Set a dimmer or shutter level in percent."""
    return Command(
        "/action/deviceSwitchDimmerPost",
        {"id": _device_id(device_id), "level": _int(level, "level", 0, 100)},
    )


def set_shutter_times(
    device_id: str, on_seconds: float, off_seconds: float, turn_time: int
) -> Command:
    """Set the shutter run times; the panel wants all three values every time."""
    return Command(
        "/action/deviceEditShutterPost",
        {
            "id": _device_id(device_id),
            "on_time": _round_half_up(_number(on_seconds, "on_seconds", 0, 240) * 10),
            "off_time": _round_half_up(
                _number(off_seconds, "off_seconds", 0, 240) * 10
            ),
            # ⚠ VERIFY: unit unknown, posted raw as ioBroker does.
            "turn_time": _int(turn_time, "turn_time", 0, 65535),
        },
    )


def _thermo(device_id: str, act: str, key: str, value: int) -> Command:
    return Command(
        "/action/deviceEditThermoPost",
        {"id": _device_id(device_id), "act": act, key: value},
    )


def thermostat_setpoint(device_id: str, celsius: float) -> Command:
    """Set the target temperature in 0.5 °C steps (range ⚠ VERIFY)."""
    steps = _round_half_up(2 * _number(celsius, "celsius", 5.0, 30.0))
    return _thermo(device_id, "t_setpoint", "thermo_setpoint", 50 * steps)


def thermostat_mode(device_id: str, on: bool) -> Command:
    """Switch the thermostat on (4) or off (0)."""
    return _thermo(device_id, "t_mode", "thermo_mode", 4 if _flag(on, "on") else 0)


def thermostat_schedule(device_id: str, auto: bool) -> Command:
    """Select schedule (1) or manual (0) operation."""
    return _thermo(
        device_id,
        "t_schd_setting",
        "thermo_schd_setting",
        1 if _flag(auto, "auto") else 0,
    )


def thermostat_offset(device_id: str, celsius: float) -> Command:
    """Set the temperature offset in tenths of a degree."""
    tenths = _round_half_up(10 * _number(celsius, "celsius", -2.5, 2.5))
    return _thermo(device_id, "t_offset", "thermo_offset", tenths)


def set_meter_factor(device_id: str, factor: int) -> Command:
    """Set the impulses per kWh of an electric meter."""
    return Command(
        "/action/deviceEditMeterPost",
        {"id": _device_id(device_id), "factor": _int(factor, "factor", 1, 1_000_000)},
    )


def ir_command(device_id: str, mode: int) -> Command:
    """Send a learned IR mode."""
    return Command(
        "/action/deviceDoUPICPost",
        {"id": _device_id(device_id), "mode": _int(mode, "mode", 1, 99)},
    )


def ir_led_query(device_id: str) -> Command:
    """Ask an IR controller for its LED state."""
    return Command(
        "/action/deviceDoUPICPost", {"id": _device_id(device_id), "led": "query"}
    )


def lock(device_id: str, action: LockAction) -> Command:
    """Unlock, lock or open a Nuki."""
    if not isinstance(action, LockAction):
        raise TypeError("action must be a LockAction")
    code = {LockAction.UNLOCK: 1, LockAction.LOCK: 2, LockAction.OPEN: 3}[action]
    return Command("/action/nukiCmd", {"id": _device_id(device_id), "action": code})


def validate_sms_number(number: object) -> str:
    """Return ``number`` if it is digits with an optional leading ``+``."""
    if not isinstance(number, str):
        raise TypeError("number must be a string")
    if not _NUMBER.fullmatch(number):
        raise ValueError("number must be digits with an optional leading +")
    return number


def validate_sms_text(text: object) -> str:
    """Return ``text`` if it is 1..500 characters without hidden characters."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not 1 <= len(text) <= MAX_SMS_TEXT or any(
        _is_hidden(c) and c != "\n" for c in text
    ):
        raise ValueError("text must be 1..500 characters without control characters")
    return text


def _sms(number: object, text: object) -> tuple[str, str]:
    return validate_sms_number(number), validate_sms_text(text)


def send_sms(number: str, text: str) -> Command:
    """Send an SMS through the panel's SIM."""
    number, text = _sms(number, text)
    return Command("/action/sendSMSPost", {"phone": number, "smstext": text})


def send_sms_gateway(number: str, text: str) -> Command:
    """Send an SMS through the configured gateway."""
    number, text = _sms(number, text)
    return Command("/action/smsgwTestPost", {"to": number, "message": text})


_CHANGE_KEYS = {
    "name": "sname",
    "bypass": "scond_bypass",
    "sresp_button_123": "sresp_panic",
    "sresp_button_456": "sresp_fire",
    "sresp_button_789": "sresp_medical",
    **{
        key: key
        for key in (
            "send_notify",
            "bypass_tamper",
            "schar_latch_rpt",
            "always_off",
            "shutter_turn",
            "sresp_emergency",
            "sresp_button_1",
            "sresp_button_2",
            "sresp_button_3",
            "sresp_button_4",
        )
    },
}


_FLAG_KEYS = frozenset(
    {"bypass_tamper", "schar_latch_rpt", "always_off", "shutter_turn", "bypass"}
)
MAX_NAME = 64
MAX_NOTIFY = 64


def _coerce(current: object, value: object, key: str) -> FormValue:
    """Give ``value`` the type of the ssform's current value."""
    if isinstance(current, bool):
        if isinstance(value, bool) or (isinstance(value, int) and value in (0, 1)):
            return int(value)
    elif isinstance(current, int):
        if isinstance(value, int):
            return int(value)
        if isinstance(value, str) and _INT_TEXT.fullmatch(value):
            return int(value)
    elif isinstance(current, str) and isinstance(value, str):
        return value
    raise ValueError(f"{key}: cannot use {type(value).__name__} here")


def _check_setting(key: str, value: FormValue) -> None:
    if key in _FLAG_KEYS:
        if value not in (0, 1):
            raise ValueError(f"{key} must be 0 or 1")
    elif key.startswith("sresp_"):
        # 0..99 are the named responses; 100..115 are sensor events and 150..165 scenes.
        if isinstance(value, str) or not (
            0 <= value <= 99 or 100 <= value <= 115 or 150 <= value <= 165
        ):
            raise ValueError(f"{key} must be 0..99, 100..115 or 150..165")
    elif key == "name":
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_NAME
            or any(_is_hidden(c) for c in value)
        ):
            raise ValueError("name must be 1..64 characters without control characters")
    elif key == "send_notify" and (
        not isinstance(value, str)
        or len(value) > MAX_NOTIFY
        or any(_is_hidden(c) for c in value)
    ):
        raise ValueError("send_notify must be at most 64 characters")


def build_device_edit_form(
    ssform: Mapping[str, Any], changes: Mapping[str, Any]
) -> Command:
    """Merge ``changes`` into the device's current settings form.

    Every field of the current form is sent, also the ones that are 0, false or empty
    (D-24; ioBroker drops them, ⚠ VERIFY). ``changes`` use ioBroker's names and may only
    touch known settings of this device.
    """
    form: dict[str, Any] = dict(ssform)
    for name, current in form.items():
        if not isinstance(current, str | int):
            raise ValueError(f"{name}: settings must be text or numbers")
    for key, value in changes.items():
        target = _CHANGE_KEYS.get(key)
        if target is None or target not in form:
            raise ValueError(f"{key} is not a changeable setting of this device")
        form[target] = _coerce(form[target], value, key)
        _check_setting(key, form[target])
    return Command(
        "/action/deviceEditPost",
        {k: int(v) if isinstance(v, bool) else v for k, v in form.items()},
    )
