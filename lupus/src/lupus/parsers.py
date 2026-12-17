"""Pure parsers for panel responses (API reference §4, §5).

None of these raise on malformed input: the panel is the data source, and a bad value
must not take the whole poll down.
"""

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from .models import (
    ArmMode,
    Camera,
    Device,
    DeviceType,
    LogCategory,
    LogEntry,
    PanelStatus,
)

# Digit runs are bounded and anchored so int() cannot hit Python's digit limit and
# [^{}] keeps the search linear on inputs that repeat "{WEB_MSG_".
_NUM = r"(?<!\d)(\d{1,9})(?!\d)"
_RSSI = re.compile(r"\{WEB_MSG_[^{}]+\}\s*" + _NUM)
_CONTACT = re.compile(r"\{WEB_MSG_(?:DC|DL)_([A-Z0-9_]+)\}")
_DIMMER = re.compile(r"\{WEB_MSG_DIMMER_(ON|OFF)\}")
_AREA_MODE = re.compile(r"\{AREA_MODE_" + _NUM + r"\}")
_LOG_SOURCE = re.compile(r"\{WEB_MSG_DEVICE_AREA_ZONE\}\s+" + _NUM + r"\s+" + _NUM)
_NUMBER = re.compile(r"[-\d.]+")

CTEMP_COLD, CTEMP_WARM = 169, 500
KELVIN_COLD, KELVIN_WARM = 6500, 2200
HUE_MAX = 254
METER_TYPES = frozenset({DeviceType.POWER_SWITCH_METER, DeviceType.ELECTRIC_METER})
SWITCH_TYPES = frozenset(
    {
        DeviceType.POWER_SWITCH,
        DeviceType.POWER_SWITCH_METER,
        DeviceType.POWER_SWITCH_V2,
    }
)
DIMMER_TYPES = frozenset({DeviceType.DIMMER, DeviceType.HUE})


def _token_number(raw: str | None, token: str) -> float | None:
    if not raw:
        return None
    match = re.search(r"\{WEB_MSG_" + token + r"\}\s*(" + _NUMBER.pattern + ")", raw)
    if match is None:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_rssi(raw: str | None) -> int:
    """Signal strength from a ``{WEB_MSG_x}\\t<n>`` token; 0 when there is no number."""
    match = _RSSI.search(raw or "")
    return int(match.group(1)) if match else 0


def parse_contact_status(raw: str | None) -> str | None:
    """The state word of a door contact or lock token, such as ``OPEN``."""
    match = _CONTACT.search(raw or "")
    return match.group(1) if match else None


def parse_dimmer_on(raw: str | None) -> bool | None:
    """On/off from a dimmer token."""
    match = _DIMMER.search(raw or "")
    return None if match is None else match.group(1) == "ON"


def parse_power_w(raw: str | None) -> float | None:
    """Power in W."""
    return _token_number(raw, "PSM_POWER")


def parse_energy_kwh(raw: str | None) -> float | None:
    """Energy in kWh (not the received energy)."""
    return _token_number(raw, "POWER_METER_ENERGY")


def parse_temperature_c(raw: str | None) -> float | None:
    """Temperature in °C."""
    return _token_number(raw, "TS_DEGREE")


def parse_humidity_pct(raw: str | None) -> float | None:
    """Relative humidity, clamped to 0..100."""
    value = _token_number(raw, "RH_HUMIDITY")
    return None if value is None else min(100.0, max(0.0, value))


def parse_light(raw: str | None) -> float | None:
    """Light level; ⚠ VERIFY whether this is a level (0..20) or lux."""
    return _token_number(raw, "LM_LUX")


def parse_wind_angle(raw: str | None) -> float | None:
    """Wind direction in degrees."""
    return _token_number(raw, "WIND_ANGLE")


def parse_wind_strength(raw: str | None) -> float | None:
    """Wind speed in km/h."""
    return _token_number(raw, "WIND_STRENGTH")


def parse_gust_strength(raw: str | None) -> float | None:
    """Gust speed in km/h."""
    return _token_number(raw, "GUST_STRENGTH")


def parse_pressure_mbar(raw: str | None) -> float | None:
    """Air pressure in mbar."""
    return _token_number(raw, "PRESSURE")


