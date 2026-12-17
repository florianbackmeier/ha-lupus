"""Cameras configured on the panel (API reference §3 ``passthru``)."""

import logging
from contextlib import aclosing

from aiohttp import web
from homeassistant.components.camera import Camera as CameraEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from lupus import LupusError
from lupus.models import Camera

from . import LupusConfigEntry
from .const import DOMAIN, MANUFACTURER
from .coordinator import LupusSlowCoordinator
from .entity import panel_device_id, unique_id

PARALLEL_UPDATES = 0

_LOGGER = logging.getLogger(__name__)

BOUNDARY = "lupusframe"


def _part(frame: bytes) -> bytes:
    return (
        f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
        f"Content-Length: {len(frame)}\r\n\r\n".encode()
        + frame
        + b"\r\n"
    )


def camera_identifier(entry_id: str, slot: int) -> tuple[str, str]:
    """Device registry identifier of one camera."""
    return (DOMAIN, f"{entry_id}_cam{slot}")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a camera per configured slot, now and when one is configured later."""
    coordinator = entry.runtime_data.slow
    known: set[int] = set()

    @callback
    def add() -> None:
        new = []
        for camera in coordinator.panel.cameras:
            if camera.slot not in known:
                known.add(camera.slot)
                new.append(LupusCamera(coordinator, camera))
        async_add_entities(new)

    add()
    entry.async_on_unload(coordinator.async_add_listener(add))


class LupusCamera(CoordinatorEntity[LupusSlowCoordinator], CameraEntity):
    """A panel camera; the panel proxies its images, HA proxies them onwards."""

    _attr_has_entity_name = True
    _attr_name = None
    # Streaming loads the panel's weak CPU, so the camera is opt-in.
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: LupusSlowCoordinator, camera: Camera) -> None:
        """Create the camera entity of one slot."""
        CoordinatorEntity.__init__(self, coordinator)
        CameraEntity.__init__(self)
        self._coordinator = coordinator
        self._slot = camera.slot
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = unique_id(entry_id, f"cam{camera.slot}", "camera")
        self._attr_device_info = DeviceInfo(
            identifiers={camera_identifier(entry_id, camera.slot)},
            name=camera.name or f"Camera {camera.slot}",
            manufacturer=MANUFACTURER,
            via_device_id=panel_device_id(coordinator.hass, entry_id),
        )

    @property
    def available(self) -> bool:
        """Available while the panel answers and the slot is still configured."""
        return super().available and any(
            camera.slot == self._slot for camera in self._coordinator.panel.cameras
        )

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """A still, cached by the library."""
        try:
            return await self._coordinator.panel.async_camera_still(self._slot)
        except LupusError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="camera_unavailable"
            ) from err

    async def handle_async_mjpeg_stream(
        self, request: web.Request
    ) -> web.StreamResponse | None:
        """Stream the panel's frames; at most one stream per panel."""
        # The first frame is read before any header goes out, so a refused or failing
        # stream answers with an error status instead of a broken 200.
        async with aclosing(self._coordinator.panel.camera_stream(self._slot)) as frames:
            try:
                first = await anext(frames)
            except (LupusError, StopAsyncIteration):
                return None
            response = web.StreamResponse(
                headers={
                    "Content-Type": f"multipart/x-mixed-replace; boundary={BOUNDARY}",
                    "Cache-Control": "no-cache",
                }
            )
            await response.prepare(request)
            await response.write(_part(first))
            try:
                async for frame in frames:
                    await response.write(_part(frame))
            except LupusError:
                _LOGGER.debug("The camera stream ended with an error")
        return response
