"""Frozen value models (device-mapping §1-§3): value equality, hashing, enums."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lupus.models import (
    AreaStatus,
    ArmMode,
    Device,
    DeviceType,
    LogEntry,
    PanelStatus,
)

KNOWN_TYPES = [
    4, 5, 7, 9, 11, 12, 13, 14, 17, 19, 20, 21, 22, 23, 24, 26, 37, 39, 45, 46, 48, 50,
    52, 53, 54, 57, 58, 66, 74, 76, 78, 79, 81, 93,
]  # fmt: skip


def make_panel(**overrides: Any) -> PanelStatus:
    values: dict[str, Any] = {
        "mode_a1": 0,
        "mode_a2": 0,
        "alarm_ex": 0,
        "doors_open": False,
        "battery_ok": True,
        "tamper_ok": True,
        "interference_ok": True,
        "ac_ok": True,
        "gsm_ok": True,
        "rssi": 1,
        "reachable": True,
    }
    return PanelStatus(**(values | overrides))


def make_device(**overrides: Any) -> Device:
    values: dict[str, Any] = {
        "device_id": "dev-1",
        "name": "Device 1",
        "area": 1,
        "zone": 20,
        "type": DeviceType.from_raw(4),
        "type_raw": 4,
        "type_name": "door contact",
        "rssi": 6,
        "reachable": True,
        "battery_ok": True,
        "tamper_ok": True,
        "cond_ok": True,
        "bypass": False,
        "bypass_tamper": False,
        "status": "CLOSE",
        "is_on": None,
        "alarm": False,
        "power_w": None,
        "energy_kwh": None,
        "raw": {"sid": "dev-1"},
    }
    return Device(**(values | overrides))


def make_log(**overrides: Any) -> LogEntry:
    values: dict[str, Any] = {
        "time": datetime(2000, 1, 1, 12, tzinfo=UTC),
        "area": 1,
        "zone": 20,
        "message": "{LOG_MSG_TRIGGER}",
        "raw_text": "{LOG_MSG_TRIGGER}",
    }
    return LogEntry(**(values | overrides))


class TestEnums:
    @pytest.mark.parametrize(
        ("name", "value"),
        [
            pytest.param("DISARMED", 0, id="disarmed"),
            pytest.param("ARMED", 1, id="armed"),
            pytest.param("HOME1", 2, id="home1"),
            pytest.param("HOME2", 3, id="home2"),
            pytest.param("HOME3", 4, id="home3"),
        ],
    )
    def test_arm_mode_values(self, name: str, value: int) -> None:
        assert ArmMode[name] == value
        assert ArmMode(value) is ArmMode[name]

    def test_arm_mode_has_exactly_five_members(self) -> None:
        assert len(ArmMode) == 5

    def test_arm_mode_is_an_int(self) -> None:
        assert ArmMode.HOME3 + 0 == 4

    def test_unknown_device_type_is_minus_one(self) -> None:
        assert int(DeviceType.UNKNOWN) == -1
        assert int(DeviceType.UNKNOWN) == -1

    @pytest.mark.parametrize(
        "raw", [pytest.param(n, id=f"type-{n}") for n in KNOWN_TYPES]
    )
    def test_known_types_keep_their_number(self, raw: int) -> None:
        resolved = DeviceType.from_raw(raw)
        assert resolved is not DeviceType.UNKNOWN
        assert resolved.value == raw

    @pytest.mark.parametrize(
        "raw",
        [
            pytest.param(999, id="far-out"),
            pytest.param(-1, id="minus-one"),
            pytest.param(-7, id="negative"),
            pytest.param(10**9, id="huge"),
        ],
    )
    def test_unmapped_numbers_become_unknown(self, raw: int) -> None:
        assert DeviceType.from_raw(raw) is DeviceType.UNKNOWN

    @given(raw=st.integers())
    def test_from_raw_is_total(self, raw: int) -> None:
        resolved = DeviceType.from_raw(raw)
        assert resolved is DeviceType.UNKNOWN or resolved.value == raw


class TestPanelStatus:
    @pytest.mark.parametrize(
        ("mode_a1", "mode_a2", "alarm_ex", "triggered"),
        [
            pytest.param(
                mode_a1,
                mode_a2,
                alarm_ex,
                triggered,
                id=f"a1m{mode_a1}-a2m{mode_a2}-alarm{alarm_ex}",
            )
            for mode_a1, mode_a2 in [(0, 4), (1, 3), (2, 2), (3, 1), (4, 0)]
            for alarm_ex, triggered in [
                (0, (False, False)),
                (1, (True, False)),
                (2, (False, True)),
            ]
        ],
    )
    def test_areas_map_modes_and_alarm(
        self, mode_a1: int, mode_a2: int, alarm_ex: int, triggered: tuple[bool, bool]
    ) -> None:
        status = make_panel(mode_a1=mode_a1, mode_a2=mode_a2, alarm_ex=alarm_ex)
        assert status.areas == (
            AreaStatus(area=1, mode=ArmMode(mode_a1), triggered=triggered[0]),
            AreaStatus(area=2, mode=ArmMode(mode_a2), triggered=triggered[1]),
        )

    def test_areas_is_a_tuple(self) -> None:
        assert isinstance(make_panel().areas, tuple)

    def test_nullable_flags_may_be_none(self) -> None:
        status = make_panel(battery_ok=None, gsm_ok=None)
        assert status.battery_ok is None
        assert status.gsm_ok is None


@pytest.mark.parametrize(
    "instance",
    [
        pytest.param(
            AreaStatus(area=1, mode=ArmMode.ARMED, triggered=False), id="area"
        ),
        pytest.param(make_panel(), id="panel"),
        pytest.param(make_device(), id="device"),
        pytest.param(make_log(), id="log"),
    ],
)
class TestFrozenSlottedValueObjects:
    def test_is_a_frozen_dataclass(self, instance: Any) -> None:
        assert dataclasses.is_dataclass(instance)
        first_field = dataclasses.fields(instance)[0].name
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(instance, first_field, getattr(instance, first_field))

    def test_has_no_instance_dict(self, instance: Any) -> None:
        assert not hasattr(instance, "__dict__")

    def test_cannot_gain_new_attributes(self, instance: Any) -> None:
        with pytest.raises(
            (AttributeError, dataclasses.FrozenInstanceError, TypeError)
        ):
            instance.not_a_field = 1

    def test_copy_compares_and_hashes_equal(self, instance: Any) -> None:
        clone = dataclasses.replace(instance)
        assert clone == instance
        assert hash(clone) == hash(instance)

    def test_usable_in_a_set(self, instance: Any) -> None:
        assert len({instance, dataclasses.replace(instance)}) == 1


class TestValueSemantics:
    @pytest.mark.parametrize(
        ("field", "value"),
        [
            pytest.param("mode_a1", 2, id="mode_a1"),
            pytest.param("mode_a2", 2, id="mode_a2"),
            pytest.param("alarm_ex", 1, id="alarm_ex"),
            pytest.param("doors_open", True, id="doors_open"),
            pytest.param("battery_ok", False, id="battery_ok"),
            pytest.param("tamper_ok", False, id="tamper_ok"),
            pytest.param("interference_ok", False, id="interference_ok"),
            pytest.param("ac_ok", False, id="ac_ok"),
            pytest.param("gsm_ok", False, id="gsm_ok"),
            pytest.param("rssi", 5, id="rssi"),
            pytest.param("reachable", False, id="reachable"),
        ],
    )
    def test_panel_status_differs_in_every_field(self, field: str, value: Any) -> None:
        assert make_panel() != make_panel(**{field: value})

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            pytest.param("device_id", "dev-2", id="device_id"),
            pytest.param("name", "Other", id="name"),
            pytest.param("area", 2, id="area"),
            pytest.param("zone", 21, id="zone"),
            pytest.param("rssi", 3, id="rssi"),
            pytest.param("reachable", False, id="reachable"),
            pytest.param("battery_ok", False, id="battery_ok"),
            pytest.param("status", "OPEN", id="status"),
            pytest.param("is_on", True, id="is_on"),
            pytest.param("alarm", True, id="alarm"),
            pytest.param("power_w", 1.5, id="power_w"),
            pytest.param("energy_kwh", 2.5, id="energy_kwh"),
        ],
    )
    def test_device_differs_in_every_listed_field(self, field: str, value: Any) -> None:
        assert make_device() != make_device(**{field: value})

    def test_equal_devices_built_separately_are_equal(self) -> None:
        assert make_device() == make_device()
        assert hash(make_device()) == hash(make_device())

    def test_log_entry_differs_by_message(self) -> None:
        assert make_log() != make_log(message="other")

    def test_log_entry_time_may_be_none(self) -> None:
        assert make_log(time=None).time is None


class TestDeviceRaw:
    def test_raw_is_readable(self) -> None:
        assert make_device(raw={"sid": "dev-1", "area": 1}).raw["area"] == 1

    @pytest.mark.parametrize(
        "mutation",
        [
            pytest.param(lambda raw: raw.__setitem__("x", 1), id="setitem"),
            pytest.param(lambda raw: raw.__delitem__("sid"), id="delitem"),
            pytest.param(lambda raw: raw.update({"x": 1}), id="update"),
            pytest.param(lambda raw: raw.pop("sid"), id="pop"),
            pytest.param(lambda raw: raw.clear(), id="clear"),
        ],
    )
    def test_raw_is_read_only(self, mutation: Any) -> None:
        device = make_device(raw={"sid": "dev-1"})
        with pytest.raises((TypeError, AttributeError)):
            mutation(device.raw)
        assert dict(device.raw) == {"sid": "dev-1"}

    def test_device_ignores_later_changes_to_the_source_dict(self) -> None:
        source: dict[str, Any] = {"sid": "dev-1"}
        device = make_device(raw=source)
        source["sid"] = "changed"
        assert device.raw["sid"] == "dev-1"


def test_every_device_type_has_a_display_name() -> None:
    from lupus.models import DeviceType

    for device_type in DeviceType:
        assert device_type.display_name
        assert device_type.display_name[0].isupper()
