"""Stale devices: manual removal rules and automatic removal after absent polls."""

import logging
from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus import async_remove_config_entry_device
from custom_components.lupus.identifiers import (
    camera_identifier,
    device_identifier,
    panel_identifier,
    unique_id,
)
from custom_components.lupus.stale import StaleDevices, may_remove
from lupus import LupusConnectionError, LupusPanel
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import FULL, get_state, load, read_all_forms, set_sensors, unload
from .helpers_camera import ipcam_form, serve_cameras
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


def unique_ids_of(hass: HomeAssistant, entry: MockConfigEntry, sid: str) -> set[str]:
    registry = er.async_get(hass)
    return {registry.entities[e].unique_id for e in entity_ids_of(hass, entry, sid)}


def no_errors(caplog: pytest.LogCaptureFixture) -> bool:
    return not [r for r in caplog.records if r.levelno >= logging.ERROR] and (
        "unique id" not in caplog.text.lower()
    )


@pytest.mark.usefixtures("small_threshold")
async def test_a_device_missing_for_one_poll_returns_without_errors_or_changes(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await ready(hass, mock_config_entry)
    before = registered_unique_ids(hass, mock_config_entry)
    caplog.clear()

    drop_device(fake_panel, LIGHT, OUTLET)
    await poll(hass, mock_config_entry)
    restore_devices(fake_panel)
    await poll(hass, mock_config_entry, 2)
    await read_all_forms(hass, mock_config_entry)

    assert registered_unique_ids(hass, mock_config_entry) == before
    assert no_errors(caplog)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_a_camera_missing_for_one_poll_returns_without_errors_or_changes(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await ready(hass, mock_config_entry)
    before = registered_unique_ids(hass, mock_config_entry)
    caplog.clear()

    serve_cameras(fake_panel, 1)
    await read_all_forms(hass, mock_config_entry)
    await poll(hass, mock_config_entry)
    serve_cameras(fake_panel, 1, 2)
    await read_all_forms(hass, mock_config_entry)
    await poll(hass, mock_config_entry, 2)

    assert registered_unique_ids(hass, mock_config_entry) == before
    assert no_errors(caplog)
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "sid",
    [
        pytest.param(OUTLET, id="outlet-with-extras"),
        pytest.param("syn-01", id="door-contact"),
    ],
)
@pytest.mark.usefixtures("small_threshold")
async def test_a_removed_device_that_returns_gets_every_entity_again(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    sid: str,
) -> None:
    await ready(hass, mock_config_entry)
    before = unique_ids_of(hass, mock_config_entry, sid)
    assert len(before) > 1
    drop_device(fake_panel, sid)
    await poll(hass, mock_config_entry, THRESHOLD)
    assert device_of(hass, mock_config_entry, sid) is None

    restore_devices(fake_panel)
    await poll(hass, mock_config_entry, 2)
    await read_all_forms(hass, mock_config_entry)

    assert unique_ids_of(hass, mock_config_entry, sid) == before


@pytest.mark.usefixtures("small_threshold")
async def test_a_removed_camera_that_returns_gets_every_entity_again(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    before = unique_ids_of(hass, mock_config_entry, "cam2")
    assert before
    serve_cameras(fake_panel, 1)
    await read_all_forms(hass, mock_config_entry)
    await poll(hass, mock_config_entry, THRESHOLD)
    assert camera_device(hass, mock_config_entry, 2) is None

    serve_cameras(fake_panel, 1, 2)
    await read_all_forms(hass, mock_config_entry)
    await poll(hass, mock_config_entry)

    assert unique_ids_of(hass, mock_config_entry, "cam2") == before


@pytest.mark.parametrize(
    ("which", "expected"),
    [
        pytest.param("devices", False, id="devices-incomplete"),
        pytest.param("cameras", False, id="cameras-incomplete"),
        pytest.param("none", True, id="all-complete"),
    ],
)
def test_may_remove_waits_for_complete_device_and_camera_lists(
    which: str, expected: bool
) -> None:
    panel = SimpleNamespace(
        devices={},
        cameras=(),
        devices_complete=which != "devices",
        cameras_complete=which != "cameras",
        has_fast_devices=True,
    )

    assert may_remove("entry", panel, {("lupus", "entry_gone")}) is expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "incomplete",
    [
        pytest.param({"has_fast_devices": False}, id="a-fast-list-went-empty"),
        pytest.param({"devices_complete": False}, id="upic-list-not-read"),
        pytest.param({"cameras_complete": False}, id="camera-list-not-read"),
    ],
)
async def test_stale_update_counts_nothing_while_a_guard_fails(
    hass: HomeAssistant, incomplete: dict[str, bool]
) -> None:
    """With a failing guard nothing is counted, so removal needs the full count after."""
    entry = MockConfigEntry(domain=DOMAIN, entry_id="stale-entry")
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={device_identifier(entry.entry_id, "gone")},
    )
    state = {
        "devices": {},
        "cameras": (),
        "has_fast_devices": True,
        "devices_complete": True,
        "cameras_complete": True,
    }
    stale = StaleDevices(hass, entry.entry_id)

    with threshold():
        guarded = SimpleNamespace(**(state | incomplete))
        for _ in range(THRESHOLD * 3):
            stale.update(guarded)  # type: ignore[arg-type]
        assert registry.async_get(device.id) is not None

        healthy = SimpleNamespace(**state)
        for _ in range(THRESHOLD - 1):
            stale.update(healthy)  # type: ignore[arg-type]
        assert registry.async_get(device.id) is not None
        stale.update(healthy)  # type: ignore[arg-type]

    assert registry.async_get(device.id) is None


