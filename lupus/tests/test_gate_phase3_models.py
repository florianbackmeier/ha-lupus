"""Phase 3 gate fixes: DeviceType names, LogEntry.action/category, Device.active/version."""

from __future__ import annotations

import json
from typing import Any

import pytest

import lupus
from lupus import clean_json_text
from lupus.models import Device, DeviceType, LogEntry
from lupus.parsers import parse_device_rows, parse_log_rows
from lupus.testing.fake_panel import FIXTURES_DIR

REAL = "XT2_0.0.3.5L"


def load(fixture: str, endpoint: str) -> dict[str, Any]:
    text = (FIXTURES_DIR / fixture / f"{endpoint}.txt").read_text()
    body: dict[str, Any] = json.loads(clean_json_text(text))
    return body


def log_body(action: str | None, msg: str) -> dict[str, Any]:
    row: dict[str, Any] = {"log_time": "1", "source": "", "msg": msg, "area": ""}
    if action is not None:
        row["action"] = action
    return {"logrows": [row]}


def dev_row(**overrides: Any) -> dict[str, Any]:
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


class TestDeviceTypeNames:
    @pytest.mark.parametrize(
        ("raw", "name"),
        [
            pytest.param(17, "KEYPAD_OUTDOOR", id="17-keypad-outdoor"),
            pytest.param(37, "KEYPAD", id="37-keypad"),
            pytest.param(22, "STATUS_INDICATOR", id="22-mini-siren-status-indicator"),
            pytest.param(45, "SIREN_INDOOR", id="45-indoor-siren"),
            pytest.param(23, "SIREN", id="23-unchanged"),
            pytest.param(46, "SIREN_OUTDOOR", id="46-unchanged"),
            pytest.param(4, "DOOR_CONTACT", id="4-unchanged"),
            pytest.param(93, "SHOCK", id="93-unchanged"),
        ],
    )
    def test_enum_name_for_raw_number(self, raw: int, name: str) -> None:
        assert DeviceType.from_raw(raw).name == name

    @pytest.mark.parametrize(
        ("raw", "label"),
        [
            pytest.param(17, "keypad outdoor", id="17"),
            pytest.param(37, "keypad", id="37"),
            pytest.param(22, "status indicator", id="22"),
            pytest.param(45, "siren indoor", id="45"),
        ],
    )
    def test_parsed_type_name_follows_the_enum(self, raw: int, label: str) -> None:
        device = parse_device_rows({"senrows": [dev_row(type=raw)]}, "senrows")[0]
        assert (device.type_raw, device.type_name) == (raw, label)


