"""parse_device_rows and parse_log_rows (API reference §4.2, §5, §9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from lupus import clean_json_text
from lupus.models import Device, DeviceType, LogEntry
from lupus.parsers import parse_device_rows, parse_log_rows
from lupus.testing.fake_panel import FIXTURES_DIR

REAL = "XT2_0.0.3.5L"
FULL = "synthetic_xt2_full"


def load(fixture: str, endpoint: str) -> dict[str, Any]:
    text = (FIXTURES_DIR / fixture / f"{endpoint}.txt").read_text()
    body: dict[str, Any] = json.loads(clean_json_text(text))
    return body


def by_id(devices: list[Device]) -> dict[str, Device]:
    return {d.device_id: d for d in devices}


def row(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "sid": "dev-x",
        "name": "Device X",
        "type": 4,
        "area": 1,
        "zone": 5,
        "status": "",
        "status_ex": "0",
    }
    return base | overrides


def one(rows: list[dict[str, Any]], list_name: str = "senrows") -> Device:
    (device,) = parse_device_rows({list_name: rows}, list_name)
    return device


class TestRealCapture:
    @pytest.fixture
    def devices(self) -> dict[str, Device]:
        return by_id(parse_device_rows(load(REAL, "deviceListGet"), "senrows"))

    def test_all_23_devices_with_unique_ids(self, devices: dict[str, Device]) -> None:
        assert sorted(devices) == sorted(f"dev-{n}" for n in range(1, 24))

    def test_type_counts_match_section_9_2(self, devices: dict[str, Device]) -> None:
        counts = {
            raw: sum(1 for d in devices.values() if d.type_raw == raw)
            for raw in (4, 11, 24, 48, 93)
        }
        assert counts == {4: 3, 11: 9, 24: 4, 48: 5, 93: 2}
        assert all(d.type is DeviceType.from_raw(d.type_raw) for d in devices.values())

    def test_shock_detector_with_low_battery(self, devices: dict[str, Device]) -> None:
        device = devices["dev-1"]
        assert (device.name, device.area, device.zone) == ("Device 1", 1, 20)
        assert (device.type_raw, device.battery_ok, device.rssi, device.reachable) == (
            93,
            False,
            6,
            True,
        )
        assert (
            device.tamper_ok,
            device.cond_ok,
            device.bypass,
            device.bypass_tamper,
        ) == (
            True,
            True,
            False,
            False,
        )
        assert (device.alarm, device.status) == (False, None)

    def test_door_contact_without_rssi_number_is_unreachable(
        self, devices: dict[str, Device]
    ) -> None:
        device = devices["dev-3"]
        assert (device.type_raw, device.rssi, device.reachable) == (4, 0, False)

    def test_raw_row_is_kept(self, devices: dict[str, Device]) -> None:
        assert devices["dev-1"].raw["sid"] == "dev-1"
        assert devices["dev-1"].raw["ver"] == "SVGS5"

    def test_power_meter_row_with_status_ex_zero_and_no_pss_token(
        self, devices: dict[str, Device]
    ) -> None:
        device = devices["dev-16"]
        assert device.type_raw == 48
        assert (device.is_on, device.power_w, device.energy_kwh) == (False, 24.5, 142.7)

    def test_power_meter_row_that_is_on(self, devices: dict[str, Device]) -> None:
        device = devices["dev-17"]
        assert (device.is_on, device.power_w, device.energy_kwh) == (True, 49.5, 175.6)

    def test_pss_rows_use_the_id_key(self) -> None:
        devices = by_id(parse_device_rows(load(REAL, "deviceListPSSGet"), "pssrows"))
        assert len(devices) == 9
        assert {d.type_raw for d in devices.values()} == {24, 48}
        assert (devices["dev-16"].power_w, devices["dev-16"].energy_kwh) == (
            24.5,
            142.7,
        )
        assert devices["dev-16"].raw["always_off"] == 0

    def test_empty_upic_list(self) -> None:
        assert parse_device_rows(load(REAL, "deviceListUPICGet"), "upicrows") == []


class TestSyntheticTypes:
    @pytest.fixture
    def devices(self) -> dict[str, Device]:
        return by_id(parse_device_rows(load(FULL, "deviceListGet"), "senrows"))

    def test_open_door_contact_status(self, devices: dict[str, Device]) -> None:
        assert devices["syn-01"].status == "OPEN"

    def test_nuki_lock_status(self, devices: dict[str, Device]) -> None:
        assert devices["syn-07"].status == "LOCK"

    @pytest.mark.parametrize(
        ("device_id", "is_on"),
        [
            pytest.param("syn-08", True, id="dimmer-66-on"),
            pytest.param("syn-09", True, id="hue-74-on"),
        ],
    )
    def test_dimmer_token_sets_is_on(
        self, devices: dict[str, Device], device_id: str, is_on: bool
    ) -> None:
        assert devices[device_id].is_on is is_on

    def test_meter_power_and_energy(self, devices: dict[str, Device]) -> None:
        assert (devices["syn-14"].power_w, devices["syn-14"].energy_kwh) == (
            120.0,
            33.1,
        )

    def test_contact_has_no_power(self, devices: dict[str, Device]) -> None:
        assert (devices["syn-01"].power_w, devices["syn-01"].energy_kwh) == (None, None)

    def test_pss_rows_carry_type_53(self) -> None:
        pss = by_id(parse_device_rows(load(FULL, "deviceListPSSGet"), "pssrows"))
        assert pss["syn-15"].type is DeviceType.from_raw(53)

    def test_upic_rows_carry_type_52(self) -> None:
        (device,) = parse_device_rows(load(FULL, "deviceListUPICGet"), "upicrows")
        assert (device.device_id, device.type_raw, device.zone) == ("syn-16", 52, 12)

    def test_legacy_synthetic_fixture_with_int_values(self) -> None:
        devices = by_id(
            parse_device_rows(load("synthetic_xt2", "deviceListGet"), "senrows")
        )
        contact = devices["dev-1"]
        assert (contact.status, contact.alarm, contact.rssi, contact.reachable) == (
            "CLOSE",
            False,
            9,
            True,
        )
        assert devices["dev-2"].rssi == 8


class TestFieldAliasesAndCoercion:
    def test_id_instead_of_sid(self) -> None:
        assert one([{"id": "p-1", "type": 24, "name": "N"}]).device_id == "p-1"

    def test_id_wins_over_sid_when_both_are_present(self) -> None:
        device = one([{"id": "from-id", "sid": "from-sid", "type": 4, "name": "N"}])
        assert device.device_id == "from-id"

    def test_stype_and_sname_aliases(self) -> None:
        device = one([{"sid": "a", "stype": 4, "sname": "Alias"}])
        assert (device.type_raw, device.name) == (4, "Alias")

    def test_type_and_name_win_over_aliases(self) -> None:
        device = one(
            [{"sid": "a", "type": 4, "stype": 93, "name": "Main", "sname": "Alias"}]
        )
        assert (device.type_raw, device.name) == (4, "Main")

    def test_numbers_as_strings(self) -> None:
        device = one(
            [
                row(
                    type="4",
                    area="2",
                    zone="30",
                    battery_ok="0",
                    tamper_ok="1",
                    cond_ok="1",
                    bypass="1",
                    bypass_tamper="0",
                    rssi="{WEB_MSG_GOOD}\t5",
                )
            ]
        )
        assert (device.type_raw, device.area, device.zone) == (4, 2, 30)
        assert (device.battery_ok, device.tamper_ok, device.cond_ok) == (
            False,
            True,
            True,
        )
        assert (device.bypass, device.bypass_tamper, device.rssi) == (True, False, 5)

    def test_numbers_as_ints(self) -> None:
        device = one([row(battery_ok=1, bypass=0)])
        assert (device.battery_ok, device.bypass) == (True, False)

    @pytest.mark.parametrize(
        "field",
        [
            pytest.param("battery_ok", id="battery_ok"),
            pytest.param("tamper_ok", id="tamper_ok"),
            pytest.param("cond_ok", id="cond_ok"),
            pytest.param("bypass", id="bypass"),
            pytest.param("bypass_tamper", id="bypass_tamper"),
        ],
    )
    def test_absent_flag_is_none(self, field: str) -> None:
        raw = row()
        raw.pop(field, None)
        assert getattr(one([raw]), field) is None

    @pytest.mark.parametrize(
        ("alarm_status", "alarm"),
        [
            pytest.param("", False, id="empty-string"),
            pytest.param(0, False, id="int-zero"),
            pytest.param("CO", True, id="reason-text"),
        ],
    )
    def test_alarm_is_truthiness_of_alarm_status(
        self, alarm_status: Any, alarm: bool
    ) -> None:
        assert one([row(alarm_status=alarm_status)]).alarm is alarm

    def test_alarm_is_none_without_alarm_status(self) -> None:
        assert one([row()]).alarm is None

    @pytest.mark.parametrize(
        ("rssi", "expected", "reachable"),
        [
            pytest.param("{WEB_MSG_STRONG}\t6", 6, True, id="strong"),
            pytest.param("{WEB_MSG_NA}", 0, False, id="na"),
            pytest.param("", 0, False, id="empty"),
        ],
    )
    def test_rssi_and_reachability(
        self, rssi: str, expected: int, reachable: bool
    ) -> None:
        device = one([row(rssi=rssi)])
        assert (device.rssi, device.reachable) == (expected, reachable)


class TestStatusExAuthority:
    @pytest.mark.parametrize(
        "raw_type", [pytest.param(24, id="type-24"), pytest.param(48, id="type-48")]
    )
    @pytest.mark.parametrize(
        ("status", "status_ex", "is_on"),
        [
            pytest.param(
                "{WEB_MSG_PSS_OFF}", "1", True, id="token-off-but-status_ex-on"
            ),
            pytest.param(
                "{WEB_MSG_PSS_ON}", "0", False, id="token-on-but-status_ex-off"
            ),
            pytest.param("", "1", True, id="no-token-on"),
            pytest.param("", "0", False, id="no-token-off"),
            pytest.param("{WEB_MSG_PSM_POWER}\t24.5", 1, True, id="power-text-int-on"),
            pytest.param(
                "{WEB_MSG_PSM_POWER}\t24.5", 0, False, id="power-text-int-off"
            ),
        ],
    )
    def test_status_ex_decides_is_on(
        self, raw_type: int, status: str, status_ex: Any, is_on: bool
    ) -> None:
        assert (
            one([row(type=raw_type, status=status, status_ex=status_ex)]).is_on is is_on
        )

    @pytest.mark.parametrize(
        ("status", "is_on"),
        [
            pytest.param("{WEB_MSG_DIMMER_ON}", True, id="on"),
            pytest.param("{WEB_MSG_DIMMER_OFF}", False, id="off"),
        ],
    )
    @pytest.mark.parametrize(
        "raw_type", [pytest.param(66, id="type-66"), pytest.param(74, id="type-74")]
    )
    def test_dimmer_and_hue_use_the_dimmer_token(
        self, raw_type: int, status: str, is_on: bool
    ) -> None:
        assert one([row(type=raw_type, status=status)]).is_on is is_on

    def test_contact_status_text_for_type_4(self) -> None:
        assert one([row(type=4, status="{WEB_MSG_DC_OPEN}")]).status == "OPEN"

    def test_empty_status_is_none(self) -> None:
        assert one([row(type=4, status="")]).status is None

    @pytest.mark.parametrize(
        "raw_type", [pytest.param(48, id="type-48"), pytest.param(50, id="type-50")]
    )
    def test_power_and_energy_exposed_for_meter_types(self, raw_type: int) -> None:
        device = one(
            [
                row(
                    type=raw_type,
                    status="{WEB_MSG_PSM_POWER}\t10.5 {WEB_MSG_POWER_METER_ENERGY}\t3.25 "
                    "{WEB_MSG_POWER_METER_ENERGY_RECEIVED}\t9.0",
                )
            ]
        )
        assert (device.power_w, device.energy_kwh) == (10.5, 3.25)


class TestUnknownAndMalformed:
    def test_unknown_type_keeps_the_raw_number(self) -> None:
        device = one([row(type=999)])
        assert (device.type, device.type_raw) == (DeviceType.UNKNOWN, 999)
        assert isinstance(device.type_name, str)

    def test_unknown_type_as_string_keeps_the_raw_number(self) -> None:
        assert one([row(type="999")]).type_raw == 999

    def test_unknown_type_still_exposes_contact_status(self) -> None:
        assert one([row(type=999, status="{WEB_MSG_DC_OPEN}")]).status == "OPEN"

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param({}, id="empty-object"),
            pytest.param({"senrows": None}, id="null-list"),
            pytest.param({"senrows": "text"}, id="string-list"),
            pytest.param({"other": []}, id="other-list-name"),
            pytest.param(None, id="none"),
            pytest.param([], id="array-body"),
            pytest.param("text", id="string-body"),
        ],
    )
    def test_garbage_bodies_yield_no_devices(self, payload: Any) -> None:
        assert parse_device_rows(payload, "senrows") == []

    def test_non_object_rows_are_skipped(self) -> None:
        devices = parse_device_rows(
            {"senrows": [None, 5, "x", [], row(sid="ok")]}, "senrows"
        )
        assert [d.device_id for d in devices] == ["ok"]

    @pytest.mark.parametrize(
        "overrides",
        [
            pytest.param({"type": "abc"}, id="type-letters"),
            pytest.param({"type": None}, id="type-none"),
            pytest.param({"area": "x", "zone": None}, id="area-zone-garbage"),
            pytest.param({"rssi": 5}, id="rssi-int"),
            pytest.param({"status": None, "status_ex": None}, id="nulls"),
            pytest.param({"battery_ok": "maybe"}, id="flag-garbage"),
            pytest.param({"status": "{WEB_MSG_PSM_POWER} 1.2.3"}, id="malformed-power"),
        ],
    )
    def test_malformed_values_do_not_raise(self, overrides: dict[str, Any]) -> None:
        devices = parse_device_rows({"senrows": [row(**overrides)]}, "senrows")
        assert [d.device_id for d in devices] == ["dev-x"]

    def test_row_order_is_preserved(self) -> None:
        devices = parse_device_rows(
            {"senrows": [row(sid="b"), row(sid="a"), row(sid="c")]}, "senrows"
        )
        assert [d.device_id for d in devices] == ["b", "a", "c"]

    def test_parsing_does_not_mutate_the_input(self) -> None:
        payload = {"senrows": [row()]}
        before = json.dumps(payload, sort_keys=True)
        parse_device_rows(payload, "senrows")
        assert json.dumps(payload, sort_keys=True) == before


class TestLogRows:
    @pytest.fixture
    def entries(self) -> list[LogEntry]:
        return parse_log_rows(load(REAL, "logsGet"))

    def test_ten_rows_in_received_order(self, entries: list[LogEntry]) -> None:
        assert len(entries) == 10
        assert [e.time for e in entries[:2]] == [
            datetime(2000, 1, 1, 12, 0, 0, tzinfo=UTC),
            datetime(2000, 1, 1, 11, 59, 59, tzinfo=UTC),
        ]

    def test_device_row_has_area_and_zone_from_the_source(
        self, entries: list[LogEntry]
    ) -> None:
        entry = entries[1]
        assert (entry.area, entry.zone, entry.message) == (1, 20, "{LOG_MSG_TRIGGER}")

    def test_system_row_has_no_area_or_zone(self, entries: list[LogEntry]) -> None:
        entry = entries[2]
        assert (entry.area, entry.zone, entry.message) == (
            None,
            None,
            "{LOG_MSG_RESTORE}",
        )

    def test_raw_text_is_a_string(self, entries: list[LogEntry]) -> None:
        assert all(isinstance(e.raw_text, str) for e in entries)

    def test_synthetic_row_for_area_2(self) -> None:
        (entry,) = parse_log_rows(load(FULL, "logsGet"))
        assert (entry.area, entry.zone, entry.message) == (2, 1, "{LOG_MSG_TRIGGER}")
        assert entry.time == datetime(1970, 1, 1, 0, 0, 1, tzinfo=UTC)

    def test_legacy_synthetic_row_without_device_name(self) -> None:
        (entry,) = parse_log_rows(load("synthetic_xt2", "logsGet"))
        assert (entry.area, entry.zone, entry.message) == (1, 1, "{WEB_MSG_DC_OPEN}")
        assert entry.time is not None
        assert (entry.time.year, entry.time.month, entry.time.day, entry.time.hour) == (
            2026,
            12,
            15,
            10,
        )

    @pytest.mark.parametrize(
        ("source", "area", "zone"),
        [
            pytest.param("{WEB_MSG_DEVICE_AREA_ZONE}\t2\t7(Name)", 2, 7, id="tabs"),
            pytest.param(
                "{WEB_MSG_DEVICE_AREA_ZONE} 2 7(Name)", 2, 7, id="cleaned-spaces"
            ),
            pytest.param(
                "{WEB_MSG_DEVICE_AREA_ZONE}\t1\t500(A (b) c)",
                1,
                500,
                id="nested-parentheses",
            ),
            pytest.param("{WEB_MSG_DEVICE_AREA_ZONE}\t1\t3", 1, 3, id="no-name"),
            pytest.param("{LOG_MSG_ALARM}", None, None, id="system"),
            pytest.param("", None, None, id="empty"),
            pytest.param(
                "{WEB_MSG_DEVICE_AREA_ZONE}\tx\ty(z)", None, None, id="non-numeric"
            ),
        ],
    )
    def test_source_parsing(self, source: str, area: Any, zone: Any) -> None:
        (entry,) = parse_log_rows(
            {"logrows": [{"log_time": "1", "source": source, "msg": "m", "area": ""}]}
        )
        assert (entry.area, entry.zone) == (area, zone)

    @pytest.mark.parametrize(
        ("log_time", "expected"),
        [
            pytest.param(
                "946728000", datetime(2000, 1, 1, 12, tzinfo=UTC), id="epoch-string"
            ),
            pytest.param(
                946728000, datetime(2000, 1, 1, 12, tzinfo=UTC), id="epoch-int"
            ),
            pytest.param("abc", None, id="garbage"),
            pytest.param("", None, id="empty"),
            pytest.param(None, None, id="none"),
        ],
    )
    def test_time(self, log_time: Any, expected: datetime | None) -> None:
        (entry,) = parse_log_rows(
            {"logrows": [{"log_time": log_time, "msg": "m", "source": ""}]}
        )
        assert entry.time == expected

    def test_missing_time_key(self) -> None:
        (entry,) = parse_log_rows({"logrows": [{"msg": "m", "source": ""}]})
        assert (entry.time, entry.message) == (None, "m")

    def test_missing_msg_is_an_empty_message(self) -> None:
        (entry,) = parse_log_rows({"logrows": [{"log_time": "1", "source": ""}]})
        assert entry.message == ""

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param({}, id="empty-object"),
            pytest.param({"logrows": None}, id="null"),
            pytest.param({"logrows": "x"}, id="string"),
            pytest.param(None, id="none"),
            pytest.param([], id="array"),
        ],
    )
    def test_garbage_bodies_yield_no_entries(self, payload: Any) -> None:
        assert parse_log_rows(payload) == []

    def test_non_object_rows_are_skipped(self) -> None:
        entries = parse_log_rows(
            {"logrows": [None, 3, "x", {"log_time": "1", "msg": "ok", "source": ""}]}
        )
        assert [e.message for e in entries] == ["ok"]


class TestCoverageEdges:
    def test_row_without_any_id_is_skipped(self) -> None:
        raw = row()
        del raw["sid"]
        assert (
            parse_device_rows({"senrows": [raw, row(sid="ok")]}, "senrows")[0].device_id
            == "ok"
        )

    @pytest.mark.parametrize(
        ("value", "expected"),
        [pytest.param(True, True, id="true"), pytest.param(False, False, id="false")],
    )
    def test_bool_flag_values(self, value: bool, expected: bool) -> None:
        assert one([row(battery_ok=value)]).battery_ok is expected

    @pytest.mark.parametrize(
        "log_time",
        [
            pytest.param(10**20, id="epoch-overflow"),
            pytest.param(-(10**20), id="negative-overflow"),
            pytest.param(True, id="bool"),
            pytest.param("not a date", id="text"),
        ],
    )
    def test_unrepresentable_log_time_is_none(self, log_time: Any) -> None:
        (entry,) = parse_log_rows(
            {"logrows": [{"log_time": log_time, "msg": "m", "source": ""}]}
        )
        assert entry.time is None

    def test_iso_log_time(self) -> None:
        (entry,) = parse_log_rows(
            {"logrows": [{"log_time": "2026-12-15 10:00:00", "msg": "m", "source": ""}]}
        )
        assert entry.time is not None
        assert (entry.time.year, entry.time.hour) == (2026, 10)
