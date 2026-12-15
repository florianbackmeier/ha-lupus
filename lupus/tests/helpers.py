"""Shared helpers for the transport tests (plain HTTP against FakePanel)."""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    import aiohttp

    from lupus.testing import FakePanel, LoggedRequest

USER = "user"
PASSWORD = "pass"


def basic(user: str = USER, password: str = PASSWORD) -> str:
    """The expected Authorization header value."""
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def endpoint_name(endpoint: str) -> str:
    """``/action/panelCondGet`` and ``panelCondGet`` both become ``panelCondGet``."""
    return endpoint.rsplit("/", 1)[-1]


def names(panel: FakePanel) -> list[str]:
    """Endpoint names of every request the panel logged, in order."""
    return [endpoint_name(r.endpoint) for r in panel.request_log]


def lower_headers(request: LoggedRequest) -> dict[str, str]:
    """Header names are case-insensitive on the wire."""
    return {k.lower(): v for k, v in request.headers.items()}


async def get_token(session: aiohttp.ClientSession, panel: FakePanel) -> str:
    """Fetch a token the way a client would."""
    async with session.get(
        f"http://{panel.host}/action/tokenGet", headers={"Authorization": basic()}
    ) as response:
        payload = json.loads(await response.read())
    token: str = payload["message"]
    return token


async def call(
    session: aiohttp.ClientSession,
    panel: FakePanel,
    method: str,
    endpoint: str,
    *,
    token: str | None,
    authorization: str | None = None,
    form: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    """One raw request to the fake panel; returns status and body."""
    headers = {
        key: value
        for key, value in (("Authorization", authorization), ("X-Token", token))
        if value is not None
    }
    async with session.request(
        method, f"http://{panel.host}/action/{endpoint}", headers=headers, data=form
    ) as response:
        return response.status, await response.read()


class _Raises:
    """Async context manager that raises when entered, like a failing request."""

    def __init__(self, exception: BaseException) -> None:
        self._exception = exception

    async def __aenter__(self) -> NoReturn:
        raise self._exception

    async def __aexit__(self, *exc_info: object) -> None:
        return None


class FaultySession:
    """Duck-typed ``aiohttp.ClientSession`` that fails some or all requests.

    Requests whose URL ends with ``fail_suffix`` (every request when it is empty)
    raise ``exception`` after being recorded in ``calls``; others go to ``real``.
    """

    def __init__(
        self,
        exception: BaseException,
        *,
        fail_suffix: str = "",
        real: aiohttp.ClientSession | None = None,
    ) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self._exception = exception
        self._suffix = fail_suffix
        self._real = real

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.calls.append((method, str(url), kwargs))
        failing = str(url).endswith(self._suffix) or self._real is None
        return (
            _Raises(self._exception)
            if failing
            else self._real.request(method, url, **kwargs)  # type: ignore[union-attr]
        )
