"""Diagnostics: content, redaction (secrets are planted), and one whole-dict snapshot."""

import importlib
import json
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

from .conftest import PASSWORD, USERNAME
from .helpers import FULL, load, read_all_forms, set_sensors

CAMERA_URL = "http://camuser:camsecret@192.0.2.55:8080/video.cgi?pw=camsecret"
CAMERA_NAME = "Garden camera"
PHONE = "+4915112345678"
PLANTED_PASSWORD = "s3cret-pass"
PLANTED_USERNAME = "lupus-user"
CODE = "4711"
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
