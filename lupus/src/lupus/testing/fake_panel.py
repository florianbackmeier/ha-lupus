"""An HTTP fake of the panel (testing-strategy §3). Read endpoints only in Phase 0."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

FIXTURES_DIR = Path(__file__).parent / "fixtures"
DEFAULT_FIXTURE = "synthetic_xt2"


@dataclass(frozen=True, slots=True)
class LoggedRequest:
    """One request the fake panel received."""

    method: str
    endpoint: str
    form: dict[str, str]
    headers: dict[str, str]
    status: int


@dataclass
class FakePanel:
    """Serves a fixture folder over HTTP on localhost.

    Endpoints: every ``<endpoint>.txt`` of the fixture folder is served at
    ``/action/<endpoint>`` with the stored bytes (any method), except ``tokenGet`` and
    ``logout``, which the panel implements itself. Per-device forms
    ``<endpoint>__<dev>.txt`` are served for ``POST /action/<endpoint>`` with ``id=<dev>``.
    A missing file answers 404.

    Auth: every request needs ``Authorization: Basic base64(username:password)`` (else 401).
    ``GET /action/tokenGet`` answers ``{"result":1,"message":"<token>"}`` with a fresh
    token; all other endpoints need a valid ``X-Token`` (else 401). With ``token_ttl`` set,
    a token expires that many seconds after it was issued. ``GET /action/logout`` answers
    ``{"result":1}`` and invalidates the token.

    Faults: ``latency`` delays every answer by that many seconds; ``fail_next(status)``
    makes the next non-token request answer ``status``; ``concurrent_request_error`` makes a
    request answer 500 if another one is still being handled (``max_concurrent`` records the
    highest overlap seen).
    """

    fixture: str = DEFAULT_FIXTURE
    username: str = "user"
    password: str = "pass"
    token_ttl: float | None = None
    latency: float = 0.0
    concurrent_request_error: bool = False
    request_log: list[LoggedRequest] = field(default_factory=list)
    max_concurrent: int = 0

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        """Start serving. ``port=0`` picks a free port."""
        raise NotImplementedError

    async def stop(self) -> None:
        """Stop serving and release the socket. Safe to call twice."""
        raise NotImplementedError

    @property
    def host(self) -> str:
        """``127.0.0.1:<port>`` once started; usable as ``LupusClient`` host."""
        raise NotImplementedError

    def fail_next(self, status: int) -> None:
        """Answer the next non-token request with ``status`` and an empty body."""
        raise NotImplementedError
