"""Fixtures shared by the library tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from helpers import PASSWORD, USER
from hypothesis import HealthCheck, settings

from lupus import LupusClient
from lupus.testing import FakePanel

# mutmut runs one test function from several executors; the check only warns about that.
settings.register_profile(
    "lupus", suppress_health_check=[HealthCheck.differing_executors]
)
settings.load_profile("lupus")

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

type PanelStarter = Callable[..., Awaitable[FakePanel]]
type ClientFactory = Callable[..., LupusClient]


class ManualClock:
    """A clock the test advances by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
async def start_panel() -> AsyncIterator[PanelStarter]:
    started: list[FakePanel] = []

    async def _start(**kwargs: Any) -> FakePanel:
        panel = FakePanel(**kwargs)
        await panel.start()
        started.append(panel)
        return panel

    yield _start
    for panel in started:
        await panel.stop()


@pytest.fixture
async def panel(start_panel: PanelStarter) -> FakePanel:
    return await start_panel()


@pytest.fixture
async def session() -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as client_session:
        yield client_session


@pytest.fixture
def make_client(session: aiohttp.ClientSession) -> ClientFactory:
    def _make(
        host: str,
        *,
        username: str = USER,
        password: str = PASSWORD,
        **kwargs: Any,
    ) -> LupusClient:
        return LupusClient(session, host, username, password, **kwargs)

    return _make


type Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
type ServerStarter = Callable[..., Awaitable[str]]


async def token_handler(_: web.Request) -> web.StreamResponse:
    return web.json_response({"result": 1, "message": "tok"})


@pytest.fixture
async def start_server() -> AsyncIterator[ServerStarter]:
    """Start a tiny web app; returns its ``host:port``.

    ``routes`` maps an endpoint name to a handler; ``tokenGet`` defaults to success.
    """
    servers: list[TestServer] = []

    async def _start(routes: dict[str, Handler]) -> str:
        app = web.Application()
        for name, handler in {"tokenGet": token_handler, **routes}.items():
            app.router.add_route("*", f"/action/{name}", handler)
        server = TestServer(app)
        await server.start_server()
        servers.append(server)
        return f"{server.host}:{server.port}"

    yield _start
    for server in servers:
        await server.close()
