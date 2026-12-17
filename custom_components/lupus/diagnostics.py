"""Diagnostics with redaction: no credentials, names, camera URLs or the system form."""

import re
from dataclasses import asdict, fields
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from lupus.models import Device
from lupus.redaction import Redactor

from . import LupusConfigEntry

REDACTED = "**REDACTED**"
REDACTED_ENTRY_KEYS = {"host", "username", "password", "code", "certificate"}
# Substrings of device row keys that identify people, places, hardware or credentials.
SENSITIVE_PARTS = (
    "name",
    "phone",
    "url",
    "token",
    "pass",
    "user",
    "key",
    "mail",
    "tel",
    "mobile",
    "number",
    "sms",
    "contact",
    "receiver",
    "tag",
    "notify",
    "dio52_str",
    "serial",
    "uid",
    "mac",
    "imei",
    "iccid",
    "addr",
)
# Radio addresses are hardware identifiers; they appear as ids and as ``<id> / ZM:<addr>``.
SENSITIVE_KEYS = frozenset({"id", "id2", "sid"})


def _clean(value: Any, redactor: Redactor) -> Any:
    """Scan free text for IPs, MACs, e-mails, phone numbers and radio addresses."""
    return redactor.redact(value) if isinstance(value, str) else value


_TEMPLATE = re.compile(r"\{[A-Z0-9_]+\}")


def _template(action: str) -> str:
    # Panels send message templates; anything else could hold a user's own words.
    return action if _TEMPLATE.fullmatch(action) else REDACTED


def _device(device: Device, redactor: Redactor) -> dict[str, Any]:
    # Not asdict(): it cannot copy the read-only ``raw`` mapping.
    record = {
        field.name: _clean(getattr(device, field.name), redactor)
        for field in fields(device)
        if field.name not in ("raw", "type", "readings", "last_log", "ir_modes", "responses")
    }
    # Readings are numbers; the log row's text embeds names, so only its shape is kept.
    record["readings"] = dict(device.readings)
    # The labels of IR modes are the owner's own words; only their numbers are kept.
    record["ir_modes"] = sorted(device.ir_modes)
    record["responses"] = dict(device.responses)
    record["last_log"] = (
        None
        if device.last_log is None
        else {
            "category": device.last_log.category.value,
            "action": _template(device.last_log.action),
            "area": device.last_log.area,
            "zone": device.last_log.zone,
        }
    )
    record["device_id"] = redactor.add_identifier(device.device_id)
    record["type"] = device.type_raw
    record["name"] = REDACTED
    record["raw"] = {
        key: REDACTED
        if key.lower() in SENSITIVE_KEYS
        or any(part in key.lower() for part in SENSITIVE_PARTS)
        else _clean(value, redactor)
        for key, value in device.raw.items()
    }
    return record


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LupusConfigEntry
) -> dict[str, Any]:
    """Return what a maintainer needs to reproduce a problem, and nothing private."""
    data = entry.runtime_data
    panel = data.panel
    status = panel.status
    redactor = Redactor()
    # Register every id first, so a device's text also hides the ids of its neighbours.
    placeholders = {
        device_id: redactor.add_identifier(device_id)
        for device_id in sorted(panel.devices)
    }
    entry_data = async_redact_data(dict(entry.data), REDACTED_ENTRY_KEYS)
    if "device_ids" in entry_data:
        entry_data["device_ids"] = [
            redactor.add_identifier(device_id) for device_id in entry_data["device_ids"]
        ]
    return {
        "entry": {
            "version": entry.version,
            "minor_version": entry.minor_version,
            "domain": entry.domain,
            "data": entry_data,
            "options": async_redact_data(dict(entry.options), REDACTED_ENTRY_KEYS),
        },
        "panel": None if status is None else asdict(status),
        "areas": [
            {"area": a.area, "mode": int(a.mode), "triggered": a.triggered}
            for a in ([] if status is None else status.areas)
        ],
        "devices": {
            placeholders[device_id]: _device(device, redactor)
            for device_id, device in sorted(panel.devices.items())
        },
        "cameras": [
            {
                "slot": camera.slot,
                "name": REDACTED,
                "type": camera.type,
                "digest_auth": camera.digest_auth,
                "proxy": camera.proxy,
            }
            for camera in panel.cameras
        ],
        "coordinators": {
            "fast": _coordinator(data.fast),
            "slow": _coordinator(data.slow),
        },
        "pending": [
            f"{placeholders.get(subject, subject)}/{attribute}"
            for subject, attribute in panel.pending
        ],
    }


def _coordinator(coordinator: Any) -> dict[str, Any]:
    return {
        "last_update_success": coordinator.last_update_success,
        "update_interval": str(coordinator.update_interval),
    }
