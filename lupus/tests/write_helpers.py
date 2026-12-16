"""Shared helpers for the write-path tests (FakePanel on loopback only, never hardware)."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from lupus import clean_json_text
from lupus.testing.fake_panel import FIXTURES_DIR

if TYPE_CHECKING:
    from lupus.commands import Command
    from lupus.testing import FakePanel

FULL = "synthetic_xt2_full"
REAL = "XT2_0.0.3.5L"


class FakeSleep:
    """Records the delays asked of the injected ``sleep`` and returns at once."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.calls.append(delay)
        await asyncio.sleep(0)


class Events:
    """A pending-state listener that keeps every event."""

    def __init__(self) -> None:
        self.items: list[Any] = []

    def __call__(self, event: Any) -> None:
        self.items.append(event)

    @property
    def kinds(self) -> list[str]:
        return [event.kind.name for event in self.items]


def load(fixture: str, endpoint: str) -> Any:
    return json.loads(
        clean_json_text((FIXTURES_DIR / fixture / f"{endpoint}.txt").read_text())
    )


def wire(command: Command) -> tuple[str, str, dict[str, str]]:
    """What FakePanel must have logged for ``command``: method, endpoint, str form."""
    return "POST", command.endpoint, {k: str(v) for k, v in command.form.items()}


def sent(fake: FakePanel) -> list[tuple[str, str, dict[str, str]]]:
    """The write requests FakePanel received, in order."""
    return [(r.method, r.endpoint, r.form) for r in fake.writes]


def non_token(fake: FakePanel, start: int = 0) -> list[str]:
    """Endpoint names requested since ``start``, without token requests."""
    return [
        r.endpoint.rsplit("/", 1)[-1]
        for r in fake.request_log[start:]
        if not r.endpoint.endswith("tokenGet")
    ]
