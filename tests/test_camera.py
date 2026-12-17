"""camera: one entity per configured slot, stills and the MJPEG proxy (device-mapping 6)."""

import asyncio
import importlib.resources
import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.camera import async_get_image
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion
from syrupy.filters import props

from custom_components.lupus.entity import device_identifier, panel_identifier
from lupus import LupusConnectionError, LupusPanel
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    FULL,
    get_state,
    load,
    read_all_forms,
    set_sensors,
    translation_keys,
    unload,
)
from .helpers_actuators import advance
from .helpers_camera import (
    BOUNDARY,
    CAMERA_HOST,
    NAME_1,
    NAME_2,
    camera_entity_id,
    serve_cameras,
    settled,
)

CAMERA = "camera"


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture(autouse=True)
def with_two_cameras(fake_panel: FakePanel) -> None:
    serve_cameras(fake_panel, 1, 2)


@pytest.fixture(autouse=True)
def only_camera_platform() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.CAMERA]):
        yield


async def ready(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    """Set up, bring in the cameras and return the entity id of slot 1."""
    await load(hass, entry)
    await read_all_forms(hass, entry)
    entity_id = camera_entity_id(hass, entry, 1)
    assert entity_id is not None
    return entity_id


def test_platform_is_unlimited_by_the_semaphore_and_registered() -> None:
    from custom_components.lupus import PLATFORMS, camera

    assert Platform.CAMERA in PLATFORMS
    assert camera.PARALLEL_UPDATES == 0


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
) -> None:
    await ready(hass, mock_config_entry)

    for entry in er.async_entries_for_config_entry(
        entity_registry, mock_config_entry.entry_id
    ):
        state = get_state(hass, entry.entity_id)
        assert entry == snapshot(name=f"{entry.entity_id}-entry")
        # The access token is random per run and is part of the picture URL.
        assert state == snapshot(
            name=f"{entry.entity_id}-state",
            exclude=props("access_token", "entity_picture"),
        )
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("slot", "name"),
    [pytest.param(1, NAME_1, id="slot-1"), pytest.param(2, NAME_2, id="slot-2")],
)
async def test_one_entity_per_slot_with_its_own_device(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, slot: int, name: str
) -> None:
    await ready(hass, mock_config_entry)

    registered = er.async_get(hass).async_get(
        camera_entity_id(hass, mock_config_entry, slot) or ""
    )
    assert registered is not None
    device = dr.async_get(hass).async_get(registered.device_id or "")
    panel_device = dr.async_get(hass).async_get_device_by_identifier(
        panel_identifier(mock_config_entry.entry_id), mock_config_entry.entry_id
    )
    assert panel_device is not None
    assert registered.unique_id == f"{mock_config_entry.entry_id}_cam{slot}_camera"
    assert registered.original_name is None
    assert registered.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert isinstance(device, dr.DeviceEntry)
    assert device.name == name
    assert device.identifiers == {
        device_identifier(mock_config_entry.entry_id, f"cam{slot}")
    }
    assert device.via_device_id == panel_device.id
    await unload(hass, mock_config_entry)


