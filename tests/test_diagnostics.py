"""Diagnostics: content, redaction (secrets are planted), and one whole-dict snapshot."""

import importlib
import json
import re
from collections.abc import Mapping
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.code import hash_code
from lupus.testing import FakePanel

from .conftest import PASSWORD, USERNAME, entry_data
from .helpers import FULL, load, log_rows, read_all_forms, registry_entry, set_sensors

CAMERA_URL = "http://camuser:camsecret@192.0.2.55:8080/video.cgi?pw=camsecret"
CAMERA_NAME = "Garden camera"
PHONE = "+4915112345678"
PLANTED_PASSWORD = "s3cret-pass"
PLANTED_USERNAME = "lupus-user"
CODE = "4711"
ID2 = "123456 / ZM:0123456789ABCDEF"
NOTIFY_PHONE = "+4915155500011"
NOTIFY_MAIL = "owner.private@example.org"
STATUS_IP = "192.0.2.77"
# Row keys the library redaction names as identifying; every one is planted on syn-01.
IDENTIFYING_KEYS = (
    "id2",
    "tag",
    "bind_device_tag",
    "send_notify",
    "dio52_str0",
    "dio52_str1",
    "serial",
    "uid",
    "mac",
    "imei",
    "iccid",
    "addr",
    "tel1",
    "tel2",
    "mobile1",
    "number1",
    "sms1",
    "contact1",
    "receiver1",
)
PLANTED_ROW = {
    "id2": ID2,
    "tag": "front door",
    "bind_device_tag": "tag-77",
    "send_notify": f"{NOTIFY_PHONE},{NOTIFY_MAIL}",
    "dio52_str0": "str-0",
    "dio52_str1": "str-1",
    "serial": "SN-998877",
    "uid": "uid-445566",
    "mac": "00:11:22:33:44:55",
    "imei": "356938035643809",
    "iccid": "8949000000000000001",
    "addr": "Example Street 1",
    "tel1": "+4915199999991",
    "tel2": "+4915199999992",
    "mobile1": "+4915199999993",
    "number1": "+4915199999994",
    "sms1": "+4915199999995",
    "contact1": "Jane Example",
    "receiver1": "Jane Example",
    "status": f"linked to {STATUS_IP}",
}
TOP_LEVEL = {
    "entry",
    "panel",
    "areas",
    "devices",
    "cameras",
    "coordinators",
    "pending",
}


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
async def planted(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> tuple[MockConfigEntry, str]:
    """A loaded entry whose stored values and panel data contain recognisable secrets."""
    fake_panel.set_response(
        "ipcamGet",
        {
            "forms": {
                "ipcamform": {
                    "url1": CAMERA_URL,
                    "name1": CAMERA_NAME,
                    "type1": 2,
                    "digest_auth1": 1,
                    "proxy1": 1,
                }
            }
        },
    )
    set_sensors(
        fake_panel,
        FULL,
        update={
            "syn-01": {
                "phone1": PHONE,
                "token1": "tok-abc-123",
                "user_name": "Alice Example",
                **PLANTED_ROW,
            }
        },
    )
    code_hash = hash_code(CODE)
    entry = MockConfigEntry(
        domain=mock_config_entry.domain,
        entry_id=mock_config_entry.entry_id,
        title=mock_config_entry.title,
        data={
            **mock_config_entry.data,
            "username": PLANTED_USERNAME,
            "password": PLANTED_PASSWORD,
        },
    )
    # The FakePanel only accepts the credentials it was started with.
    fake_panel.username = PLANTED_USERNAME
    fake_panel.password = PLANTED_PASSWORD
    await load(hass, entry, {"code": code_hash})
    await read_all_forms(hass, entry)
    return entry, code_hash


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MockConfigEntry
) -> dict[str, Any]:
    """Import late so a missing module fails each test, not collection."""
    module = importlib.import_module("custom_components.lupus.diagnostics")
    result: dict[str, Any] = await module.async_get_config_entry_diagnostics(
        hass, entry
    )
    return result


def device_records(devices: Any) -> list[Mapping[str, Any]]:
    """The device entries whether the diagnostics use a list or a mapping by id."""
    return list(getattr(devices, "values", lambda: devices)())