class TestLogCategory:
    def test_log_category_is_exported_with_lowercase_values(self) -> None:
        category = lupus.LogCategory
        assert [(m.name, m.value) for m in category] == [
            (n, n.lower())
            for n in (
                "ALARM",
                "ARM",
                "DISARM",
                "TAMPER",
                "CONTACT",
                "BATTERY",
                "POWER",
                "OTHER",
            )
        ]
        assert "LogCategory" in lupus.__all__

    def test_existing_constructor_still_works_with_defaults(self) -> None:
        entry = LogEntry(time=None, area=1, zone=5, message="x", raw_text="x")
        assert entry.action == ""
        assert entry.category is lupus.LogCategory.OTHER

    @pytest.mark.parametrize(
        ("index", "action", "category"),
        [
            pytest.param(0, "{LOG_MSG_SYS_FAULT}", "battery", id="fault-dev-lb"),
            pytest.param(1, "{LOG_MSG_DEVICE_LB}", "battery", id="device-lb-trigger"),
            pytest.param(2, "{LOG_MSG_SYS_FAULT}", "other", id="fault-restore"),
            pytest.param(3, "{LOG_MSG_SYS_FAULT}", "other", id="gsm-not-ready"),
            pytest.param(4, "{LOG_MSG_SYS_FAULT}", "other", id="gsm-zb-not-ready"),
            pytest.param(5, "{LOG_MSG_INIT}", "other", id="init"),
            pytest.param(6, "{LOG_MSG_UNINIT}", "other", id="uninit"),
            pytest.param(7, "{LOG_MSG_REQ_REBOOT}", "other", id="reboot"),
            pytest.param(8, "{LOG_MSG_DEVICE_SWITCH_OFF}", "other", id="switch-off"),
            pytest.param(9, "{LOG_MSG_DEVICE_SWITCH_ON}", "other", id="switch-on"),
        ],
    )
    def test_real_capture_rows(self, index: int, action: str, category: str) -> None:
        entry = parse_log_rows(load(REAL, "logsGet"))[index]
        assert (entry.action, entry.category) == (action, category)

    @pytest.mark.parametrize(
        ("action", "msg", "category"),
        [
            pytest.param("{LOG_MSG_DISARM}", "{LOG_MSG_WEB}", "disarm", id="disarm"),
            pytest.param("{LOG_MSG_ARM}", "{LOG_MSG_WEB}", "arm", id="arm-not-disarm"),
            pytest.param("{LOG_MSG_ALARM}", "{LOG_MSG_TRIGGER}", "alarm", id="alarm"),
            pytest.param("", "{LOG_MSG_TRIGGER}", "alarm", id="trigger-msg-only"),
            pytest.param(
                "{LOG_MSG_TAMPER}", "{LOG_MSG_TRIGGER}", "tamper", id="tamper"
            ),
            pytest.param("", "{WEB_MSG_DC_OPEN}", "contact", id="dc-open"),
            pytest.param("", "{WEB_MSG_DC_CLOSE}", "contact", id="dc-close"),
            pytest.param(
                "{LOG_MSG_BATTERY}", "{LOG_MSG_TRIGGER}", "battery", id="battery"
            ),
            pytest.param(
                "{LOG_MSG_DEVICE_LB}", "{LOG_MSG_TRIGGER}", "battery", id="lb-not-alarm"
            ),
            pytest.param(
                "{LOG_MSG_AC_LOST}", "{LOG_MSG_TRIGGER}", "power", id="ac-action"
            ),
            pytest.param("", "{LOG_MSG_AC_FAIL}", "power", id="ac-msg"),
            pytest.param(
                "{LOG_MSG_SOMETHING_NEW}", "{LOG_MSG_ODD}", "other", id="unknown"
            ),
            pytest.param("", "", "other", id="empty"),
        ],
    )
    def test_synthetic_rows(self, action: str, msg: str, category: str) -> None:
        (entry,) = parse_log_rows(log_body(action, msg))
        assert (entry.action, entry.category) == (action, category)

    def test_action_wins_over_message(self) -> None:
        (entry,) = parse_log_rows(log_body("{LOG_MSG_ARM}", "{LOG_MSG_TRIGGER}"))
        assert entry.category == "arm"

    def test_missing_action_key_gives_empty_action_and_msg_classification(self) -> None:
        (entry,) = parse_log_rows(log_body(None, "{WEB_MSG_DC_OPEN}"))
        assert (entry.action, entry.category) == ("", "contact")


class TestDeviceActiveAndVersion:
    @pytest.mark.parametrize(
        ("overrides", "active"),
        [
            pytest.param({"status_ex": "0"}, False, id="zero"),
            pytest.param({"status_ex": ""}, False, id="empty"),
            pytest.param({"status_ex": "1"}, True, id="one"),
            pytest.param({"status_ex": "2"}, True, id="other-nonzero"),
            pytest.param({"status_ex": "{WEB_MSG_PSS_ON}"}, True, id="token"),
        ],
    )
    def test_active_from_status_ex(
        self, overrides: dict[str, Any], active: bool
    ) -> None:
        (device,) = parse_device_rows({"senrows": [dev_row(**overrides)]}, "senrows")
        assert device.active is active

    def test_active_is_none_when_status_ex_absent(self) -> None:
        row = dev_row()
        del row["status_ex"]
        (device,) = parse_device_rows({"senrows": [row]}, "senrows")
        assert device.active is None

    @pytest.mark.parametrize(
        ("overrides", "version"),
        [
            pytest.param({"ver": "SVGS5"}, "SVGS5", id="value"),
            pytest.param({"ver": ""}, None, id="empty"),
            pytest.param({}, None, id="missing"),
        ],
    )
    def test_version_from_ver(
        self, overrides: dict[str, Any], version: str | None
    ) -> None:
        (device,) = parse_device_rows({"senrows": [dev_row(**overrides)]}, "senrows")
        assert device.version == version

    def test_real_capture_door_contacts_are_inactive_without_version(self) -> None:
        body = load(REAL, "deviceListGet")
        contacts = [
            d
            for d in parse_device_rows(body, "senrows")
            if d.type is DeviceType.DOOR_CONTACT
        ]
        assert len(contacts) == 3
        assert [(d.active, d.version) for d in contacts] == [(False, None)] * 3

    def test_real_capture_versions_match_raw_ver(self) -> None:
        body = load(REAL, "deviceListGet")
        expected = {r["sid"]: (r.get("ver") or None) for r in body["senrows"]}
        devices = parse_device_rows(body, "senrows")
        assert {d.device_id: d.version for d in devices} == expected
        assert {d.version for d in devices} >= {"SVGS5", None}

    def test_device_constructor_defaults_keep_old_call_sites_working(self) -> None:
        names = set(Device.__dataclass_fields__)
        assert {"active", "version"} <= names
