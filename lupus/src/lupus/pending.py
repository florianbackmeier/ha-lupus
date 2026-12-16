"""Pending state with a hold window (decision D-8).

The panel reports the old value for a few seconds after a command. A state that was
requested therefore stays the effective one until the panel confirms it or the hold window
ends, so an entity does not jump back and forth.
"""

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any

_LOGGER = logging.getLogger("lupus")

type PendingKey = tuple[str, str]
type Observer = Callable[[], Any]
# Slack so the timer never fires a hair before the monotonic clock says the window is over.
_TIMER_SLACK = 0.001


class PendingKind(StrEnum):
    """What happened to a pending state."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    REVERTED = "reverted"


@dataclass(frozen=True, slots=True)
class PendingEvent:
    """A listener payload; ``actual`` is the panel's value when it is known."""

    kind: PendingKind
    key: PendingKey
    requested: Any
    actual: Any


@dataclass(eq=False)
class _Entry:
    requested: Any
    set_at: float
    observe: Observer | None
    timer: asyncio.TimerHandle


class PendingStates:
    """Requested values that wait for the panel to confirm them."""

    def __init__(self, *, hold_window: float, clock: Callable[[], float]) -> None:
        """Create an empty store."""
        self._hold_window = hold_window
        self._clock = clock
        self._entries: dict[PendingKey, _Entry] = {}
        self._listeners: list[Callable[[PendingEvent], None]] = []

    def snapshot(self) -> Mapping[PendingKey, Any]:
        """Requested values by key, as a read-only copy."""
        return MappingProxyType({k: e.requested for k, e in self._entries.items()})

    def get(self, key: PendingKey, panel_value: Any) -> Any:
        """The requested value while pending, else ``panel_value``."""
        entry = self._entries.get(key)
        return panel_value if entry is None else entry.requested

    def add_listener(
        self, callback: Callable[[PendingEvent], None]
    ) -> Callable[[], None]:
        """Call ``callback`` on every event; the result removes it again."""
        self._listeners.append(callback)

        def remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return remove

    def set(
        self, key: PendingKey, requested: Any, observe: Observer | None = None
    ) -> object:
        """Start (or restart) waiting for ``requested``; returns the entry token."""
        previous = self._entries.pop(key, None)
        if previous is not None:
            previous.timer.cancel()
        timer = asyncio.get_running_loop().call_later(
            self._hold_window + _TIMER_SLACK, self.expire
        )
        entry = _Entry(requested, self._clock(), observe, timer)
        self._entries[key] = entry
        self._notify(PendingEvent(PendingKind.PENDING, key, requested, None))
        return entry

    def revert(self, key: PendingKey, token: object | None = None) -> None:
        """Give up on ``key`` (the write failed), unless it was replaced since ``token``."""
        entry = self._entries.get(key)
        if entry is None or (token is not None and entry is not token):
            return
        self._drop(key, entry)
        self._notify(
            PendingEvent(PendingKind.REVERTED, key, entry.requested, _actual(entry))
        )

    def confirm(self) -> None:
        """Clear the entries whose observed value now equals the requested one."""
        for key, entry in list(self._entries.items()):
            if entry.observe is not None and _actual(entry) == entry.requested:
                self._drop(key, entry)
                self._notify(
                    PendingEvent(
                        PendingKind.CONFIRMED, key, entry.requested, entry.requested
                    )
                )

    def expire(self) -> None:
        """Revert the entries whose hold window has ended."""
        now = self._clock()
        for key, entry in list(self._entries.items()):
            if now - entry.set_at >= self._hold_window:
                self._drop(key, entry)
                self._notify(
                    PendingEvent(
                        PendingKind.REVERTED, key, entry.requested, _actual(entry)
                    )
                )

    def cancel_all(self) -> None:
        """Stop every timer without events (shutdown)."""
        for entry in self._entries.values():
            entry.timer.cancel()
        self._entries.clear()

    def _drop(self, key: PendingKey, entry: _Entry) -> None:
        entry.timer.cancel()
        del self._entries[key]

    def _notify(self, event: PendingEvent) -> None:
        for callback in list(self._listeners):
            try:
                callback(event)
            except Exception:
                # A listener must not break the others; the text may hold user data.
                _LOGGER.debug("A pending-state listener failed")


def _actual(entry: _Entry) -> Any:
    return None if entry.observe is None else entry.observe()