async def test_disabled_camera_has_no_state(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await ready(hass, mock_config_entry)

    assert hass.states.get(entity_id) is None
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_enabled_camera_takes_the_device_name(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await ready(hass, mock_config_entry)

    state = get_state(hass, entity_id)
    assert state.name == NAME_1
    assert state.state == "idle"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_state_exposes_neither_the_stream_url_nor_the_camera_host(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await ready(hass, mock_config_entry)

    state = get_state(hass, entity_id)
    dumped = json.dumps(state.as_dict(), default=str)
    assert not [key for key in state.attributes if "url" in key.lower()]
    assert CAMERA_HOST not in dumped
    assert fake_panel.host not in dumped
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_camera_configured_later_is_added_once(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    serve_cameras(fake_panel)
    await ready_without_cameras(hass, mock_config_entry)
    assert camera_entity_id(hass, mock_config_entry, 1) is None

    serve_cameras(fake_panel, 1, 2)
    await read_all_forms(hass, mock_config_entry)

    cameras = [e for e in er.async_get(hass).entities.values() if e.domain == CAMERA]
    assert sorted(e.unique_id for e in cameras) == [
        f"{mock_config_entry.entry_id}_cam1_camera",
        f"{mock_config_entry.entry_id}_cam2_camera",
    ]
    await unload(hass, mock_config_entry)


async def ready_without_cameras(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await load(hass, entry)
    await read_all_forms(hass, entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_repeated_updates_keep_one_entity_per_slot(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    for _ in range(3):
        await mock_config_entry.runtime_data.slow.async_refresh()
        await hass.async_block_till_done()

    assert (
        len([e for e in er.async_get(hass).entities.values() if e.domain == CAMERA])
        == 2
    )
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_get_image_returns_the_first_frame(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await ready(hass, mock_config_entry)

    image = await async_get_image(hass, entity_id)

    assert image.content == fake_panel.camera_frames[0]
    assert image.content_type == "image/jpeg"
    [request] = fake_panel.passthru_log
    assert request.form["cam"] == "1"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_stills_are_cached_for_ten_seconds(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await ready(hass, mock_config_entry)

    await async_get_image(hass, entity_id)
    await async_get_image(hass, entity_id)
    within = len(fake_panel.passthru_log)
    freezer.tick(11)
    await async_get_image(hass, entity_id)

    assert within == 1
    assert len(fake_panel.passthru_log) == 2
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    "status", [pytest.param(500, id="http-500"), pytest.param(401, id="http-401")]
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_get_image_failure_is_a_translated_error(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    status: int,
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_status = status

    with pytest.raises(HomeAssistantError) as error:
        await async_get_image(hass, entity_id)

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "camera_unavailable"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_get_image_without_a_frame_is_a_translated_error(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_frames[:] = [b"\xff\xd8 truncated"]

    with pytest.raises(HomeAssistantError) as error:
        await async_get_image(hass, entity_id)

    assert error.value.translation_key == "camera_unavailable"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_mjpeg_proxy_streams_the_frames_in_order(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    client = await hass_client()

    response = await client.get(f"/api/camera_proxy_stream/{entity_id}")
    body = await response.read()

    first, second = fake_panel.camera_frames
    assert response.status == 200
    assert (
        response.headers["Content-Type"]
        == (f"multipart/x-mixed-replace;boundary={BOUNDARY}")
        or BOUNDARY in response.headers["Content-Type"]
    )
    assert body.count(f"--{BOUNDARY}".encode()) >= 2
    assert body.index(first) < body.index(second)
    assert await settled(fake_panel) == 0
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_polling_continues_while_a_stream_is_open(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_endless = True
    client = await hass_client()
    response = await client.get(f"/api/camera_proxy_stream/{entity_id}")
    await response.content.readany()
    polls_before = [
        r for r in fake_panel.request_log if r.endpoint.endswith("panelCondGet")
    ]

    await advance(hass, freezer, rounds=4)

    polls_after = [
        r for r in fake_panel.request_log if r.endpoint.endswith("panelCondGet")
    ]
    assert len(polls_after) > len(polls_before)
    assert fake_panel.open_streams == 1
    assert fake_panel.max_concurrent == 1
    response.close()
    assert await settled(fake_panel) == 0
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_device_changes_still_arrive_while_a_stream_is_open(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_endless = True
    response = await (await hass_client()).get(f"/api/camera_proxy_stream/{entity_id}")
    await response.content.readany()

    set_sensors(fake_panel, FULL, update={"syn-01": {"status_ex": "0", "status": ""}})
    await advance(hass, freezer, rounds=4)

    panel: LupusPanel = mock_config_entry.runtime_data.panel
    assert panel.devices["syn-01"].active is False
    response.close()
    assert await settled(fake_panel) == 0
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_second_stream_is_refused_while_one_is_open(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """Records what HA does with the translated error (see the report)."""
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_endless = True
    client = await hass_client()
    first = await client.get(f"/api/camera_proxy_stream/{entity_id}")
    await first.content.readany()

    second = await client.get(f"/api/camera_proxy_stream/{entity_id}")
    # The handler reads the first frame before it prepares the response, so the
    # refusal is a real HTTP error status instead of a broken 200.
    body = await asyncio.wait_for(second.read(), 10)

    assert second.status in (500, 502)
    assert not any(frame in body for frame in fake_panel.camera_frames)
    assert fake_panel.max_open_streams == 1
    first.close()
    assert await settled(fake_panel) == 0
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_unload_with_an_open_stream_leaks_nothing(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_endless = True
    response = await (await hass_client()).get(f"/api/camera_proxy_stream/{entity_id}")
    await response.content.readany()

    await unload(hass, mock_config_entry)

    assert await settled(fake_panel) == 0
    response.close()


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_unavailable_when_the_slow_coordinator_fails_and_recovers(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    slow = mock_config_entry.runtime_data.slow

    with patch.object(
        LupusPanel, "async_update_slow", side_effect=LupusConnectionError("down")
    ):
        await slow.async_refresh()
        await hass.async_block_till_done()
        failed = get_state(hass, entity_id).state
    await slow.async_refresh()
    await hass.async_block_till_done()

    assert failed == "unavailable"
    assert get_state(hass, entity_id).state == "idle"
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_unavailable_when_the_slot_disappears(
    hass: HomeAssistant, fake_panel: FakePanel, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)
    second = camera_entity_id(hass, mock_config_entry, 2)
    assert second is not None
    serve_cameras(fake_panel, 1)

    await read_all_forms(hass, mock_config_entry)

    assert get_state(hass, second).state == "unavailable"
    assert (
        get_state(hass, camera_entity_id(hass, mock_config_entry, 1) or "").state
        == "idle"
    )
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_camera_exception_is_translated(language: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    exceptions: dict[str, Any] = json.loads((folder / f"{language}.json").read_text())[
        "exceptions"
    ]

    assert exceptions["camera_unavailable"]["message"].strip()


async def test_the_camera_platform_has_no_entity_translation_keys(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await ready(hass, mock_config_entry)

    assert translation_keys(hass, mock_config_entry, CAMERA) == set()
    await unload(hass, mock_config_entry)


@pytest.mark.parametrize(
    ("fake_args"),
    [
        pytest.param({"camera_status": 500}, id="panel-500"),
        pytest.param({"camera_status": 401}, id="panel-401"),
        pytest.param({"camera_frames": [b"\xff\xd8 truncated"]}, id="no-frame"),
        pytest.param({"camera_frames": []}, id="empty-stream"),
    ],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_the_proxy_answers_an_error_status_when_there_is_no_frame(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    fake_args: dict[str, Any],
) -> None:
    entity_id = await ready(hass, mock_config_entry)
    for name, value in fake_args.items():
        setattr(fake_panel, name, value)

    response = await (await hass_client()).get(f"/api/camera_proxy_stream/{entity_id}")
    await response.read()

    assert response.status in (500, 502)
    assert await settled(fake_panel) == 0
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_the_stream_slot_is_free_again_after_the_client_goes_away(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    """The handler closes the library generator itself when the client disconnects."""
    entity_id = await ready(hass, mock_config_entry)
    fake_panel.camera_endless = True
    client = await hass_client()
    first = await client.get(f"/api/camera_proxy_stream/{entity_id}")
    await first.content.readany()

    first.close()
    assert await settled(fake_panel) == 0
    second = await client.get(f"/api/camera_proxy_stream/{entity_id}")
    data = await second.content.readany()

    assert second.status == 200
    assert data
    second.close()
    assert await settled(fake_panel) == 0
    await unload(hass, mock_config_entry)


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_the_camera_has_no_stream_feature(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """No ``stream_source``: only the MJPEG proxy, so ``CameraEntityFeature.STREAM`` is off."""
    entity_id = await ready(hass, mock_config_entry)

    assert get_state(hass, entity_id).attributes["supported_features"] == 0
    await unload(hass, mock_config_entry)
