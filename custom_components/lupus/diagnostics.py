"""Diagnostics with redaction: no credentials, names, camera URLs or the system form."""

from dataclasses import asdict, fields
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from lupus.models import Device

from . import LupusConfigEntry

REDACTED_ENTRY_KEYS = {"host", "username", "password", "code"}
# Substrings of device row keys that identify people, places or credentials.
SENSITIVE_PARTS = ("name", "phone", "url", "token", "pass", "user", "key", "mail")


def _device(device: Device) -> dict[str, Any]:
    # Not asdict(): it cannot copy the read-only ``raw`` mapping.
    record = {
        field.name: getattr(device, field.name)
        for field in fields(device)
        if field.name not in ("raw", "type")
    }
    record["type"] = device.type_raw
    record["name"] = "**REDACTED**"
    raw = {
        key: ("**REDACTED**" if any(p in key.lower() for p in SENSITIVE_PARTS) else value)
        for key, value in device.raw.items()
    }
    record["raw"] = raw
    return record


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: LupusConfigEntry
) -> dict[str, Any]:
    """Return what a maintainer needs to reproduce a problem, and nothing private."""
    data = entry.runtime_data
    panel = data.panel
    status = panel.status
    return {
        "entry": {
            "version": entry.version,
            "minor_version": entry.minor_version,
            "domain": entry.domain,
            "data": async_redact_data(dict(entry.data), REDACTED_ENTRY_KEYS),
            "options": async_redact_data(dict(entry.options), REDACTED_ENTRY_KEYS),
        },
        "panel": None if status is None else asdict(status),
        "areas": [
            {"area": a.area, "mode": int(a.mode), "triggered": a.triggered}
            for a in ([] if status is None else status.areas)
        ],
        "devices": {
            device_id: _device(device) for device_id, device in panel.devices.items()
        },
        "cameras": [
            {
                "slot": camera.slot,
                "name": "**REDACTED**",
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
        "pending": [f"{subject}/{attribute}" for subject, attribute in panel.pending],
    }


def _coordinator(coordinator: Any) -> dict[str, Any]:
    return {
        "last_update_success": coordinator.last_update_success,
        "update_interval": str(coordinator.update_interval),
    }
