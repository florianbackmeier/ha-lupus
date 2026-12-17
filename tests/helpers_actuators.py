"""Helpers for the switch, number and light platform tests."""

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .helpers import fixture_json, registry_entry

EXEC = "/action/haExecutePost"
DIMMER = "/action/deviceSwitchDimmerPost"
EDIT_POST = "/action/deviceEditPost"
ACTUATOR_PLATFORMS = [Platform.SWITCH, Platform.NUMBER, Platform.LIGHT]

# synthetic_xt2_full: (area, zone) of the actuators.
SWITCH_SID = "syn-15"  # type 53, area 2 zone 4, off
DIMMER_SID = "syn-08"  # type 66, area 1 zone 6, on, level 80
HUE_SID = "syn-09"  # type 74, area 2 zone 3, on, level 60
SWITCH_AZ = "a=2&z=4"
DIMMER_AZ = "a=1&z=6"
HUE_AZ = "a=2&z=3"


def only_actuators() -> Iterator[None]:
    """Fixture body: forward only the actuator platforms."""
    with patch("custom_components.lupus.PLATFORMS", ACTUATOR_PLATFORMS):
        yield


def writes(panel: FakePanel) -> list[tuple[str, str, dict[str, str]]]:
    return [(w.method, w.endpoint, w.form) for w in panel.writes]


def exec_write(az: str, rest: str) -> tuple[str, str, dict[str, str]]:
    """The exact ``haExecutePost`` request (API reference 6)."""
    return ("POST", EXEC, {"exec": f"{az}&{rest}"})


def eid(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    domain: str,
    key: str | None,
    sid: str,
) -> str:
    return registry_entry(hass, entry, domain, key, sid).entity_id


def set_form(panel: FakePanel, sid: str, **extra: Any) -> None:
    """Serve the fixture's settings form of ``sid`` plus ``extra`` fields."""
    document = fixture_json("synthetic_xt2_full", f"deviceEditGet__{sid}")
    document["forms"]["ssform"].update(extra)
    panel.set_response("deviceEditGet", document, device_id=sid)


def preregister(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    domain: str,
    sid: str,
    key: str,
    object_id: str,
) -> str:
    """Create the registry entry up front so a restore cache can name its entity."""
    created = er.async_get(hass).async_get_or_create(
        domain,
        "lupus",
        unique_id(entry.entry_id, sid, key),
        config_entry=entry,
        suggested_object_id=object_id,
    )
    return created.entity_id


def add_switch(panel: FakePanel, sid: str, device_type: int, zone: int) -> None:
    """Add a type 24/48/53 row (cloned from ``syn-15``) to ``deviceListPSSGet``."""
    document = fixture_json("synthetic_xt2_full", "deviceListPSSGet")
    template = next(r for r in document["pssrows"] if r["id"] == SWITCH_SID)
    document["pssrows"].append(
        {
            **template,
            "id": sid,
            "type": device_type,
            "type_f": f"{{D_TYPE_{device_type}}}",
            "area": 1,
            "zone": zone,
            "name": f"Switch {sid}",
        }
    )
    panel.set_response("deviceListPSSGet", document)


async def advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, rounds: int = 4
) -> None:
    """Tick one second per round without ``async_block_till_done``, which would wait
    forever on a service call still queued behind ``PARALLEL_UPDATES = 1``."""
    for _ in range(rounds):
        freezer.tick(timedelta(seconds=1))
        async_fire_time_changed(hass)
        for _ in range(200):
            await asyncio.sleep(0)


RESPONSE_FIELDS = {
    "sresp_button_123": "sresp_panic",
    "sresp_button_456": "sresp_fire",
    "sresp_button_789": "sresp_medical",
    "sresp_emergency": "sresp_emergency",
    "sresp_button_1": "sresp_button_1",
    "sresp_button_2": "sresp_button_2",
    "sresp_button_3": "sresp_button_3",
    "sresp_button_4": "sresp_button_4",
}
# Option key -> value written to the panel (device-mapping 5, slice 7).
COMMON_OPTIONS = {
    "burglar": 5,
    "smoke": 6,
    "medical": 7,
    "water": 8,
    "silent": 9,
    "panic": 10,
    "emergency": 11,
    "fire": 12,
    "co": 13,
    "emergency_silent": 15,
    "gas": 18,
    "heat": 19,
    **{f"sensor_event_{n}": 99 + n for n in range(1, 17)},
    **{f"scene_{n}": 149 + n for n in range(1, 17)},
}
OPTION_SETS = {
    "sresp_button_123": {"doorbell": 3, **COMMON_OPTIONS},
    "sresp_emergency": {"doorbell": 3, **COMMON_OPTIONS},
    "sresp_button_456": COMMON_OPTIONS,
    "sresp_button_789": COMMON_OPTIONS,
    **{f"sresp_button_{n}": {"no_answer": 0, **COMMON_OPTIONS} for n in range(1, 5)},
}
# Values of syn-01's form in the response tests (the full fixture has none).
RESPONSE_FORM = {
    "sresp_panic": 10,
    "sresp_fire": 12,
    "sresp_medical": 7,
    "sresp_emergency": 11,
    "sresp_button_1": 0,
}
