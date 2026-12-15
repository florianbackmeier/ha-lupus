"""Transport for the Lupus XT web API (API reference §2)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import aiohttp

DEFAULT_TIMEOUT = 15.0
TOKEN_TTL = 60.0


@dataclass(frozen=True, slots=True)
class RawResponse:
    """One panel response, exactly as received."""

    status: int
    body: bytes

    @property
    def text(self) -> str:
        """The body decoded as UTF-8 (undecodable bytes become U+FFFD)."""
        raise NotImplementedError


def clean_json_text(text: str) -> str:
    """Remove the control characters the panel emits inside JSON strings.

    ``\\r``, ``\\n`` and ``\\f`` are removed, ``\\t`` becomes a space (API reference §2).
    """
    raise NotImplementedError


class LupusClient:
    """Serialised, authenticated access to one panel.

    Every request sends Basic auth, form-urlencoded content type and, except for the
    token request itself, the ``X-Token`` header. The token is fetched lazily and renewed
    once it is older than ``token_ttl`` seconds. Only one request is in flight at any
    time; the lock is taken per request. Redirects are never followed.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        username: str,
        password: str,
        *,
        https: bool = False,
        verify_ssl: bool = True,
        timeout: float = DEFAULT_TIMEOUT,
        token_ttl: float = TOKEN_TTL,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """Create a client. ``host`` may include a port. ``clock`` defaults to monotonic."""
        raise NotImplementedError

    @property
    def base_url(self) -> str:
        """``http(s)://<host>`` without a trailing slash."""
        raise NotImplementedError

    async def request_raw(
        self,
        method: str,
        endpoint: str,
        form: Mapping[str, str | int] | None = None,
        *,
        send_token: bool = True,
        token_override: str | None = None,
    ) -> RawResponse:
        """Send one request and return status and body unparsed.

        ``endpoint`` starts with ``/action/``. ``send_token=False`` omits ``X-Token``
        (used by diagnostics probes); ``token_override`` sends a given token instead of
        the real one. Raises ``LupusAuthenticationError`` on 401,
        ``LupusResponseError`` on 3xx or any other non-2xx status, ``LupusTimeoutError``
        on timeouts and ``LupusConnectionError`` on every other transport failure.
        """
        raise NotImplementedError

    async def get_json(self, endpoint: str) -> Any:
        """GET ``endpoint`` and parse the cleaned body as JSON.

        Raises ``LupusResponseError`` if the body is not JSON.
        """
        raise NotImplementedError

    async def post_json(self, endpoint: str, form: Mapping[str, str | int]) -> Any:
        """POST ``form`` (urlencoded) to ``endpoint`` and parse the cleaned body as JSON."""
        raise NotImplementedError

    async def logout(self) -> None:
        """Call ``/action/logout`` once; never raises for transport errors."""
        raise NotImplementedError