async def test_diagnostics_are_serialisable_and_have_sections(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    json.dumps(diagnostics)
    assert set(diagnostics) >= TOP_LEVEL


async def test_diagnostics_hold_no_secret(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    planted: tuple[MockConfigEntry, str],
) -> None:
    entry, code_hash = planted
    dumped = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    host = fake_panel.host
    salt = code_hash.split("$")[0]
    for secret in (
        PLANTED_PASSWORD,
        PLANTED_USERNAME,
        '"' + PASSWORD + '"',
        USERNAME + '"',
        host,
        host.split(":")[0],
        code_hash,
        salt,
        CODE,
        CAMERA_URL,
        "camsecret",
        "192.0.2.55",
        CAMERA_NAME,
        PHONE,
        "tok-abc-123",
        "Alice Example",
        "Device 1",
        "sysform",
        "auto_logout",
    ):
        assert secret not in dumped, secret


async def test_entry_section(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    section = (await async_get_config_entry_diagnostics(hass, entry))["entry"]
    assert section["version"] == entry.version
    assert section["domain"] == "lupus"
    for key in ("host", "username", "password"):
        assert section["data"][key] == REDACTED
    assert section["options"]["code"] == REDACTED


async def test_panel_areas_and_coordinators(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert {
        "mode_a1",
        "mode_a2",
        "alarm_ex",
        "rssi",
        "reachable",
    } <= set(diagnostics["panel"])
    assert diagnostics["areas"]
    assert diagnostics["coordinators"]["fast"]["last_update_success"] is True
    assert diagnostics["coordinators"]["slow"]["last_update_success"] is True
    assert "update_interval" in diagnostics["coordinators"]["fast"]
    assert "update_interval" in diagnostics["coordinators"]["slow"]
    assert len(diagnostics["pending"]) == 0


async def test_devices_keep_technical_fields_and_redact_identifying_ones(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    records = device_records(diagnostics["devices"])
    assert len(records) == len(entry.runtime_data.panel.devices)
    for record in records:
        assert {
            "type_raw",
            "type_name",
            "area",
            "zone",
            "reachable",
            "rssi",
            "status",
            "is_on",
            "alarm",
            "raw",
        } <= set(record)
        assert record["name"] == REDACTED
        assert record["raw"]["name"] == REDACTED
        assert record["raw"].get("sname", REDACTED) == REDACTED
    flagged = [r for r in records if r["raw"].get("phone1") is not None]
    assert flagged
    assert all(r["raw"]["phone1"] == REDACTED for r in flagged)
    assert all(r["raw"]["token1"] == REDACTED for r in flagged)
    assert all(r["raw"]["user_name"] == REDACTED for r in flagged)


async def test_cameras_only_expose_flags(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    cameras = (await async_get_config_entry_diagnostics(hass, entry))["cameras"]
    assert len(cameras) == 1
    camera = cameras[0]
    assert camera["slot"] == 1
    assert camera["type"] == 2
    assert camera["proxy"] is True
    assert camera["digest_auth"] is True
    assert "url" not in camera
    assert camera.get("name", REDACTED) == REDACTED


async def test_diagnostics_snapshot(
    hass: HomeAssistant,
    planted: tuple[MockConfigEntry, str],
    freezer: FrozenDateTimeFactory,
    snapshot: SnapshotAssertion,
) -> None:
    entry, _ = planted
    assert await async_get_config_entry_diagnostics(hass, entry) == snapshot


async def diagnostic_devices(
    hass: HomeAssistant, entry: MockConfigEntry
) -> dict[str, Any]:
    devices: dict[str, Any] = (await async_get_config_entry_diagnostics(hass, entry))[
        "devices"
    ]
    return devices


async def test_device_keys_are_stable_placeholders(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    first = await diagnostic_devices(hass, entry)
    second = await diagnostic_devices(hass, entry)

    assert len(first) == len(entry.runtime_data.panel.devices)
    assert all(re.fullmatch(r"dev-\d+", key) for key in first)
    assert list(first) == list(second)
    assert first == second
    assert {record["device_id"] for record in first.values()} == set(first)
    assert all(record["device_id"] == key for key, record in first.items())


async def test_no_real_device_id_survives_anywhere(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    dumped = json.dumps(await async_get_config_entry_diagnostics(hass, entry))

    for device_id in entry.runtime_data.panel.devices:
        assert device_id not in dumped


@pytest.mark.parametrize("key", [*IDENTIFYING_KEYS, "sid"])
async def test_identifying_row_keys_are_redacted(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str], key: str
) -> None:
    entry, _ = planted
    records = (await diagnostic_devices(hass, entry)).values()
    planted_record = next(r for r in records if "tel1" in r["raw"])

    assert planted_record["raw"][key] == REDACTED
    assert {r["raw"][key] for r in records if key in r["raw"]} == {REDACTED}


@pytest.mark.parametrize(
    "secret",
    [
        pytest.param(ID2, id="id2"),
        pytest.param("0123456789ABCDEF", id="zm-token"),
        pytest.param(NOTIFY_PHONE, id="notify-phone"),
        pytest.param(NOTIFY_MAIL, id="notify-mail"),
        pytest.param("+4915199999991", id="tel1"),
        pytest.param(STATUS_IP, id="ipv4-in-status"),
        pytest.param("00:11:22:33:44:55", id="mac"),
        pytest.param("Jane Example", id="contact"),
        pytest.param("SN-998877", id="serial"),
    ],
)
async def test_planted_values_never_reach_the_output(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str], secret: str
) -> None:
    entry, _ = planted

    assert secret not in json.dumps(
        await async_get_config_entry_diagnostics(hass, entry)
    )


async def test_value_scanning_covers_the_status_text(
    hass: HomeAssistant, planted: tuple[MockConfigEntry, str]
) -> None:
    entry, _ = planted
    records = (await diagnostic_devices(hass, entry)).values()
    planted_record = next(r for r in records if "tel1" in r["raw"])

    assert STATUS_IP not in str(planted_record["status"])


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        pytest.param("{LOG_MSG_DEVICE_LB}", "{LOG_MSG_DEVICE_LB}", id="template-kept"),
        pytest.param("{WEB_MSG_ARMED_AWAY}", "{WEB_MSG_ARMED_AWAY}", id="template-2"),
        pytest.param("Alice opened the door", REDACTED, id="free-text"),
        pytest.param("{LOG_MSG} Alice", REDACTED, id="template-plus-text"),
        pytest.param("{log_msg_lower}", REDACTED, id="lower-case-braces"),
        pytest.param("+4915112345678", REDACTED, id="phone-number"),
    ],
)
async def test_the_last_log_action_is_kept_only_as_a_message_template(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    action: str,
    expected: str,
) -> None:
    fake_panel.set_response("logsGet", log_rows(("2026-01-01 10:00:00", "m", action)))
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    devices = device_records(await diagnostic_devices(hass, mock_config_entry))

    actions = [d["last_log"]["action"] for d in devices if d.get("last_log")]
    assert actions
    assert set(actions) == {expected}


async def test_pending_requests_use_the_device_placeholder_not_the_raw_id(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    """The panel accepts both writes but never applies them, so both stay pending."""
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    fake_panel.write_result(1, times=2)
    outlet = registry_entry(hass, mock_config_entry, "switch", None, "syn-15")
    area = registry_entry(hass, mock_config_entry, "alarm_control_panel", "area_1")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": outlet.entity_id}, blocking=True
    )
    await hass.services.async_call(
        "alarm_control_panel",
        "alarm_arm_away",
        {"entity_id": area.entity_id},
        blocking=True,
    )

    diagnostics = await async_get_config_entry_diagnostics(hass, mock_config_entry)

    pending = diagnostics["pending"]
    others = [item for item in pending if item != "area:1/mode"]
    assert "area:1/mode" in pending
    assert len(others) == 1
    assert re.fullmatch(r"dev-\d+/is_on", others[0])
    assert "syn-15" not in json.dumps(diagnostics)


PINNED_PEM = "-----BEGIN CERTIFICATE-----\nMIIBPINNEDPEMBODY0123456789\n-----END CERTIFICATE-----\n"


async def test_a_pinned_certificate_is_redacted_and_its_text_appears_nowhere(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    entry = MockConfigEntry(
        domain="lupus",
        entry_id="01LUPUSPINNEDENTRY0000000D",
        data=entry_data(fake_panel.host) | {"certificate": PINNED_PEM},
    )
    await load(hass, entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["entry"]["data"]["certificate"] == REDACTED
    dumped = json.dumps(diagnostics, default=str)
    assert "PINNEDPEMBODY" not in dumped
    assert "BEGIN CERTIFICATE" not in dumped
