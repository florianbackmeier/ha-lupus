"""merge_device_lists, merge_form, assign_logs (API reference §4.2, §9)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lupus import clean_json_text
from lupus.merge import assign_logs, merge_device_lists, merge_form
from lupus.models import Device, DeviceType, LogEntry
from lupus.parsers import parse_device_rows, parse_edit_form
from lupus.testing.fake_panel import FIXTURES_DIR

REAL = "XT2_0.0.3.5L"
FULL = "synthetic_xt2_full"
T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def load(fixture: str, endpoint: str) -> Any:
    text = (FIXTURES_DIR / fixture / f"{endpoint}.txt").read_text()
    return json.loads(clean_json_text(text))


def lists(fixture: str) -> list[list[Device]]:
    out = [
        parse_device_rows(load(fixture, "deviceListGet"), "senrows"),
        parse_device_rows(load(fixture, "deviceListPSSGet"), "pssrows"),
    ]
    if (FIXTURES_DIR / fixture / "deviceListUPICGet.txt").exists():
        out.append(parse_device_rows(load(fixture, "deviceListUPICGet"), "upicrows"))
    return out


def make(device_id: str = "d1", **overrides: Any) -> Device:
    base: dict[str, Any] = {
        "device_id": device_id,
        "name": "Name",
        "area": 1,
        "zone": 5,
        "type": DeviceType.from_raw(4),
        "type_raw": 4,
        "type_name": "door_contact",
        "rssi": 5,
        "reachable": True,
        "battery_ok": None,
        "tamper_ok": None,
        "cond_ok": None,
        "bypass": None,
        "bypass_tamper": None,
        "status": None,
        "is_on": None,
        "alarm": None,
        "power_w": None,
        "energy_kwh": None,
    }
    return Device(**(base | overrides))


def entry(
    area: int | None,
    zone: int | None,
    message: str,
    seconds: int | None = 0,
) -> LogEntry:
    time = None if seconds is None else T0 + timedelta(seconds=seconds)
    return LogEntry(time=time, area=area, zone=zone, message=message, raw_text=message)


class TestDeviceFieldDefault:
    def test_logmsg_defaults_to_none(self) -> None:
        assert make().logmsg is None

    def test_logmsg_is_compared_and_hashed(self) -> None:
        assert make(logmsg="a") != make(logmsg="b")
        assert len({make(logmsg="a"), make(logmsg="b")}) == 2

    def test_logmsg_is_last_field(self) -> None:
        assert replace(make(), logmsg="x").logmsg == "x"


class TestMergeDeviceListsRules:
    def test_empty(self) -> None:
        assert merge_device_lists() == {}
        assert merge_device_lists([], []) == {}

    def test_insertion_order_is_first_appearance(self) -> None:
        merged = merge_device_lists(
            [make("b"), make("a")], [make("c"), make("a")], [make("d")]
        )
        assert list(merged) == ["b", "a", "c", "d"]

    @pytest.mark.parametrize(
        ("earlier", "later", "expected"),
        [
            pytest.param({"status": "x"}, {"status": None}, "x", id="none-keeps"),
            pytest.param({"status": "x"}, {"status": "y"}, "y", id="value-replaces"),
            pytest.param({"status": None}, {"status": "y"}, "y", id="fills-gap"),
            pytest.param(
                {"status": "x"}, {"status": ""}, "", id="empty-string-is-not-none"
            ),
        ],
    )
    def test_status_fieldwise(
        self, earlier: dict[str, Any], later: dict[str, Any], expected: str
    ) -> None:
        merged = merge_device_lists([make(**earlier)], [make(**later)])
        assert merged["d1"].status == expected

    @pytest.mark.parametrize(
        "field",
        [
            "battery_ok",
            "tamper_ok",
            "cond_ok",
            "bypass",
            "bypass_tamper",
            "is_on",
            "alarm",
        ],
    )
    @pytest.mark.parametrize(
        ("earlier", "later", "expected"),
        [
            pytest.param(True, None, True, id="true-kept"),
            pytest.param(False, None, False, id="false-kept"),
            pytest.param(None, False, False, id="false-fills"),
            pytest.param(True, False, False, id="false-overrides-true"),
        ],
    )
    def test_optional_bools(
        self, field: str, earlier: bool | None, later: bool | None, expected: bool
    ) -> None:
        first: dict[str, Any] = {field: earlier}
        second: dict[str, Any] = {field: later}
        merged = merge_device_lists([make(**first)], [make(**second)])
        assert getattr(merged["d1"], field) is expected

    def test_power_and_energy_fill_from_later(self) -> None:
        merged = merge_device_lists([make()], [make(power_w=24.5, energy_kwh=1.5)])
        assert (merged["d1"].power_w, merged["d1"].energy_kwh) == (24.5, 1.5)

    def test_power_is_kept_when_later_is_none(self) -> None:
        merged = merge_device_lists([make(power_w=3.0)], [make()])
        assert merged["d1"].power_w == 3.0

    def test_later_scalar_overrides(self) -> None:
        merged = merge_device_lists(
            [make(name="old", zone=1)], [make(name="new", zone=2)]
        )
        assert (merged["d1"].name, merged["d1"].zone) == ("new", 2)

    def test_raw_is_updated_with_later_keys_winning(self) -> None:
        merged = merge_device_lists(
            [make(raw={"a": 1, "b": 2})], [make(raw={"b": 3, "c": 4})]
        )
        assert dict(merged["d1"].raw) == {"a": 1, "b": 3, "c": 4}

    def test_inputs_are_not_mutated(self) -> None:
        first, second = make(raw={"a": 1}), make(raw={"b": 2}, power_w=1.0)
        merge_device_lists([first], [second])
        assert dict(first.raw) == {"a": 1}
        assert first.power_w is None
        assert dict(second.raw) == {"b": 2}

    @pytest.mark.parametrize(
        ("earlier", "later", "rssi", "reachable"),
        [
            pytest.param(
                (6, True),
                (None, True),
                6,
                True,
                id="later-without-rssi-keeps-reachable",
            ),
            pytest.param(
                (None, False),
                (None, True),
                None,
                False,
                id="later-without-rssi-keeps-unreachable",
            ),
            pytest.param(
                (6, True),
                (None, False),
                6,
                True,
                id="later-without-rssi-cannot-make-unreachable",
            ),
            pytest.param(
                (None, False), (4, True), 4, True, id="later-rssi-makes-reachable"
            ),
            pytest.param((6, True), (3, True), 3, True, id="later-rssi-wins"),
        ],
    )
    def test_reachable_follows_later_rssi(
        self,
        earlier: tuple[int | None, bool],
        later: tuple[int | None, bool],
        rssi: int | None,
        reachable: bool,
    ) -> None:
        merged = merge_device_lists(
            [make(rssi=earlier[0], reachable=earlier[1])],
            [make(rssi=later[0], reachable=later[1])],
        )
        assert (merged["d1"].rssi, merged["d1"].reachable) == (rssi, reachable)

    def test_three_lists_apply_in_order(self) -> None:
        merged = merge_device_lists(
            [make(status="a")], [make(status="b")], [make(status=None, name="c")]
        )
        assert (merged["d1"].status, merged["d1"].name) == ("b", "c")


class TestMergeRealCapture:
    @pytest.fixture
    def parts(self) -> list[list[Device]]:
        return lists(REAL)

    def test_ids_and_order_follow_senrows(self, parts: list[list[Device]]) -> None:
        merged = merge_device_lists(*parts)
        assert list(merged) == [d.device_id for d in parts[0]]
        assert len(merged) == 23

    def test_pss_devices_keep_senrows_rssi_and_reachability(
        self, parts: list[list[Device]]
    ) -> None:
        senrows = {d.device_id: d for d in parts[0]}
        merged = merge_device_lists(*parts)
        pss_ids = [d.device_id for d in parts[1]]
        assert pss_ids
        assert [(merged[i].rssi, merged[i].reachable) for i in pss_ids] == [
            (senrows[i].rssi, senrows[i].reachable) for i in pss_ids
        ]

    def test_power_comes_from_pss(self, parts: list[list[Device]]) -> None:
        merged = merge_device_lists(*parts)
        pss = {d.device_id: d for d in parts[1]}
        with_power = [i for i, d in pss.items() if d.power_w is not None]
        assert with_power
        assert [merged[i].power_w for i in with_power] == [
            pss[i].power_w for i in with_power
        ]
        assert merged["dev-16"].power_w == 24.5

    def test_is_on_is_kept_from_senrows_unless_pss_decides(
        self, parts: list[list[Device]]
    ) -> None:
        senrows = {d.device_id: d for d in parts[0]}
        pss = {d.device_id: d for d in parts[1]}
        merged = merge_device_lists(*parts)
        expected = {
            i: (pss[i].is_on if pss[i].is_on is not None else senrows[i].is_on)
            for i in pss
        }
        assert {i: merged[i].is_on for i in pss} == expected
        assert merged["dev-15"].is_on is True

    def test_non_pss_devices_are_unchanged(self, parts: list[list[Device]]) -> None:
        pss_ids = {d.device_id for d in parts[1]}
        merged = merge_device_lists(*parts)
        assert [
            merged[d.device_id] for d in parts[0] if d.device_id not in pss_ids
        ] == [d for d in parts[0] if d.device_id not in pss_ids]

    def test_raw_contains_pss_only_keys(self, parts: list[list[Device]]) -> None:
        merged = merge_device_lists(*parts)
        assert "consumer_id" in merged["dev-15"].raw
        assert "consumer_id" not in parts[0][14].raw


class TestMergeSyntheticFull:
    def test_all_three_lists_merge(self) -> None:
        parts = lists(FULL)
        merged = merge_device_lists(*parts)
        expected_ids = list(dict.fromkeys(d.device_id for part in parts for d in part))
        assert list(merged) == expected_ids
        assert "syn-16" in merged
        assert len(parts) == 3

    def test_pss_power_and_senrows_rssi(self) -> None:
        parts = lists(FULL)
        merged = merge_device_lists(*parts)
        senrows = {d.device_id: d for d in parts[0]}
        assert merged["syn-14"].power_w == 120.0
        assert merged["syn-14"].rssi == senrows["syn-14"].rssi == 7
        assert merged["syn-14"].reachable is True

    def test_upic_only_device_is_added_as_is(self) -> None:
        parts = lists(FULL)
        merged = merge_device_lists(*parts)
        upic = {d.device_id: d for d in parts[2]}
        assert merged["syn-16"] == upic["syn-16"]
        assert dict(merged["syn-16"].raw) == dict(upic["syn-16"].raw)


class TestParseEditForm:
    @pytest.mark.parametrize(
        ("fixture", "endpoint", "key"),
        [
            pytest.param(REAL, "deviceEditGet__dev-15", "ssform", id="real-ssform"),
            pytest.param(
                REAL, "deviceEditGet__dev-1", "ssform", id="real-ssform-dev-1"
            ),
            pytest.param(
                FULL, "deviceEditThermoGet__syn-12", "thermoform", id="thermo"
            ),
            pytest.param(FULL, "deviceEditMeterGet__syn-14", "meterform", id="meter"),
            pytest.param(
                FULL, "deviceEditShutterGet__syn-10", "shutterform", id="shutter"
            ),
        ],
    )
    def test_returns_the_form_dict(self, fixture: str, endpoint: str, key: str) -> None:
        body = load(fixture, endpoint)
        assert dict(parse_edit_form(body)) == body["forms"][key]

    def test_real_form_has_known_keys(self) -> None:
        form = parse_edit_form(load(REAL, "deviceEditGet__dev-15"))
        assert (form["sname"], form["stype"], form["szone"]) == ("Device 15", 24, 32)

    def test_ssform_is_preferred_over_other_forms(self) -> None:
        body = {"forms": {"other": {"x": 1}, "ssform": {"y": 2}}}
        assert dict(parse_edit_form(body)) == {"y": 2}

    def test_first_dict_when_no_ssform(self) -> None:
        body = {"forms": {"note": "text", "a": {"x": 1}, "b": {"y": 2}}}
        assert dict(parse_edit_form(body)) == {"x": 1}

    @pytest.mark.parametrize(
        "body",
        [
            pytest.param(None, id="none"),
            pytest.param("text", id="str"),
            pytest.param(5, id="int"),
            pytest.param([], id="list"),
            pytest.param({}, id="empty"),
            pytest.param({"forms": None}, id="forms-none"),
            pytest.param({"forms": []}, id="forms-list"),
            pytest.param({"forms": {}}, id="forms-empty"),
            pytest.param({"forms": {"ssform": "nope"}}, id="ssform-not-dict"),
            pytest.param({"forms": {"a": "x", "b": 3}}, id="no-dict-values"),
            pytest.param({"updates": {"id2": "x"}}, id="no-forms"),
        ],
    )
    def test_garbage_gives_empty(self, body: Any) -> None:
        assert dict(parse_edit_form(body)) == {}


class TestMergeForm:
    def test_adds_missing_keys_only(self) -> None:
        device = make(raw={"name": "list", "zone": 1})
        merged = merge_form(device, {"name": "form", "extra": 7})
        assert dict(merged.raw) == {"name": "list", "zone": 1, "extra": 7}

    def test_list_value_wins_even_when_falsy(self) -> None:
        device = make(raw={"bypass": 0, "tag": ""})
        merged = merge_form(device, {"bypass": 1, "tag": "t"})
        assert dict(merged.raw) == {"bypass": 0, "tag": ""}

    def test_returns_new_device_without_mutation(self) -> None:
        device = make(raw={"a": 1})
        merged = merge_form(device, {"b": 2})
        assert merged is not device
        assert dict(device.raw) == {"a": 1}

    def test_typed_fields_unchanged(self) -> None:
        device = make(name="N", status="s", raw={})
        merged = merge_form(device, {"name": "form", "sname": "form", "status": "x"})
        assert replace(merged, raw={}) == device

    def test_empty_form_keeps_raw(self) -> None:
        device = make(raw={"a": 1})
        assert dict(merge_form(device, {}).raw) == {"a": 1}

    def test_real_ssform_on_real_device(self) -> None:
        device = merge_device_lists(*lists(REAL))["dev-15"]
        form = parse_edit_form(load(REAL, "deviceEditGet__dev-15"))
        merged = merge_form(device, form)
        assert {k: merged.raw[k] for k in device.raw} == dict(device.raw)
        assert merged.raw["sname"] == "Device 15"
        assert merged.raw["sresp_24hr"] == 5

    def test_thermo_form_keys_are_added(self) -> None:
        device = make(raw={})
        form = parse_edit_form(load(FULL, "deviceEditThermoGet__syn-12"))
        merged = merge_form(device, form)
        assert dict(merged.raw) == {"thermo_offset": 5, "thermo_setpoint": 2100}


class TestStatusExAuthorityInMerge:
    """A token-only PSS is_on must not override one decided by senrows status_ex."""

    @pytest.mark.parametrize(
        ("status_ex", "pss_status", "expected"),
        [
            pytest.param("1", "{WEB_MSG_PSS_OFF}", True, id="status_ex-on-pss-off"),
            pytest.param("0", "{WEB_MSG_PSS_ON}", False, id="status_ex-off-pss-on"),
        ],
    )
    def test_senrows_status_ex_beats_pss_token(
        self, status_ex: str, pss_status: str, expected: bool
    ) -> None:
        sen = [make("p1", is_on=expected, raw={"status_ex": status_ex})]
        pss = [make("p1", is_on=not expected, raw={"status": pss_status})]
        assert merge_device_lists(sen, pss)["p1"].is_on is expected

    @pytest.mark.parametrize(
        ("pss_status", "expected"),
        [
            pytest.param("{WEB_MSG_PSS_ON}", True, id="pss-on"),
            pytest.param("{WEB_MSG_PSS_OFF}", False, id="pss-off"),
        ],
    )
    def test_without_senrows_status_ex_the_later_value_still_wins(
        self, pss_status: str, expected: bool
    ) -> None:
        sen = make(
            "p1", type_raw=66, is_on=not expected, raw={"status": "{WEB_MSG_DIMMER_ON}"}
        )
        pss = make("p1", is_on=expected, raw={"status": pss_status})
        assert merge_device_lists([sen], [pss])["p1"].is_on is expected

    def test_later_status_ex_still_overrides(self) -> None:
        sen = make("p1", is_on=True, raw={"status_ex": "1"})
        later = make("p1", is_on=False, raw={"status_ex": "0"})
        assert merge_device_lists([sen], [later])["p1"].is_on is False

    def test_authority_applies_to_is_on_only(self) -> None:
        sen = make("p1", power_w=1.0, is_on=True, raw={"status_ex": "1"})
        pss = make("p1", power_w=9.0, is_on=False, raw={"status": "x"})
        merged = merge_device_lists([sen], [pss])["p1"]
        assert (merged.is_on, merged.power_w) == (True, 9.0)


class TestAssignLogs:
    def test_sets_logmsg_by_area_and_zone(self) -> None:
        devices = {"a": make("a", area=1, zone=5), "b": make("b", area=2, zone=5)}
        result = assign_logs(devices, [entry(2, 5, "hello")])
        assert (result["a"].logmsg, result["b"].logmsg) == (None, "hello")

    @pytest.mark.parametrize(
        ("entries", "expected"),
        [
            pytest.param(
                [entry(1, 5, "old", 0), entry(1, 5, "new", 10), entry(1, 5, "mid", 5)],
                "new",
                id="newest-time-wins-regardless-of-order",
            ),
            pytest.param(
                [entry(1, 5, "new", 10), entry(1, 5, "mid", 5), entry(1, 5, "old", 0)],
                "new",
                id="newest-first-order",
            ),
            pytest.param(
                [entry(1, 5, "first", 3), entry(1, 5, "second", 3)],
                "first",
                id="tie-first-in-received-order",
            ),
            pytest.param(
                [entry(1, 5, "undated", None), entry(1, 5, "dated", 0)],
                "dated",
                id="undated-loses-to-dated-even-when-first",
            ),
            pytest.param(
                [entry(1, 5, "dated", 0), entry(1, 5, "undated", None)],
                "dated",
                id="undated-loses-to-dated-when-last",
            ),
            pytest.param(
                [
                    entry(1, 5, "u1", None),
                    entry(1, 5, "u2", None),
                    entry(1, 5, "u3", None),
                ],
                "u3",
                id="only-undated-last-in-order-wins",
            ),
        ],
    )
    def test_newest_row_per_area_and_zone_wins(
        self, entries: list[LogEntry], expected: str
    ) -> None:
        devices = {"a": make("a", area=1, zone=5)}
        assert assign_logs(devices, entries)["a"].logmsg == expected

    def test_newest_is_decided_per_area_and_zone(self) -> None:
        devices = {"a": make("a", area=1, zone=5), "b": make("b", area=1, zone=6)}
        result = assign_logs(
            devices,
            [entry(1, 6, "b-new", 9), entry(1, 5, "a-old", 1), entry(1, 5, "a-new", 2)],
        )
        assert (result["a"].logmsg, result["b"].logmsg) == ("a-new", "b-new")

    @pytest.mark.parametrize(
        "ignored",
        [
            pytest.param(entry(None, 5, "m"), id="area-none"),
            pytest.param(entry(1, None, "m"), id="zone-none"),
            pytest.param(entry(None, None, "m"), id="both-none"),
            pytest.param(entry(1, 6, "m"), id="unknown-zone"),
            pytest.param(entry(2, 5, "m"), id="unknown-area"),
        ],
    )
    def test_unmatched_entries_are_ignored(self, ignored: LogEntry) -> None:
        devices = {"a": make("a", area=1, zone=5, logmsg="old")}
        result = assign_logs(devices, [ignored])
        assert result["a"].logmsg == "old"

    def test_ignored_entry_does_not_hide_earlier_match(self) -> None:
        devices = {"a": make("a", area=1, zone=5)}
        result = assign_logs(devices, [entry(1, 5, "keep"), entry(None, None, "sys")])
        assert result["a"].logmsg == "keep"

    def test_existing_logmsg_is_replaced_by_match(self) -> None:
        devices = {"a": make("a", area=1, zone=5, logmsg="old")}
        assert assign_logs(devices, [entry(1, 5, "new")])["a"].logmsg == "new"

    def test_inputs_untouched_and_new_dict(self) -> None:
        devices = {"a": make("a", area=1, zone=5)}
        entries = [entry(1, 5, "x")]
        result = assign_logs(devices, entries)
        assert result is not devices
        assert devices["a"].logmsg is None
        assert len(entries) == 1
        assert list(result) == ["a"]

    def test_empty_inputs(self) -> None:
        assert assign_logs({}, []) == {}
        devices = {"a": make("a")}
        assert assign_logs(devices, []) == devices

    def test_real_capture_logs_reach_devices(self) -> None:
        devices = merge_device_lists(*lists(REAL))
        entries = [e for e in _parse_logs(load(REAL, "logsGet")) if e.area is not None]
        assert entries
        result = assign_logs(devices, entries)
        wanted: dict[tuple[int | None, int | None], str] = {}
        newest_first = sorted(
            (e for e in entries if e.time is not None),
            key=lambda e: e.time,  # type: ignore[arg-type,return-value]
            reverse=True,
        )
        for e in newest_first:
            wanted.setdefault((e.area, e.zone), e.message)
        got = {
            (d.area, d.zone): d.logmsg for d in result.values() if d.logmsg is not None
        }
        assert got
        assert all(wanted[key] == msg for key, msg in got.items())


def _parse_logs(body: Any) -> list[LogEntry]:
    from lupus.parsers import parse_log_rows

    return parse_log_rows(body)
