"""Helpers for the camera platform tests."""

import asyncio
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from lupus.testing import FakePanel

# Placeholders only; real camera URLs are secrets and never appear in tests.
CAMERA_HOST = "cam.example"
URL_1 = f"http://{CAMERA_HOST}/stream.cgi?ch=1&fmt=mjpeg"
URL_2 = f"http://{CAMERA_HOST}/video.mjpg"
NAME_1 = "Front door"
NAME_2 = "Garden"
BOUNDARY = "lupusframe"


def ipcam_form(*slots: int) -> dict[str, Any]:
    """An ``ipcamGet`` body with the given slots (1 or 2) configured."""
    configured = {1: (URL_1, NAME_1), 2: (URL_2, NAME_2)}
    form: dict[str, Any] = {}
    for slot in slots:
        url, name = configured[slot]
        form |= {f"url{slot}": url, f"name{slot}": name, f"type{slot}": 0}
    return {"forms": {"ipcamform": form}}


def serve_cameras(panel: FakePanel, *slots: int) -> None:
    panel.set_response("ipcamGet", ipcam_form(*slots))


def camera_entity_id(
    hass: HomeAssistant, entry: MockConfigEntry, slot: int
) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        "camera", "lupus", f"{entry.entry_id}_cam{slot}_camera"
    )


async def settled(fake: FakePanel) -> int:
    """``open_streams`` once the server noticed the client is gone.

    The loop clock may be frozen by ``freezer``, so wait in real time on a thread.
    """
    for _ in range(200):
        if fake.open_streams == 0:
            break
        await asyncio.to_thread(time.sleep, 0.01)
    return fake.open_streams