def parse_noise_db(raw: str | None) -> float | None:
    """Noise in dB."""
    return _token_number(raw, "NOISE")


def parse_co2_ppm(raw: str | None) -> float | None:
    """CO₂ in ppm."""
    return _token_number(raw, "CO2")


def parse_valve_pct(raw: str | None) -> float | None:
    """Thermostat valve opening in %."""
    return _token_number(raw, "TRV_VALVE")


def parse_setpoint_c(raw: str | None) -> float | None:
    """Thermostat setpoint in °C."""
    return _token_number(raw, "TRV_SETPOINT")


def parse_thermostat_off(raw: str | None) -> bool:
    """The thermostat is off when the off token is present."""
    return "{WEB_MSG_TRV_OFF}" in (raw or "")


def parse_thermostat_auto(raw: str | None) -> bool | None:
    """True in schedule mode, False in manual mode, None when neither token is there."""
    text = raw or ""
    if "{WEB_MSG_TRV_AUTO}" in text:
        return True
    if "{WEB_MSG_TRV_MANUAL}" in text:
        return False
    return None


def _to_int(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return int(raw)
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        try:
            return int(raw.strip())
        except ValueError:
            return None
    return None


def thermo_offset_from_raw(raw: str | int) -> float:
    """Thermostat offset: tenths of a degree, rounded to 0.5 °C."""
    tenths = _to_int(raw) or 0
    return round(tenths * 2 / 10) / 2


def on_off_time_from_raw(raw: str | int) -> float:
    """Shutter run time: tenths of a second to seconds."""
    return (_to_int(raw) or 0) / 10


def hue_to_degrees(raw: int) -> int:
    """Hue 0..254 to degrees (floor, as the ioBroker adapter does)."""
    return 360 * raw // HUE_MAX


def degrees_to_hue(degrees: int) -> int:
    """Degrees to hue 0..254 (floor, as ioBroker)."""
    return HUE_MAX * degrees // 360


def saturation_to_percent(raw: int) -> int:
    """Saturation 0..254 to percent (floor)."""
    return 100 * raw // HUE_MAX


def percent_to_saturation(percent: int) -> int:
    """Percent to saturation 0..254 (floor, as ioBroker)."""
    return HUE_MAX * percent // 100


def ctemp_to_kelvin(ctemp: int) -> int:
    """Colour temperature raw value to kelvin.

    ⚠ VERIFY: this is ioBroker's linear mapping. 169..500 looks like mireds, which
    would need 1e6/ctemp instead. Measure on a real bulb before relying on it.
    """
    span = (KELVIN_COLD - KELVIN_WARM) / (CTEMP_WARM - CTEMP_COLD)
    return round(KELVIN_COLD - (ctemp - CTEMP_COLD) * span)


def kelvin_to_ctemp(kelvin: int) -> int:
    """Kelvin to the raw colour temperature (⚠ VERIFY, see ``ctemp_to_kelvin``)."""
    # Floor, as ioBroker does; exact integer arithmetic avoids float edge cases.
    drop = (CTEMP_WARM - CTEMP_COLD) * (kelvin - KELVIN_WARM)
    return CTEMP_WARM - -(-drop // (KELVIN_COLD - KELVIN_WARM))


def _flag(raw: Any) -> bool | None:
    value = _to_int(raw)
    return None if value not in (0, 1) else value == 1


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _mode(form_value: Any, token: Any) -> int:
    mode = _to_int(form_value)
    if mode is None and isinstance(token, str) and (m := _AREA_MODE.search(token)):
        mode = int(m.group(1))
    # An out-of-range mode cannot be represented; the panel only has 0..4.
    return mode if mode is not None and mode in ArmMode else ArmMode.DISARMED


def parse_panel_status(body: Any) -> PanelStatus:
    """Parse a ``panelCondGet`` body (already decoded JSON)."""
    root = _mapping(body)
    updates = _mapping(root.get("updates"))
    forms = _mapping(root.get("forms"))
    rssi = _to_int(updates.get("rssi")) or 0
    return PanelStatus(
        mode_a1=_mode(
            _mapping(forms.get("pcondform1")).get("mode"), updates.get("mode_a1")
        ),
        mode_a2=_mode(
            _mapping(forms.get("pcondform2")).get("mode"), updates.get("mode_a2")
        ),
        alarm_ex=_to_int(updates.get("alarm_ex")) or 0,
        doors_open=_to_int(updates.get("dc_ex")) == 0,
        battery_ok=_flag(updates.get("battery_ok")),
        tamper_ok=_flag(updates.get("tamper_ok")),
        interference_ok=_flag(updates.get("interference_ok")),
        ac_ok=_flag(updates.get("ac_activation_ok")),
        gsm_ok=_flag(updates.get("sig_gsm_ok")),
        rssi=rssi,
        reachable=rssi > 0,
    )


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _rssi(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    return parse_rssi(_text(value))


def _first(row: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if row.get(key) not in (None, ""):
            return row[key]
    return None


def _is_on(device_type: DeviceType, row: Mapping[str, Any], status: str) -> bool | None:
    if device_type in DIMMER_TYPES:
        return parse_dimmer_on(status)
    if device_type not in SWITCH_TYPES:
        return None
    # status_ex is authoritative; PSS rows lack it and only carry the status token.
    status_ex = _flag(row.get("status_ex"))
    if status_ex is not None:
        return status_ex
    if "{WEB_MSG_PSS_ON}" in status:
        return True
    return False if "{WEB_MSG_PSS_OFF}" in status else None


READING_TYPES = frozenset(
    {
        DeviceType.TEMPERATURE,
        DeviceType.ROOM_SENSOR,
        DeviceType.LIGHT_SENSOR,
        DeviceType.THERMOSTAT,
    }
)
_READINGS = (
    ("temperature", parse_temperature_c),
    ("humidity", parse_humidity_pct),
    ("light_level", parse_light),
    ("wind_angle", parse_wind_angle),
    ("wind_speed", parse_wind_strength),
    ("wind_gust", parse_gust_strength),
    ("pressure", parse_pressure_mbar),
    ("noise", parse_noise_db),
    ("co2", parse_co2_ppm),
)


def _readings(device_type: DeviceType, status: str) -> dict[str, float]:
    if device_type not in READING_TYPES:
        return {}
    values = ((name, parse(status)) for name, parse in _READINGS)
    return {name: value for name, value in values if value is not None}


def _alarm_reason(value: Any) -> str | None:
    text = _text(value).strip()
    return None if text in ("", "0", "1") else text


_COLOR_MODES = {0: "hs", 2: "color_temp"}
_LOCK_STATES = {0: "open", 1: "locked", 3: "unlocked"}
_RESPONSE_KEYS = {
    "sresp_button_123": "sresp_panic",
    "sresp_button_456": "sresp_fire",
    "sresp_button_789": "sresp_medical",
    "sresp_emergency": "sresp_emergency",
    "sresp_button_1": "sresp_button_1",
    "sresp_button_2": "sresp_button_2",
    "sresp_button_3": "sresp_button_3",
    "sresp_button_4": "sresp_button_4",
}
_MODE_NAME = re.compile(r"(?:appliance_\d+\.)?mode_name_(\d+)$")
_LEVEL_TYPES = frozenset({DeviceType.DIMMER, DeviceType.HUE, DeviceType.SHUTTER})


def _pick(table: Mapping[int, str], raw: Any) -> str | None:
    value = _to_int(raw)
    return None if value is None else table.get(value)


def _non_negative(raw: Any, convert: Any) -> Any:
    value = _to_int(raw)
    return None if value is None or value < 0 else convert(value)


def _percent(raw: Any) -> int | None:
    value = _to_int(raw)
    return None if value is None or value < 0 else min(value, 100)


def _scaled(raw: Any, convert: Any) -> Any:
    value = _to_int(raw)
    return None if value is None else convert(value)


def _ir_modes(raw: Mapping[str, Any]) -> dict[int, str]:
    modes: dict[int, str] = {}
    for key, value in raw.items():
        match = _MODE_NAME.match(key)
        label = _text(value).strip()
        if match and label:
            modes[int(match.group(1))] = label
    return modes


def actuator_state(
    device_type: DeviceType, raw: Mapping[str, Any], status: str
) -> dict[str, Any]:
    """Typed actuator and config state from a device's merged ``raw`` and status text.

    Called after the list row is parsed and again after every form merge, so values that
    only a form carries (run times, offsets, factors, responses) end up typed too.
    """
    state: dict[str, Any] = {}
    if device_type in _LEVEL_TYPES:
        state["level"] = _percent(raw.get("level"))
    if device_type is DeviceType.HUE:
        state["hue_degrees"] = _non_negative(raw.get("hue"), hue_to_degrees)
        state["saturation"] = _non_negative(raw.get("sat"), saturation_to_percent)
        ctemp = _to_int(raw.get("ctemp"))
        state["color_temp_k"] = (
            None if ctemp is None or ctemp < 0 else ctemp_to_kelvin(ctemp)
        )
        state["color_mode"] = _pick(_COLOR_MODES, raw.get("hue_cmode"))
    if device_type is DeviceType.SHUTTER:
        state["on_time"] = _scaled(raw.get("on_time"), on_off_time_from_raw)
        state["off_time"] = _scaled(raw.get("off_time"), on_off_time_from_raw)
        state["turn_time"] = _to_int(raw.get("turn_time"))
        state["shutter_turn"] = _flag(raw.get("shutter_turn"))
    if device_type is DeviceType.THERMOSTAT:
        state["target_temperature"] = parse_setpoint_c(status)
        state["valve_pct"] = parse_valve_pct(status)
        state["thermostat_off"] = parse_thermostat_off(status)
        state["thermostat_auto"] = parse_thermostat_auto(status)
        state["temperature_offset"] = _scaled(
            raw.get("thermo_offset"), thermo_offset_from_raw
        )
    if device_type is DeviceType.NUKI:
        state["lock_state"] = _pick(_LOCK_STATES, raw.get("nuki"))
    if device_type is DeviceType.IR_CONTROLLER:
        state["ir_modes"] = _ir_modes(raw)
    if device_type is DeviceType.ELECTRIC_METER:
        state["meter_factor"] = _to_int(raw.get("factor"))
    state["always_off"] = _flag(raw.get("always_off"))
    state["latch_report"] = _flag(raw.get("schar_latch_rpt"))
    state["responses"] = {
        name: value
        for name, key in _RESPONSE_KEYS.items()
        if (value := _to_int(raw.get(key))) is not None
    }
    return state


def _active(row: Mapping[str, Any]) -> bool | None:
    """Whether ``status_ex`` is non-zero; ``None`` when the row has none."""
    raw = row.get("status_ex")
    return None if raw is None else str(raw) not in ("0", "")


def _parse_device(row: Mapping[str, Any]) -> Device | None:
    device_id = _first(row, "id", "sid")
    if device_id is None:
        return None
    raw_type = _to_int(_first(row, "type", "stype"))
    device_type = DeviceType.from_raw(-1 if raw_type is None else raw_type)
    status = _text(row.get("status"))
    rssi = _rssi(row.get("rssi"))
    alarm_status = row.get("alarm_status")
    metered = device_type in METER_TYPES
    return Device(
        device_id=str(device_id),
        name=_text(_first(row, "name", "sname")),
        area=_to_int(row.get("area")) or 0,
        zone=_to_int(row.get("zone")) or 0,
        type=device_type,
        type_raw=-1 if raw_type is None else raw_type,
        type_name=device_type.label
        if device_type is not DeviceType.UNKNOWN
        else f"type {raw_type}",
        rssi=rssi,
        reachable=rssi is None or rssi > 0,
        battery_ok=_flag(row.get("battery_ok")),
        tamper_ok=_flag(row.get("tamper_ok")),
        cond_ok=_flag(row.get("cond_ok")),
        bypass=_flag(row.get("bypass")),
        bypass_tamper=_flag(row.get("bypass_tamper")),
        status=parse_contact_status(status),
        is_on=_is_on(device_type, row, status),
        alarm=None
        if "alarm_status" not in row
        else bool(alarm_status) and alarm_status != "0",
        power_w=parse_power_w(status) if metered else None,
        energy_kwh=parse_energy_kwh(status) if metered else None,
        raw=row,
        active=_active(row),
        version=_text(row.get("ver")) or None,
        readings=_readings(device_type, status),
        alarm_reason=_alarm_reason(alarm_status),
        raw_status=status,
        **actuator_state(device_type, row, status),
    )


def parse_device_rows(body: Any, list_name: str) -> list[Device]:
    """Parse one device list (``senrows``, ``pssrows`` or ``upicrows``)."""
    rows = _mapping(body).get(list_name)
    if not isinstance(rows, list):
        return []
    devices = (_parse_device(row) for row in rows if isinstance(row, Mapping))
    return [device for device in devices if device is not None]


def _log_time(raw: Any) -> datetime | None:
    if isinstance(raw, bool):
        return None
    epoch = _to_int(raw)
    if epoch is not None:
        try:
            return datetime.fromtimestamp(epoch, UTC)
        except OverflowError, OSError, ValueError:
            return None
    if isinstance(raw, str):
        try:
            return datetime.strptime(raw.strip(), "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=UTC
            )
        except ValueError:
            return None
    return None


_LOG_TOKEN = re.compile(r"\{(?:LOG|WEB)_MSG_([A-Z0-9_]+)\}")


def _token_category(name: str) -> LogCategory | None:
    # Whole-token comparisons: "ARM" is a substring of "DISARM" and "ALARM".
    if name == "DISARM":
        return LogCategory.DISARM
    if name == "ARM":
        return LogCategory.ARM
    if name == "ALARM":
        return LogCategory.ALARM
    if name.startswith("TAMPER"):
        return LogCategory.TAMPER
    if name.startswith("BATTERY") or name.endswith("_LB"):
        return LogCategory.BATTERY
    if name.startswith("AC_"):
        return LogCategory.POWER
    if name.startswith(("DC_", "DL_")):
        return LogCategory.CONTACT
    return None


def classify_log_row(action: str, message: str) -> LogCategory:
    """Category of a log row: the action token decides, the message is the fallback.

    ⚠ VERIFY the arm, disarm, tamper and power tokens: the real capture has none.
    """
    for text in (action, message):
        for name in _LOG_TOKEN.findall(text):
            category = _token_category(name)
            if category is not None:
                return category
    # A bare trigger is an alarm only when the row names no action of its own.
    if not action and "{LOG_MSG_TRIGGER}" in message:
        return LogCategory.ALARM
    return LogCategory.OTHER


def parse_log_rows(body: Any) -> list[LogEntry]:
    """Parse ``logsGet`` in the order received."""
    rows = _mapping(body).get("logrows")
    if not isinstance(rows, list):
        return []
    entries = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        match = _LOG_SOURCE.search(_text(row.get("source")))
        message = _text(row.get("msg"))
        action = _text(row.get("action"))
        entries.append(
            LogEntry(
                time=_log_time(row.get("log_time")),
                area=int(match.group(1)) if match else None,
                zone=int(match.group(2)) if match else None,
                message=message,
                raw_text=message,
                action=action,
                category=classify_log_row(action, message),
            )
        )
    return entries


def parse_edit_form(body: Any) -> Mapping[str, Any]:
    """The settings dict of a ``deviceEdit*Get`` body, or ``{}``.

    ⚠ VERIFY: the real capture has only ``ssform``; the meter, shutter and thermo form
    names are guesses, so the first dict under ``forms`` is accepted.
    """
    forms = _mapping(_mapping(body).get("forms"))
    if isinstance(ssform := forms.get("ssform"), Mapping):
        return ssform
    return next((v for v in forms.values() if isinstance(v, Mapping)), {})


CAMERA_SLOTS = range(1, 10)


def parse_system_info(body: Any) -> Mapping[str, Any]:
    """The ``sysform`` settings of a ``systemGet`` body, or ``{}``."""
    sysform = _mapping(_mapping(body).get("forms")).get("sysform")
    return sysform if isinstance(sysform, Mapping) else {}


def parse_cameras(body: Any) -> tuple[Camera, ...]:
    """Configured camera slots (those with a URL) of an ``ipcamGet`` body."""
    form = _mapping(_mapping(_mapping(body).get("forms")).get("ipcamform"))
    cameras = []
    for slot in CAMERA_SLOTS:
        url = form.get(f"url{slot}")
        if not isinstance(url, str) or not url:
            continue
        cameras.append(
            Camera(
                slot=slot,
                name=_text(form.get(f"name{slot}")),
                url=url,
                type=_to_int(form.get(f"type{slot}")) or 0,
                digest_auth=_to_int(form.get(f"digest_auth{slot}")) == 1,
                proxy=_to_int(form.get(f"proxy{slot}")) == 1,
            )
        )
    return tuple(cameras)
