"""Redaction of panel responses before they are stored as fixtures (testing-strategy §2).

Redaction is a text substitution on the raw response. It never parses and re-serialises,
so control characters inside JSON strings survive. Placeholders are deterministic within
one ``Redactor``: the same input always yields the same placeholder. They never look like
the thing they replace, so ``find_leaks`` does not flag them.

Placeholder shapes (``N`` is a counter that starts at 1 per kind):

- names: ``Device N``; secrets and credentials: ``redacted``
- IPv4: ``ip-N.invalid``; IPv6: ``ip6-N.invalid``; MAC: ``mac-N``; e-mail: ``email-N``
- ``scheme://user:pass@host``: the credentials become ``credentials``
- phone numbers (``+`` and 8 or more digits, or a value of a phone-like key):
  ``+49000000NNN`` (``NNN`` zero padded). These are *not* leaks.
- camera and other URLs (value of a key containing ``url``): ``http://camera-N.invalid/stream``
- serial-like values (keys ``serial``, ``uid``, ``mac``, ``imei``, ``imsi``, ``iccid``): ``serial-N``
- device identifiers registered with ``add_identifier``: ``dev-N``
"""

from __future__ import annotations

from collections.abc import Iterable


class Redactor:
    """Replaces everything that identifies a person, a home or a panel."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        """``secrets`` are literal strings (password, user, host, token) removed wherever
        they occur, also in URL-encoded form."""
        raise NotImplementedError

    def add_identifier(self, raw: str) -> str:
        """Register a device id or serial and return its placeholder ``dev-N``.

        From now on ``redact`` replaces every occurrence of ``raw`` (any length >= 4) by the
        placeholder. Registering the same value twice returns the same placeholder.
        """
        raise NotImplementedError

    def redact(self, text: str) -> str:
        """Return ``text`` with secrets, identifiers, names, phone numbers, URLs, IP and
        MAC addresses, e-mail addresses and URL credentials replaced.

        JSON string values are redacted by key (case-insensitive substring match):
        ``name``/``sname`` → ``Device N``; keys containing ``pass``, ``pwd``, ``token``,
        ``secret``, ``user``, ``login``, ``smstext`` or ``message`` → ``redacted``;
        keys containing ``phone``, ``mobile`` or ``tel`` → phone placeholder; keys containing
        ``url`` → camera URL placeholder; serial-like keys → ``serial-N``.
        All other text, including ``{WEB_MSG_*}`` tokens, tabs and other control characters,
        is left byte for byte as it was.
        """
        raise NotImplementedError


def find_leaks(text: str, secrets: Iterable[str] = ()) -> list[str]:
    """Names of the leak categories found in ``text``; empty if clean.

    Categories: ``ipv4``, ``ipv6``, ``mac``, ``email``, ``url-credentials``, ``phone``
    (a ``+`` followed by 8 or more digits, except ``+49000000NNN`` placeholders) and
    ``secret`` (a literal from ``secrets``). The result never contains the leaked value.
    """
    raise NotImplementedError
