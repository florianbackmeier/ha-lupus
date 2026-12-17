"""Helpers shared by the platform tests: loading, time, FakePanel documents, lookups."""

import asyncio
import importlib.resources
import json
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.lupus.entity import device_identifier, panel_identifier
from lupus import clean_json_text
from lupus.testing import FakePanel

DEFAULT = "synthetic_xt2"
FULL = "synthetic_xt2_full"


async def load(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    options: Mapping[str, Any] | None = None,
) -> None:
    """Set the entry up and wait for the background slow refresh as well."""
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options=dict(options or {}))
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED


async def unload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float = 2
) -> None:
    """Advance the clock and let the due coordinator refreshes finish."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    # Loopback HTTP I/O is not awaited by block_till_done; the loop clock is frozen,
    # so only zero sleeps let the refresh task finish.
    for _ in range(200):
        await asyncio.sleep(0)


async def read_all_forms(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Run enough slow cycles (5 forms each) for every device form to be read."""
    for _ in range(8):
        await entry.runtime_data.slow.async_refresh()
    await hass.async_block_till_done()


def fixture_json(fixture: str, name: str) -> dict[str, Any]:
    path = importlib.resources.files("lupus.testing") / "fixtures" / fixture
    document: dict[str, Any] = json.loads(
        clean_json_text((path / f"{name}.txt").read_text())
    )
    return document


def panel_cond(
    fixture: str = DEFAULT,
    mode_a1: int = 0,
    mode_a2: int = 0,
    alarm_ex: int = 0,
    **updates: Any,
) -> dict[str, Any]:
    """A ``panelCondGet`` body shaped like the fixture's with the given values."""
    document = fixture_json(fixture, "panelCondGet")
    for area, mode in ((1, mode_a1), (2, mode_a2)):
        document["forms"][f"pcondform{area}"]["mode"] = str(mode)
        document["updates"][f"mode_a{area}"] = f"{{AREA_MODE_{mode}}}"
    document["updates"]["alarm_ex"] = alarm_ex
    document["updates"].update(updates)
    return document


MISSING = object()


def sensor_row(
    sid: str, device_type: int, area: int = 1, **fields: Any
) -> dict[str, Any]:
    """A ``senrows`` row cloned from the default fixture's first device."""
    row = dict(fixture_json(DEFAULT, "deviceListGet")["senrows"][0])
    row.update(
        sid=sid, type=device_type, area=area, zone=len(sid), name=f"Device {sid}"
    )
    row.update(fields)
    return {k: v for k, v in row.items() if v is not MISSING}


def set_sensors(
    panel: FakePanel,
    fixture: str = DEFAULT,
    *,
    update: Mapping[str, Mapping[str, Any]] | None = None,
    add: Sequence[Mapping[str, Any]] = (),
) -> None:
    """Serve ``deviceListGet`` with changed fields per sid and extra rows."""
    document = fixture_json(fixture, "deviceListGet")
    changes = update or {}
    document["senrows"] = [
        {**row, **changes.get(row.get("sid", row.get("id")), {})}
        for row in document["senrows"]
    ] + [dict(row) for row in add]
    panel.set_response("deviceListGet", document)


DEFAULT_LOG_ACTION = "{LOG_MSG_DEVICE_LB}"


def log_rows(*rows: tuple[str, str] | tuple[str, str, str]) -> dict[str, Any]:
    """A ``logsGet`` body from (time, msg[, action]) rows, newest first as listed."""
    return {
        "logrows": [
            {
                "log_time": time,
                "area": "1",
                "mode": "{AREA_MODE_0}",
                "action": (action or (DEFAULT_LOG_ACTION,))[0],
                "user": "",
                "source": "{WEB_MSG_DEVICE_AREA_ZONE}\t1\t1(Device 1)",
                "device_type": "{D_TYPE_4}",
                "msg": msg,
            }
            for time, msg, *action in rows
        ]
    }


async def save_options(
    hass: HomeAssistant, entry: MockConfigEntry, **changes: Any
) -> None:
    """Save options through the options flow (which reloads a loaded entry)."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["data_schema"] is not None
    submitted = result["data_schema"]({}) | changes
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], submitted
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)


def entries(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str
) -> list[er.RegistryEntry]:
    registry = er.async_get(hass)
    return [
        e
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.domain == domain
    ]


def registry_entry(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    domain: str,
    key: str | None,
    sid: str | None = None,
) -> er.RegistryEntry:
    """The entity of the panel (``sid`` None) or one device with ``translation_key``."""
    identifier = (
        panel_identifier(entry.entry_id)
        if sid is None
        else device_identifier(entry.entry_id, sid)
    )
    device = dr.async_get(hass).async_get_device_by_identifier(
        identifier, entry.entry_id
    )
    assert device is not None, f"no device {identifier}"
    matches = [
        e
        for e in entries(hass, entry, domain)
        if e.translation_key == key and e.device_id == device.id
    ]
    assert matches, f"no {domain} {key!r} for {identifier}"
    return matches[0]


def has_entity(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    domain: str,
    key: str | None,
    sid: str | None = None,
) -> bool:
    device = dr.async_get(hass).async_get_device_by_identifier(
        panel_identifier(entry.entry_id)
        if sid is None
        else device_identifier(entry.entry_id, sid),
        entry.entry_id,
    )
    return device is not None and any(
        e.translation_key == key and e.device_id == device.id
        for e in entries(hass, entry, domain)
    )


def state_of(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    domain: str,
    key: str | None,
    sid: str | None = None,
) -> str:
    registered = registry_entry(hass, entry, domain, key, sid)
    state = hass.states.get(registered.entity_id)
    assert state is not None, f"{registered.entity_id} has no state"
    return state.state


def translation_keys(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str
) -> set[str]:
    return {
        e.translation_key
        for e in entries(hass, entry, domain)
        if e.translation_key is not None
    }


def assert_translated(domain: str, keys: set[str]) -> None:
    """Every key has a ``name`` in both shipped translation files."""
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    assert keys, f"no translation keys registered for {domain}"
    for language in ("en", "de"):
        entity = json.loads((folder / f"{language}.json").read_text())["entity"]
        missing = {k for k in keys if "name" not in entity.get(domain, {}).get(k, {})}
        assert not missing, (
            f"{language}.json lacks entity.{domain}.<key>.name for {missing}"
        )


def get_state(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, f"{entity_id} has no state"
    return state
