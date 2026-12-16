"""Redaction of panel responses before they are stored as fixtures (testing-strategy §2).

Redaction is a text substitution on the raw response. It never parses and re-serialises,
so control characters inside JSON strings survive. Placeholders are deterministic within
one ``Redactor``: the same input always yields the same placeholder. They never look like
the thing they replace, so ``find_leaks`` does not flag them.

Placeholder shapes (``N`` is a counter that starts at 1 per kind):

- names: ``Device N``; secrets and credentials: ``redacted``
- IPv4: ``ip-N.invalid``; IPv6: ``ip6-N.invalid``; MAC: ``mac-N``; e-mail: ``email-N``
- ``scheme://user:pass@host``: the credentials are dropped (``scheme://host``)
- phone numbers (``+`` and 8 or more digits, or a value of a phone-like key):
  ``+49000000NNN`` (``NNN`` zero padded). These are *not* leaks.
- camera and other URLs (value of a key containing ``url``): ``http://camera-N.invalid/stream``
- serial-like values (keys ``serial``, ``uid``, ``mac``, ``imei``, ``imsi``, ``iccid``): ``serial-N``
- device identifiers registered with ``add_identifier``: ``dev-N``
"""

import re
from collections.abc import Callable, Iterable
from urllib.parse import quote

_OCTET = r"(?:25[0-5]|2[0-4]\d|[01]?\d?\d)"
IPV4 = re.compile(rf"(?<![\w.]){_OCTET}(?:\.{_OCTET}){{3}}(?!\w)(?!\.\d)")
_H = r"[0-9A-Fa-f]{1,4}"
IPV6 = re.compile(
    rf"(?<![\w:])(?:(?:{_H}:){{7}}{_H}"
    rf"|(?:{_H}:){{0,6}}{_H}?::(?:{_H}:){{0,6}}{_H}?)(?![\w:])"
)
MAC = re.compile(r"(?<![\w:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![\w:-])")
# The panel writes a Zigbee device's 8-byte hardware address as ``ZM:<16 hex digits>``.
# Placeholders start with ten "f", which no real address does. (Leading zeros would read
# as a phone number.)
ZIGBEE = re.compile(r"(?<=ZM:)(?!f{10})[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL_CREDENTIALS = re.compile(r"(?P<scheme>[A-Za-z][\w+.-]*://)[^/\s:@\"]+:[^/\s@\"]*@")
PHONE = re.compile(
    r"\+\d[\d ./-]{6,}\d|(?<!\w)(?:00\d[\d ./-]{5,}\d|0\d{2,4}[ /-]\d{5,})"
)
PLACEHOLDER_NAME = re.compile(r"Device \d+")
PHONE_PLACEHOLDER = re.compile(r"\+49000000\d{3}(?!\d)")
JSON_STRING_VALUE = re.compile(
    r'(?P<key>"(?P<name>[^"\\]+)"\s*:\s*")(?P<value>(?:[^"\\]|\\.)*)"'
)

_SECRET_KEY_PARTS = (
    "pin",
    "puk",
    "code",
    "key",
    "auth",
    "cred",
    "ssid",
    "wifi",
    "apn",
    "account",
    "ddns",
    "domain",
    "dns",
    "server",
    "mail",
    "host",
    "pass",
    "pwd",
    "token",
    "secret",
    "user",
    "login",
    "smstext",
    "message",
)
_PHONE_KEY_PARTS = ("phone", "mobile", "tel", "number", "sms", "contact", "receiver")
_SERIAL_KEY_PARTS = ("serial", "uid", "mac", "imei", "imsi", "iccid", "addr", "hwaddr")
_NAME_KEY = re.compile(r"s?name\d*|.+_name")


class Redactor:
    """Replaces everything that identifies a person, a home or a panel."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        """``secrets`` are literal strings (password, user, host, token) removed wherever
        they occur, also in URL-encoded form."""
        literals: list[str] = []
        for secret in secrets:
            for variant in (secret, quote(secret, safe=""), quote(secret)):
                if variant and variant not in literals:
                    literals.append(variant)
        # Longest first, so a secret that contains another one is removed whole.
        self._secrets = sorted(literals, key=len, reverse=True)
        self._identifiers: dict[str, str] = {}
        self._counters: dict[str, int] = {}
        self._seen: dict[tuple[str, str], str] = {}
        self._placeholders: set[str] = set()

    def _placeholder(
        self, kind: str, raw: str, template: str, *, learn: bool = False
    ) -> str:
        key = (kind, raw)
        if key not in self._seen:
            self._counters[kind] = self._counters.get(kind, 0) + 1
            self._seen[key] = template.format(n=self._counters[kind])
            self._placeholders.add(self._seen[key])
            if learn and len(raw) >= 4:
                # Free text elsewhere (log lines) repeats these values; remove them there too.
                self._identifiers[raw] = self._seen[key]
        return self._seen[key]

    def add_secret(self, secret: str) -> None:
        """Remove ``secret`` (for example a token learned after construction) from now on."""
        merged = {*self._secrets, secret, quote(secret, safe=""), quote(secret)}
        self._secrets = sorted((s for s in merged if s), key=len, reverse=True)

    def leaks(self, text: str) -> list[str]:
        """``find_leaks`` with this redactor's own secrets."""
        found = find_leaks(text, self._secrets)
        if any(
            raw in text and raw not in self._placeholders for raw in self._identifiers
        ):
            found.append("known-value")
        return found

    def add_identifier(self, raw: str) -> str:
        """Register a device id or serial and return its placeholder ``dev-N``.

        From now on ``redact`` replaces every occurrence of ``raw`` (any length >= 4) by the
        placeholder. Registering the same value twice returns the same placeholder.
        """
        placeholder = self._placeholder("dev", raw, "dev-{n}")
        if len(raw) >= 4:
            self._identifiers[raw] = placeholder
        return placeholder

    def _by_key(self, match: re.Match[str]) -> str:
        name = match["name"].lower()
        value = match["value"]
        if (
            value == ""
            or value in self._placeholders
            or PLACEHOLDER_NAME.fullmatch(value)
        ):
            return match[0]
        if _NAME_KEY.fullmatch(name):
            replacement = self._placeholder("name", value, "Device {n}", learn=True)
        elif any(part in name for part in _SECRET_KEY_PARTS):
            replacement = "redacted"
        elif any(part in name for part in _PHONE_KEY_PARTS):
            replacement = self._placeholder(
                "phone", value, "+49000000{n:03d}", learn=True
            )
        elif "url" in name:
            replacement = self._placeholder(
                "url", value, "http://camera-{n}.invalid/stream", learn=True
            )
        elif any(part in name for part in _SERIAL_KEY_PARTS):
            replacement = self._placeholder("serial", value, "serial-{n}", learn=True)
        else:
            return match[0]
        return f'{match["key"]}{replacement}"'

    def redact(self, text: str) -> str:
        """Return ``text`` with secrets, identifiers, names, phone numbers, URLs, IP and
        MAC and Zigbee addresses, e-mail addresses and URL credentials replaced.

        JSON string values are redacted by key (case-insensitive substring match):
        ``name``/``sname`` → ``Device N``; keys containing ``pass``, ``pwd``, ``token``,
        ``secret``, ``user``, ``login``, ``smstext`` or ``message`` → ``redacted``;
        keys containing ``phone``, ``mobile`` or ``tel`` → phone placeholder; keys containing
        ``url`` → camera URL placeholder; serial-like keys → ``serial-N``.
        All other text, including ``{WEB_MSG_*}`` tokens, tabs and other control characters,
        is left byte for byte as it was.
        """
        for secret in self._secrets:
            text = text.replace(secret, "redacted")
        for raw, placeholder in sorted(
            self._identifiers.items(), key=lambda item: len(item[0]), reverse=True
        ):
            text = text.replace(raw, placeholder)
        text = JSON_STRING_VALUE.sub(self._by_key, text)
        text = URL_CREDENTIALS.sub(r"\g<scheme>", text)
        for kind, pattern, template in (
            ("email", EMAIL, "email-{n}"),
            ("mac", MAC, "mac-{n}"),
            ("zigbee", ZIGBEE, "ffffffffff{n:06d}"),
            ("ipv4", IPV4, "ip-{n}.invalid"),
            ("ipv6", IPV6, "ip6-{n}.invalid"),
        ):
            text = pattern.sub(self._replacer(kind, template), text)
        return PHONE.sub(self._phone, text)

    def _replacer(self, kind: str, template: str) -> Callable[[re.Match[str]], str]:
        return lambda match: self._placeholder(
            kind, match[0], template, learn=kind == "zigbee"
        )

    def _phone(self, match: re.Match[str]) -> str:
        if PHONE_PLACEHOLDER.fullmatch(match[0].strip()):
            return match[0]
        return self._placeholder("phone", match[0], "+49000000{n:03d}")


def find_leaks(text: str, secrets: Iterable[str] = ()) -> list[str]:
    """Names of the leak categories found in ``text``; empty if clean.

    Categories: ``ipv4``, ``ipv6``, ``mac``, ``zigbee``, ``email``, ``url-credentials``, ``phone``
    (``+`` or ``00`` plus 8 or more digits, optionally split by spaces, dots, dashes or slashes, or a national number such as ``0171 2345678``; except ``+49000000NNN`` placeholders) and
    ``secret`` (a literal from ``secrets``). The result never contains the leaked value.
    """
    leaks: list[str] = []
    if IPV4.search(text):
        leaks.append("ipv4")
    if IPV6.search(text):
        leaks.append("ipv6")
    if MAC.search(text):
        leaks.append("mac")
    if ZIGBEE.search(text):
        leaks.append("zigbee")
    if EMAIL.search(text):
        leaks.append("email")
    if URL_CREDENTIALS.search(text):
        leaks.append("url-credentials")
    if any(not PHONE_PLACEHOLDER.fullmatch(m[0]) for m in PHONE.finditer(text)):
        leaks.append("phone")
    if any(secret and secret in text for secret in secrets):
        leaks.append("secret")
    return leaks
