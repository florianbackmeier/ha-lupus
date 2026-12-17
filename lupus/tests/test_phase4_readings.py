"""Phase 4 slice 0: readings, alarm_reason, raw_status, last_log (API reference §5, §9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from lupus import clean_json_text
from lupus.merge import assign_logs
from lupus.models import Device, DeviceType, LogCategory, LogEntry
from lupus.parsers import parse_device_rows
from lupus.testing.fake_panel import FIXTURES_DIR

REAL = "XT2_0.0.3.5L"
T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 1, 1, 13, 0, tzinfo=UTC)

FULL_STATUS = (
    "{WEB_MSG_TS_DEGREE} 21.5 {WEB_MSG_RH_HUMIDITY} 48 {WEB_MSG_LM_LUX} 12 "
    "{WEB_MSG_WIND_ANGLE} 270 {WEB_MSG_WIND_STRENGTH} 15 {WEB_MSG_GUST_STRENGTH} 30 "
    "{WEB_MSG_PRESSURE} 1012 {WEB_MSG_NOISE} 35 {WEB_MSG_CO2} 640"
)
FULL_READINGS = {
    "temperature": 21.5,
    "humidity": 48.0,
    "light_level": 12.0,
    "wind_angle": 270.0,
    "wind_speed": 15.0,
    "wind_gust": 30.0,
    "pressure": 1012.0,
    "noise": 35.0,
    "co2": 640.0,
}


def row(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "sid": "dev-x",
        "name": "Device X",
        "type": 20,
        "area": 1,
        "zone": 5,
        "status": "",
        "status_ex": "0",
    }
    return base | overrides


def one(**overrides: Any) -> Device:
    (device,) = parse_device_rows({"senrows": [row(**overrides)]}, "senrows")
    return device


def entry(
    message: str,
    time: datetime | None = T0,
    area: int | None = 1,
    zone: int | None = 5,
    category: LogCategory = LogCategory.OTHER,
) -> LogEntry:
    return LogEntry(
        time=time,
        area=area,
        zone=zone,
        message=message,
        raw_text=message,
        category=category,
    )


class TestReadings:
    @pytest.mark.parametrize("device_type", [20, 54, 78])
    def test_all_present_tokens_for_climate_types(self, device_type: int) -> None:
        device = one(type=device_type, status=FULL_STATUS)
        assert dict(device.readings) == FULL_READINGS

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            pytest.param("{WEB_MSG_TS_DEGREE} -3.5", {"temperature": -3.5}, id="temp"),
            pytest.param(
                "{WEB_MSG_TS_DEGREE} 20.0 {WEB_MSG_CO2} 640",
                {"temperature": 20.0, "co2": 640.0},
                id="subset",
            ),
            pytest.param(
                "{WEB_MSG_CO2} 640 {WEB_MSG_TS_DEGREE} 20.0",
                {"temperature": 20.0, "co2": 640.0},
                id="any-order",
            ),
            pytest.param("{WEB_MSG_STRONG}\t7", {}, id="no-climate-token"),
            pytest.param("", {}, id="empty"),
            pytest.param("{WEB_MSG_RH_HUMIDITY} 150", {"humidity": 100.0}, id="clamp"),
        ],
    )
    def test_only_present_tokens(self, status: str, expected: dict[str, float]) -> None:
        assert dict(one(type=54, status=status).readings) == expected

    @pytest.mark.parametrize("status", [None, 5])
    def test_missing_or_nontext_status(self, status: object) -> None:
        assert dict(one(type=20, status=status).readings) == {}

    def test_missing_status_key(self) -> None:
        (device,) = parse_device_rows(
            {"senrows": [{"sid": "d", "name": "n", "type": 20, "area": 1, "zone": 1}]},
            "senrows",
        )
        assert dict(device.readings) == {}

    @pytest.mark.parametrize("device_type", [4, 11, 24, 48, 79, 93, 999])
    def test_other_types_have_none(self, device_type: int) -> None:
        device = one(type=device_type, status=FULL_STATUS)
        assert dict(device.readings) == {}

    def test_default_is_empty(self) -> None:
        device = Device(
            device_id="d",
            name="n",
            area=1,
            zone=1,
            type=DeviceType.from_raw(20),
            type_raw=20,
            type_name="temperature",
            rssi=None,
            reachable=True,
            battery_ok=None,
            tamper_ok=None,
            cond_ok=None,
            bypass=None,
            bypass_tamper=None,
            status=None,
            is_on=None,
            alarm=None,
            power_w=None,
            energy_kwh=None,
        )
        assert dict(device.readings) == {}
        assert device.alarm_reason is None
        assert device.raw_status == ""
        assert device.last_log is None

    def test_readings_is_read_only(self) -> None:
        device = one(type=20, status="{WEB_MSG_TS_DEGREE} 20.0")
        with pytest.raises(TypeError):
            device.readings["temperature"] = 1.0  # type: ignore[index]

    def test_readings_do_not_leak_between_devices(self) -> None:
        devices = parse_device_rows(
            {
                "senrows": [
                    row(sid="a", status="{WEB_MSG_TS_DEGREE} 20.0"),
                    row(sid="b", status="{WEB_MSG_TS_DEGREE} 10.0"),
                ]
            },
            "senrows",
        )
        assert [d.readings["temperature"] for d in devices] == [20.0, 10.0]


class TestAlarmReason:
    @pytest.mark.parametrize(
        ("alarm_status", "expected"),
        [
            pytest.param("CO", "CO", id="co"),
            pytest.param("SMOKE", "SMOKE", id="smoke"),
            pytest.param("2", "2", id="other-digit"),
            pytest.param("", None, id="empty"),
            pytest.param("0", None, id="zero-text"),
            pytest.param("1", None, id="one-text"),
            pytest.param(0, None, id="zero-int"),
            pytest.param(1, None, id="one-int"),
            pytest.param(None, None, id="none"),
        ],
    )
    def test_alarm_reason(self, alarm_status: object, expected: str | None) -> None:
        assert one(type=4, alarm_status=alarm_status).alarm_reason == expected

    def test_missing_key(self) -> None:
        assert one(type=4).alarm_reason is None


class TestRawStatus:
    @pytest.mark.parametrize(
        "status",
        [
            pytest.param("{WEB_MSG_DC_OPEN}", id="contact"),
            pytest.param(FULL_STATUS, id="climate"),
            pytest.param("", id="empty"),
            pytest.param("{WEB_MSG_UNKNOWN} 1", id="unknown-token"),
        ],
    )
    @pytest.mark.parametrize("device_type", [4, 20, 999])
    def test_raw_status_is_verbatim(self, status: str, device_type: int) -> None:
        assert one(type=device_type, status=status).raw_status == status

    def test_missing_status_is_empty_string(self) -> None:
        (device,) = parse_device_rows(
            {"senrows": [{"sid": "d", "name": "n", "type": 4, "area": 1, "zone": 1}]},
            "senrows",
        )
        assert device.raw_status == ""


class TestLastLog:
    def devices(self) -> dict[str, Device]:
        return {
            "a": one(sid="a", zone=5),
            "b": one(sid="b", zone=6),
        }

    def test_whole_entry_with_category(self) -> None:
        newest = entry("opened", T1, category=LogCategory.ALARM)
        result = assign_logs(self.devices(), [entry("old", T0), newest])
        assert result["a"].last_log == newest
        assert result["a"].last_log is not None
        assert result["a"].last_log.category is LogCategory.ALARM
        assert result["a"].logmsg == "opened"

    def test_set_together_with_logmsg_for_matching_zone_only(self) -> None:
        result = assign_logs(self.devices(), [entry("x", T0, zone=6)])
        assert (result["a"].logmsg, result["a"].last_log) == (None, None)
        assert result["b"].logmsg == "x"
        assert result["b"].last_log is not None
        assert result["b"].last_log.message == "x"

    def test_newest_wins_regardless_of_order(self) -> None:
        result = assign_logs(self.devices(), [entry("new", T1), entry("old", T0)])
        assert result["a"].last_log is not None
        assert result["a"].last_log.message == "new"

    def test_entries_without_area_or_zone_ignored(self) -> None:
        result = assign_logs(
            self.devices(), [entry("x", area=None), entry("y", zone=None)]
        )
        assert result["a"].last_log is None


class TestRealCapture:
    @pytest.fixture
    def rows(self) -> list[dict[str, Any]]:
        text = (FIXTURES_DIR / REAL / "deviceListGet.txt").read_text()
        rows: list[dict[str, Any]] = json.loads(clean_json_text(text))["senrows"]
        return rows

    def test_readings_empty_and_raw_status_verbatim(
        self, rows: list[dict[str, Any]]
    ) -> None:
        devices = parse_device_rows({"senrows": rows}, "senrows")
        assert len(devices) == len(rows)
        assert [dict(d.readings) for d in devices] == [{} for _ in rows]
        assert [d.raw_status for d in devices] == [r.get("status", "") for r in rows]