@pytest.mark.usefixtures("small_threshold")
async def test_a_sensor_list_that_went_empty_removes_nothing(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    before = {
        d.id
        for d in dr.async_entries_for_config_entry(
            dr.async_get(hass), mock_config_entry.entry_id
        )
    }
    fake_panel.set_response("deviceListGet", {"senrows": []})

    await poll(hass, mock_config_entry, THRESHOLD * 3)

    after = {
        d.id
        for d in dr.async_entries_for_config_entry(
            dr.async_get(hass), mock_config_entry.entry_id
        )
    }
    assert after == before
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("endpoint", "sid", "camera"),
    [
        pytest.param("ipcamGet", None, 2, id="camera-list-never-read"),
        pytest.param("deviceListUPICGet", "syn-16", None, id="upic-list-never-read"),
    ],
)
@pytest.mark.usefixtures("small_threshold")
async def test_a_list_that_failed_from_the_start_removes_nothing_and_blocks_manual_removal(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    endpoint: str,
    sid: str | None,
    camera: int | None,
) -> None:
    """After a restart the registry still lists the camera or IR device."""
    await ready(hass, mock_config_entry)
    fake_panel.fail_endpoint(endpoint, 500, times=1000)
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    target = (
        device_of(hass, mock_config_entry, sid)
        if sid
        else camera_device(hass, mock_config_entry, camera or 0)
    )
    assert target is not None

    await poll(hass, mock_config_entry, THRESHOLD * 3)

    still = (
        device_of(hass, mock_config_entry, sid)
        if sid
        else camera_device(hass, mock_config_entry, camera or 0)
    )
    assert still is not None
    assert not await async_remove_config_entry_device(hass, mock_config_entry, still)
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("small_threshold")
async def test_automatic_removal_raises_no_deprecation_warning(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await ready(hass, mock_config_entry)
    drop_device(fake_panel, LIGHT)
    caplog.clear()

    await poll(hass, mock_config_entry, THRESHOLD)

    assert device_of(hass, mock_config_entry, LIGHT) is None
    assert "deprecat" not in caplog.text.lower()
    assert no_errors(caplog)
    await unload(hass, mock_config_entry)


async def test_removal_is_refused_without_raising_when_the_entry_is_not_loaded(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    device = device_of(hass, mock_config_entry, LIGHT)
    assert device is not None
    drop_device(fake_panel, LIGHT)
    await poll(hass, mock_config_entry)
    await unload(hass, mock_config_entry)

    allowed = await async_remove_config_entry_device(hass, mock_config_entry, device)

    assert allowed is False


@pytest.mark.parametrize(
    "domain_of_entity",
    [
        pytest.param("camera", id="camera"),
        pytest.param("binary_sensor", id="binary-sensor"),
        pytest.param("sensor", id="sensor"),
        pytest.param("event", id="event"),
    ],
)
@pytest.mark.usefixtures("small_threshold")
async def test_an_entity_removed_by_hand_is_created_again_at_the_next_poll(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    domain_of_entity: str,
) -> None:
    await ready(hass, mock_config_entry)
    registry = er.async_get(hass)
    victim = next(
        e
        for e in er.async_entries_for_config_entry(registry, mock_config_entry.entry_id)
        if e.domain == domain_of_entity
        and ("_syn-" in e.unique_id or "_cam" in e.unique_id)
    )
    unique = victim.unique_id
    registry.async_remove(victim.entity_id)
    await hass.async_block_till_done()
    assert unique not in registered_unique_ids(hass, mock_config_entry)

    # The coordinators only notify listeners when their data changed, so the
    # entity comes back with the next poll that brings any change.
    set_sensors(fake_panel, FULL, update={"syn-01": {"status_ex": "0", "status": ""}})
    fake_panel.set_response("ipcamGet", ipcam_form(1, 2) | {"changed": 1})
    await poll(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    assert unique in registered_unique_ids(hass, mock_config_entry)
    await unload(hass, mock_config_entry)
