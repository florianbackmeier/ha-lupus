"""The optional HA-side alarm code (D-7): salted hash, constant-time compare."""

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

_ITERATIONS = 200_000


def hash_code(code: str) -> str:
    """Return ``salt$hash`` for ``code``."""
    salt = secrets.token_hex(16)
    return f"{salt}${_digest(code, salt)}"


def verify_code(code: str | None, stored: str) -> bool:
    """Compare ``code`` with a stored ``salt$hash`` in constant time."""
    salt, _, expected = stored.partition("$")
    return hmac.compare_digest(_digest(code or "", salt), expected)


def _digest(code: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", code.encode(), salt.encode(), _ITERATIONS
    ).hex()


_FREE_ATTEMPTS = 3
_BASE_LOCK = 30.0
_MAX_LOCK = 900.0


@dataclass
class CodeLock:
    """Slows down guessing: from the third wrong code on, the code is locked.

    The lock starts at 30 s, doubles with each further failure and is capped at 15 min.
    A correct code resets it.
    """

    failures: int = 0
    locked_until: float = 0.0

    @property
    def locked(self) -> bool:
        """Whether even a correct code is refused right now."""
        return time.monotonic() < self.locked_until

    def failed(self) -> None:
        """Record a wrong code."""
        self.failures += 1
        if self.failures >= _FREE_ATTEMPTS:
            delay = min(_BASE_LOCK * 2 ** (self.failures - _FREE_ATTEMPTS), _MAX_LOCK)
            self.locked_until = time.monotonic() + delay

    def succeeded(self) -> None:
        """Record a correct code."""
        self.failures = 0
        self.locked_until = 0.0
