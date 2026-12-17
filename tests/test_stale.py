"""Stale devices: manual removal rules and automatic removal after absent polls."""

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus import async_remove_config_entry_device
from custom_components.lupus.identifiers import (
    camera_identifier,
    panel_identifier,
    unique_id,
)
from lupus import LupusConnectionError, LupusPanel
from lupus.testing import FakePanel

from .helpers import FULL, get_state, load, read_all_forms, unload
from .helpers_camera import serve_cameras
from .helpers_stale import (
    THRESHOLD,
    device_of,
    drop_device,
    empty_lists,
    entity_ids_of,
    poll,
    restore_devices,
    threshold,
)

LIGHT = "syn-08"
OUTLET = "syn-15"


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture(autouse=True)
def with_cameras_and_enabled_entities(
    fake_panel: FakePanel, entity_registry_enabled_by_default: None
) -> None:
    serve_cameras(fake_panel, 1, 2)


@pytest.fixture
def small_threshold() -> Iterator[None]:
    with threshold():
        yield


async def ready(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await load(hass, entry)
    await read_all_forms(hass, entry)


def camera_device(
    hass: HomeAssistant, entry: MockConfigEntry, slot: int
) -> dr.DeviceEntry | None:
    return dr.async_get(hass).async_get_device_by_identifier(
        camera_identifier(entry.entry_id, slot), entry.entry_id
    )


def panel_device(hass: HomeAssistant, entry: MockConfigEntry) -> dr.DeviceEntry | None:
    return dr.async_get(hass).async_get_device_by_identifier(
        panel_identifier(entry.entry_id), entry.entry_id
    )


def registered_unique_ids(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    return {
        e.unique_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }


@pytest.mark.parametrize(
    ("which", "allowed"),
    [
        pytest.param("panel", False, id="panel-device"),
        pytest.param("device", False, id="reported-device"),
        pytest.param("camera", False, id="reported-camera"),
    ],
)
async def test_a_device_the_panel_still_reports_cannot_be_removed(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, which: str, allowed: bool
) -> None:
    await ready(hass, mock_config_entry)
    device = {
        "panel": panel_device(hass, mock_config_entry),
        "device": device_of(hass, mock_config_entry, LIGHT),
        "camera": camera_device(hass, mock_config_entry, 1),
    }[which]
    assert device is not None

    assert (
        await async_remove_config_entry_device(hass, mock_config_entry, device)
        is allowed
    )
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "kind", [pytest.param("device", id="device"), pytest.param("camera", id="camera")]
)
async def test_a_device_the_panel_no_longer_reports_can_be_removed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    kind: str,
) -> None:
    await ready(hass, mock_config_entry)
    light = device_of(hass, mock_config_entry, LIGHT)
    camera = camera_device(hass, mock_config_entry, 2)
    assert light is not None
    assert camera is not None
    drop_device(fake_panel, LIGHT)
    serve_cameras(fake_panel, 1)
    await poll(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    target = {"device": light, "camera": camera}[kind]

    assert await async_remove_config_entry_device(hass, mock_config_entry, target)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_a_vanished_device_is_removed_after_the_threshold_of_polls(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    assert entity_ids_of(hass, mock_config_entry, LIGHT)
    drop_device(fake_panel, LIGHT)

    await poll(hass, mock_config_entry, THRESHOLD - 1)
    before = (
        device_of(hass, mock_config_entry, LIGHT),
        {
            get_state(hass, e).state
            for e in entity_ids_of(hass, mock_config_entry, LIGHT)
        },
    )
    await poll(hass, mock_config_entry)

    assert before[0] is not None
    assert before[1] == {"unavailable"}
    assert device_of(hass, mock_config_entry, LIGHT) is None
    assert unique_id(mock_config_entry.entry_id, LIGHT, "light") not in (
        registered_unique_ids(hass, mock_config_entry)
    )
    assert device_of(hass, mock_config_entry, OUTLET) is not None
    assert panel_device(hass, mock_config_entry) is not None
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_a_device_that_comes_back_in_time_resets_the_count(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    drop_device(fake_panel, LIGHT)
    await poll(hass, mock_config_entry, THRESHOLD - 1)
    restore_devices(fake_panel)
    await poll(hass, mock_config_entry)
    drop_device(fake_panel, LIGHT)
    await poll(hass, mock_config_entry, THRESHOLD - 1)

    assert device_of(hass, mock_config_entry, LIGHT) is not None
    await poll(hass, mock_config_entry)
    assert device_of(hass, mock_config_entry, LIGHT) is None
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("sid", "key"),
    [
        pytest.param(OUTLET, "outlet", id="outlet"),
        pytest.param(LIGHT, "light", id="light"),
    ],
)
@pytest.mark.usefixtures("small_threshold")
async def test_a_device_that_returns_after_removal_gets_its_entities_again(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
    key: str,
) -> None:
    await ready(hass, mock_config_entry)
    wanted = unique_id(mock_config_entry.entry_id, sid, key)
    drop_device(fake_panel, sid)
    await poll(hass, mock_config_entry, THRESHOLD)
    assert device_of(hass, mock_config_entry, sid) is None
    assert wanted not in registered_unique_ids(hass, mock_config_entry)

    restore_devices(fake_panel)
    await poll(hass, mock_config_entry, 2)
    await read_all_forms(hass, mock_config_entry)

    assert wanted in registered_unique_ids(hass, mock_config_entry)
    assert device_of(hass, mock_config_entry, sid) is not None
    states = {
        get_state(hass, e).state for e in entity_ids_of(hass, mock_config_entry, sid)
    }
    assert "unavailable" not in states
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_an_empty_device_list_counts_nothing_and_removes_nothing(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    before = {
        d.id
        for d in dr.async_entries_for_config_entry(
            dr.async_get(hass), mock_config_entry.entry_id
        )
    }
    empty_lists(fake_panel)

    await poll(hass, mock_config_entry, THRESHOLD * 4)

    after = {
        d.id
        for d in dr.async_entries_for_config_entry(
            dr.async_get(hass), mock_config_entry.entry_id
        )
    }
    assert after == before
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_an_empty_list_in_between_does_not_complete_a_count(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    drop_device(fake_panel, LIGHT)
    await poll(hass, mock_config_entry, THRESHOLD - 1)
    empty_lists(fake_panel)

    await poll(hass, mock_config_entry, THRESHOLD * 2)

    assert device_of(hass, mock_config_entry, LIGHT) is not None
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_failing_polls_do_not_count(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    drop_device(fake_panel, LIGHT)
    await poll(hass, mock_config_entry, THRESHOLD - 1)

    with patch.object(
        LupusPanel, "async_update_fast", side_effect=LupusConnectionError("down")
    ):
        await poll(hass, mock_config_entry, THRESHOLD * 3)

    assert device_of(hass, mock_config_entry, LIGHT) is not None
    await poll(hass, mock_config_entry)
    assert device_of(hass, mock_config_entry, LIGHT) is None
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_a_vanished_camera_is_removed_after_the_threshold(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    assert camera_device(hass, mock_config_entry, 2) is not None
    serve_cameras(fake_panel, 1)
    await read_all_forms(hass, mock_config_entry)

    await poll(hass, mock_config_entry, THRESHOLD - 1)
    still_there = camera_device(hass, mock_config_entry, 2)
    await poll(hass, mock_config_entry)

    assert still_there is not None
    assert camera_device(hass, mock_config_entry, 2) is None
    assert camera_device(hass, mock_config_entry, 1) is not None
    assert panel_device(hass, mock_config_entry) is not None
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_a_camera_that_comes_back_gets_its_entity_again(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    wanted = f"{mock_config_entry.entry_id}_cam2_camera"
    serve_cameras(fake_panel, 1)
    await read_all_forms(hass, mock_config_entry)
    await poll(hass, mock_config_entry, THRESHOLD)
    assert wanted not in registered_unique_ids(hass, mock_config_entry)

    serve_cameras(fake_panel, 1, 2)
    await read_all_forms(hass, mock_config_entry)
    await poll(hass, mock_config_entry)

    assert wanted in registered_unique_ids(hass, mock_config_entry)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_the_panel_device_and_other_entries_are_never_touched(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    other = MockConfigEntry(
        domain="other_integration", entry_id="01OTHERENTRY00000000000C"
    )
    other.add_to_hass(hass)
    foreign = dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("other_integration", "thing")}
    )
    await ready(hass, mock_config_entry)
    empty_lists(fake_panel)
    drop_device(fake_panel, LIGHT)

    await poll(hass, mock_config_entry, THRESHOLD * 3)

    assert panel_device(hass, mock_config_entry) is not None
    assert dr.async_get(hass).async_get(foreign.id) is not None
    await unload(hass, mock_config_entry)
