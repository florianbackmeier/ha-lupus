"""The optional HA-side alarm code (D-7): salted hash, constant-time compare."""

import hashlib
import hmac
import secrets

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
