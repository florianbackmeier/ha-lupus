"""Camera access through the panel's ``passthru`` endpoint (API reference §3)."""

import asyncio
import re
from collections.abc import AsyncGenerator, Callable
from urllib.parse import urlsplit

from .client import LupusClient
from .exceptions import LupusCameraError
from .models import Camera

STILL_TTL = 10.0
MAX_STILL_BYTES = 2 * 1024 * 1024
_JPEG_START = b"\xff\xd8"
_JPEG_END = b"\xff\xd9"
_UNSAFE = re.compile(r"[\x00-\x20\x7f]")


def _take_frame(buffer: bytearray) -> bytes | None:
    """Remove and return the first complete JPEG in ``buffer``, if there is one."""
    start = buffer.find(_JPEG_START)
    if start < 0:
        buffer.clear()
        return None
    end = buffer.find(_JPEG_END, start + 2)
    if end < 0:
        del buffer[:start]
        return None
    frame = bytes(buffer[start : end + 2])
    del buffer[: end + 2]
    return frame


def passthru_path(camera: Camera) -> str:
    """The panel path that proxies ``camera``; the URL stays out of every message."""
    url = camera.url
    if _UNSAFE.search(url):
        raise LupusCameraError("The camera URL contains spaces or control characters")
    parts = urlsplit(url)
    if not parts.hostname:
        raise LupusCameraError("The camera URL has no host")
    path = parts.path.removeprefix("/")
    if any(char in path for char in "&=#?"):
        raise LupusCameraError("The camera URL path contains reserved characters")
    keys = {pair.partition("=")[0].lower() for pair in parts.query.split("&")}
    if keys & {"cam", "cmd"}:
        raise LupusCameraError("The camera URL query would override the proxy slot")
    query = f"&{parts.query}" if parts.query else ""
    # ioBroker appends the camera's own query unencoded, as extra parameters.
    return f"/action/passthru?cam={camera.slot}&cmd={path}{query}"


class CameraAccess:
    """Stills (cached) and one live stream per panel, outside the poll lock."""

    def __init__(
        self,
        client: LupusClient,
        cameras: Callable[[], tuple[Camera, ...]],
        *,
        still_ttl: float,
        clock: Callable[[], float],
    ) -> None:
        """Bind to the panel's client and its camera list."""
        self._client = client
        self._cameras = cameras
        self._still_ttl = still_ttl
        self._clock = clock
        self._stills: dict[int, tuple[float, bytes]] = {}
        self._fetches: dict[int, asyncio.Future[bytes]] = {}
        self._still_gate = asyncio.Semaphore(1)
        self._streaming = False
        self._stream_task: asyncio.Task[object] | None = None

    def _camera(self, slot: int) -> Camera:
        for camera in self._cameras():
            if camera.slot == slot:
                return camera
        raise LupusCameraError(f"No camera in slot {slot}")

    async def still(self, slot: int) -> bytes:
        """The first complete JPEG of the camera; fresh for ``still_ttl`` seconds."""
        camera = self._camera(slot)
        cached = self._stills.get(slot)
        if cached is not None and self._clock() - cached[0] < self._still_ttl:
            return cached[1]
        if (pending := self._fetches.get(slot)) is not None:
            return await asyncio.shield(pending)
        future: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        self._fetches[slot] = future
        try:
            # One still at a time across slots: the panel's CPU is weak (rule 7).
            async with self._still_gate:
                frame = await self._fetch_frame(camera)
        except BaseException as err:
            future.set_exception(
                err if isinstance(err, Exception) else LupusCameraError("cancelled")
            )
            future.exception()  # mark as retrieved: nobody else may be waiting
            raise
        else:
            self._stills[slot] = (self._clock(), frame)
            future.set_result(frame)
            return frame
        finally:
            self._fetches.pop(slot, None)

    async def _fetch_frame(self, camera: Camera) -> bytes:
        buffer = bytearray()
        stream = self._client.stream(passthru_path(camera))
        try:
            async for chunk in stream:
                buffer += chunk
                if (frame := _take_frame(buffer)) is not None:
                    return frame
                if len(buffer) > MAX_STILL_BYTES:
                    raise LupusCameraError("The camera sent no complete image")
        finally:
            await stream.aclose()
        raise LupusCameraError("The camera stream ended without a complete image")

    async def stream(self, slot: int) -> AsyncGenerator[bytes]:
        """Yield the camera's JPEG frames; only one stream per panel."""
        camera = self._camera(slot)
        if self._streaming:
            raise LupusCameraError("Another camera stream is already open")
        self._streaming = True
        self._stream_task = asyncio.current_task()
        source = self._client.stream(passthru_path(camera))
        buffer = bytearray()
        try:
            async for chunk in source:
                buffer += chunk
                while (frame := _take_frame(buffer)) is not None:
                    yield frame
                if len(buffer) > MAX_STILL_BYTES:
                    raise LupusCameraError("The camera sent no complete image")
        finally:
            self._streaming = False
            self._stream_task = None
            await source.aclose()

    def close(self) -> None:
        """Interrupt an open stream (panel shutdown)."""
        task = self._stream_task
        # Never cancel the caller of shutdown itself.
        if task is not None and task is not asyncio.current_task():
            task.cancel()
