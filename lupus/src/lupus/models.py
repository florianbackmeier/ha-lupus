"""Frozen value models for panel status, devices and log rows (device-mapping §1-§3)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum, StrEnum
from types import MappingProxyType
from typing import Any, Self


class ArmMode(IntEnum):
    """Arm modes of an area (API reference §4.1)."""

    DISARMED = 0
    ARMED = 1
    HOME1 = 2
    HOME2 = 3
    HOME3 = 4


class DeviceType(IntEnum):
    """Device types known to the library; every other number maps to ``UNKNOWN``."""

    UNKNOWN = -1
    DOOR_CONTACT = 4
    WATER = 5
    PANIC_BUTTON = 7
    MOTION = 9
    SMOKE = 11
    GAS = 12
    CARBON_MONOXIDE = 13
    SMOKE_HEAT_V2 = 14
    KEYPAD_OUTDOOR = 17
    GLASS_BREAK = 19
    TEMPERATURE = 20
    MEDICAL_ALARM = 21
    STATUS_INDICATOR = 22
    SIREN = 23
    POWER_SWITCH = 24
    REPEATER = 26
    KEYPAD = 37
    GLASS_BREAK_V2 = 39
    SIREN_INDOOR = 45
    SIREN_OUTDOOR = 46
    POWER_SWITCH_METER = 48
    ELECTRIC_METER = 50
    IR_CONTROLLER = 52
    POWER_SWITCH_V2 = 53
    ROOM_SENSOR = 54
    NUKI = 57
    HEAT = 58
    DIMMER = 66
    HUE = 74
    SHUTTER = 76
    LIGHT_SENSOR = 78
    THERMOSTAT = 79
    SMART_SWITCH = 81
    SHOCK = 93

    @classmethod
    def from_raw(cls, raw: int) -> Self:
        """Resolve a panel type number; unmapped numbers give ``UNKNOWN``."""
        try:
            return cls(raw)
        except ValueError:
            return cls.UNKNOWN

    @property
    def label(self) -> str:
        """A human-readable name for device info."""
        return self.name.replace("_", " ").lower()

    @property
    def display_name(self) -> str:
        """A product-style name for people, e.g. "Shock detector"."""
        return _DISPLAY_NAMES[self]


_DISPLAY_NAMES: dict[DeviceType, str] = {
    DeviceType.UNKNOWN: "Unknown device",
    DeviceType.DOOR_CONTACT: "Door/window contact",
    DeviceType.WATER: "Water detector",
    DeviceType.PANIC_BUTTON: "Panic button",
    DeviceType.MOTION: "Motion detector",
    DeviceType.SMOKE: "Smoke detector",
    DeviceType.GAS: "Gas detector",
    DeviceType.CARBON_MONOXIDE: "Carbon monoxide detector",
    DeviceType.SMOKE_HEAT_V2: "Smoke and heat detector",
    DeviceType.KEYPAD_OUTDOOR: "Outdoor keypad",
    DeviceType.GLASS_BREAK: "Glass break detector",
    DeviceType.TEMPERATURE: "Temperature sensor",
    DeviceType.MEDICAL_ALARM: "Medical alarm button",
    DeviceType.STATUS_INDICATOR: "Status indicator",
    DeviceType.SIREN: "Siren",
    DeviceType.POWER_SWITCH: "Power switch",
    DeviceType.REPEATER: "Repeater",
    DeviceType.KEYPAD: "Keypad",
    DeviceType.GLASS_BREAK_V2: "Glass break detector",
    DeviceType.SIREN_INDOOR: "Indoor siren",
    DeviceType.SIREN_OUTDOOR: "Outdoor siren",
    DeviceType.POWER_SWITCH_METER: "Power switch with meter",
    DeviceType.ELECTRIC_METER: "Electricity meter",
    DeviceType.IR_CONTROLLER: "IR controller",
    DeviceType.POWER_SWITCH_V2: "Power switch",
    DeviceType.ROOM_SENSOR: "Room sensor",
    DeviceType.NUKI: "Nuki smart lock",
    DeviceType.HEAT: "Heat detector",
    DeviceType.DIMMER: "Dimmer",
    DeviceType.HUE: "Hue light",
    DeviceType.SHUTTER: "Shutter",
    DeviceType.LIGHT_SENSOR: "Light sensor",
    DeviceType.THERMOSTAT: "Thermostat",
    DeviceType.SMART_SWITCH: "Smart switch",
    DeviceType.SHOCK: "Shock detector",
}


@dataclass(frozen=True, slots=True)
class AreaStatus:
    """Mode and alarm state of one area."""

    area: int
    mode: ArmMode
    triggered: bool


@dataclass(frozen=True, slots=True)
class PanelStatus:
    """Panel-wide status from ``panelCondGet`` (API reference §4.1, §4.4)."""

    mode_a1: int
    mode_a2: int
    alarm_ex: int
    doors_open: bool
    battery_ok: bool | None
    tamper_ok: bool | None
    interference_ok: bool | None
    ac_ok: bool | None
    gsm_ok: bool | None
    rssi: int
    reachable: bool

    @property
    def areas(self) -> tuple[AreaStatus, AreaStatus]:
        """Both areas; ``alarm_ex`` names the area in alarm, in any arm mode."""
        return (
            AreaStatus(1, ArmMode(self.mode_a1), self.alarm_ex == 1),
            AreaStatus(2, ArmMode(self.mode_a2), self.alarm_ex == 2),
        )


@dataclass(frozen=True, slots=True)
class Device:
    """One panel device after merging its list row."""

    device_id: str
    name: str
    area: int
    zone: int
    type: DeviceType
    type_raw: int
    type_name: str
    rssi: int | None
    reachable: bool
    battery_ok: bool | None
    tamper_ok: bool | None
    cond_ok: bool | None
    bypass: bool | None
    bypass_tamper: bool | None
    status: str | None
    is_on: bool | None
    alarm: bool | None
    power_w: float | None
    energy_kwh: float | None
    raw: Mapping[str, Any] = field(compare=False, hash=False, default_factory=dict)
    logmsg: str | None = None
    active: bool | None = None
    version: str | None = None
    # Measured values of types 20, 54 and 78 by name; only tokens the row carries.
    readings: Mapping[str, float] = field(default_factory=dict, hash=False)
    alarm_reason: str | None = None
    raw_status: str = ""
    last_log: LogEntry | None = None
    # Actuator state (Phase 4), derived from ``raw`` and ``raw_status`` by
    # parsers.actuator_state.
    level: int | None = None
    hue_degrees: int | None = None
    saturation: int | None = None
    color_temp_k: int | None = None
    color_mode: str | None = None
    on_time: float | None = None
    off_time: float | None = None
    turn_time: int | None = None
    shutter_turn: bool | None = None
    target_temperature: float | None = None
    valve_pct: float | None = None
    thermostat_off: bool | None = None
    thermostat_auto: bool | None = None
    temperature_offset: float | None = None
    lock_state: str | None = None
    ir_modes: Mapping[int, str] = field(default_factory=dict, hash=False)
    meter_factor: int | None = None
    always_off: bool | None = None
    latch_report: bool | None = None
    responses: Mapping[str, int] = field(default_factory=dict, hash=False)

    def __post_init__(self) -> None:
        """Freeze a copy of ``raw`` so later changes to the source do not leak in."""
        object.__setattr__(self, "raw", MappingProxyType(dict(self.raw)))
        object.__setattr__(self, "readings", MappingProxyType(dict(self.readings)))
        object.__setattr__(self, "ir_modes", MappingProxyType(dict(self.ir_modes)))
        object.__setattr__(self, "responses", MappingProxyType(dict(self.responses)))


class LogCategory(StrEnum):
    """What kind of event a log row records."""

    ALARM = "alarm"
    ARM = "arm"
    DISARM = "disarm"
    TAMPER = "tamper"
    CONTACT = "contact"
    BATTERY = "battery"
    POWER = "power"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class LogEntry:
    """One row of ``logsGet``."""

    time: datetime | None
    area: int | None
    zone: int | None
    message: str
    raw_text: str
    action: str = ""
    category: LogCategory = LogCategory.OTHER


@dataclass(frozen=True, slots=True)
class Camera:
    """One configured IP camera slot from ``ipcamGet``.

    The URL usually carries credentials, so it is kept out of ``repr``.
    """

    slot: int
    name: str
    url: str = field(repr=False)
    type: int
    digest_auth: bool
    proxy: bool
