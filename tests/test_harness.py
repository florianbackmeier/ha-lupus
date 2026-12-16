"""Sanity checks of the harness itself: FakePanel reachable through HA's session."""

import base64

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from lupus.testing import FakePanel

from .conftest import PASSWORD, USERNAME


def basic(username: str, password: str) -> str:
    """Basic auth header value."""
    return "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()


async def test_fake_panel_answers_token_request(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    """FakePanel serves tokenGet over real localhost with sockets enabled."""
    session = async_get_clientsession(hass)
    response = await session.get(
        f"http://{fake_panel.host}/action/tokenGet",
        headers={"Authorization": basic(USERNAME, PASSWORD)},
    )
    body = await response.json(content_type=None)

    assert response.status == 200
    assert body["result"] == 1


async def test_fake_panel_rejects_wrong_password(
    hass: HomeAssistant, fake_panel: FakePanel
) -> None:
    """A wrong Basic auth password is answered with 401."""
    session = async_get_clientsession(hass)
    response = await session.get(
        f"http://{fake_panel.host}/action/tokenGet",
        headers={"Authorization": basic(USERNAME, "wrong")},
    )

    assert response.status == 401


@pytest.mark.parametrize("times", [1, 2], ids=["once", "twice"])
async def test_fake_panel_stop_is_idempotent(fake_panel: FakePanel, times: int) -> None:
    """stop() may be called repeatedly; the fixture calls it once more."""
    for _ in range(times):
        await fake_panel.stop()
