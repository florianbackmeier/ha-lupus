"""Helpers for the device platform tests: cover, climate, lock, button, device numbers."""

import asyncio
from collections.abc import Iterable
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.entity import device_identifier, unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import tick

SHUTTER = "syn-10"
THERMOSTAT = "syn-12"
METER = "syn-14"
NUKI = "syn-07"
IR = "syn-16"

SWITCH_DIMMER_POST = "/action/deviceSwitchDimmerPost"
HA_EXECUTE_POST = "/action/haExecutePost"
SHUTTER_POST = "/action/deviceEditShutterPost"
THERMO_POST = "/action/deviceEditThermoPost"
METER_POST = "/action/deviceEditMeterPost"
NUKI_CMD = "/action/nukiCmd"
UPIC_POST = "/action/deviceDoUPICPost"

ENABLED = pytest.mark.usefixtures("entity_registry_enabled_by_default")


def entity_id(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str, sid: str, key: str
) -> str:
    """The entity id registered for the device's data point (looked up by unique id)."""
    found = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, unique_id(entry.entry_id, sid, key)
    )
    assert found is not None, f"no {domain} entity for {sid} / {key}"
    return found


def has_key(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str, sid: str, key: str
) -> bool:
    return (
        er.async_get(hass).async_get_entity_id(
            domain, DOMAIN, unique_id(entry.entry_id, sid, key)
        )
        is not None
    )


def registered(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str, sid: str, key: str
) -> er.RegistryEntry:
    found = er.async_get(hass).async_get(entity_id(hass, entry, domain, sid, key))
    assert found is not None
    return found


def writes(panel: FakePanel) -> list[tuple[str, str, dict[str, str]]]:
    return [(w.method, w.endpoint, w.form) for w in panel.writes]


async def call(
    hass: HomeAssistant, domain: str, service: str, target: str, **data: Any
) -> None:
    await hass.services.async_call(
        domain, service, {"entity_id": target, **data}, blocking=True
    )


async def start_call(
    hass: HomeAssistant, domain: str, service: str, target: str, **data: Any
) -> asyncio.Task[None]:
    """Begin a service call that waits for a debounced write and let the entity react.

    The blocking call only returns once the write after the 500 ms debounce is done,
    and the test clock is frozen, so the call runs as a task until ``finish_call``.
    """
    # Not hass.async_create_task: block_till_done would wait for it and hang.
    task = asyncio.create_task(call(hass, domain, service, target, **data))
    for _ in range(50):
        await asyncio.sleep(0)
    return task


async def finish_call(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, task: asyncio.Task[None]
) -> None:
    """Let the debounce elapse and wait for the call (raises its error)."""
    await tick(hass, freezer, 1)
    await task


def device_of(hass: HomeAssistant, entry: MockConfigEntry, sid: str) -> str | None:
    device = dr.async_get(hass).async_get_device_by_identifier(
        device_identifier(entry.entry_id, sid), entry.entry_id
    )
    return None if device is None else device.id


def describe(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    domain: str,
    keys: Iterable[tuple[str, str]],
) -> list[dict[str, Any]]:
    """Registry facts and state of chosen (sid, key) entities, for syrupy snapshots.

    Used instead of ``snapshot_platform`` where a platform module is shared with
    other test files, so that their entities do not enter these snapshots.
    """
    out: list[dict[str, Any]] = []
    for sid, key in keys:
        reg = registered(hass, entry, domain, sid, key)
        state = hass.states.get(reg.entity_id)
        out.append(
            {
                "sid": sid,
                "key": key,
                "translation_key": reg.translation_key,
                "entity_category": reg.entity_category,
                "disabled_by": reg.disabled_by,
                "device_class": reg.device_class or reg.original_device_class,
                "unit": reg.unit_of_measurement,
                "capabilities": reg.capabilities,
                "state": None if state is None else state.state,
                "attributes": {} if state is None else dict(state.attributes),
            }
        )
    return out
