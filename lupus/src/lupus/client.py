"""Transport for the Lupus XT web API (API reference §2)."""

import asyncio
import base64
import hmac
import json
import math
import ssl
import time
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import dataclass
from typing import Any

import aiohttp

from .exceptions import (
    LupusAuthenticationError,
    LupusConnectionError,
    LupusOverloadError,
    LupusResponseError,
    LupusTimeoutError,
)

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
        return self.body.decode("utf-8", errors="replace")


_CONTROL_TABLE = str.maketrans({"\r": None, "\n": None, "\f": None, "\t": " "})
TOKEN_GET = "/action/tokenGet"  # noqa: S105
LOGOUT_ENDPOINT = "/action/logout"
OVERLOAD_STATUSES = frozenset({429, 503})
MAX_RETRY_AFTER = 300.0
MAX_BODY_BYTES = 8 * 1024 * 1024


def _retry_after(value: str | None) -> float | None:
    """Parse a numeric Retry-After header; HTTP dates and garbage give None."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER)


# Python offers no static RSA key exchange by default, but panels negotiate nothing else
# (API reference §2). Forward-secret suites stay preferred.
_CIPHERS = (
    "@SECLEVEL=2:ECDH+AESGCM:ECDH+CHACHA20:ECDH+AES:DHE+AES:"
    "AES128-GCM-SHA256:AES256-GCM-SHA384:!aNULL:!eNULL:!aDSS:!SHA1:!AESCCM"
)


def _ssl_context(*, verify: bool) -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.set_ciphers(_CIPHERS)
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


class _PinnedSSLObject(ssl.SSLObject):
    """Accepts the handshake only when the peer certificate is the pinned one."""

    pinned_der: bytes = b""

    def do_handshake(self) -> None:
        super().do_handshake()
        # Compared as bytes so an expired or weak self-signed certificate still works:
        # trust comes from the pin, not from a chain.
        seen = self.getpeercert(binary_form=True)
        if seen is None or not hmac.compare_digest(seen, self.pinned_der):
            raise ssl.SSLCertVerificationError("peer certificate is not the pinned one")


def pinned_context(pem: str) -> ssl.SSLContext:
    """A context that accepts exactly one certificate (a pinned, self-signed panel).

    The handshake fails before any request is sent unless the peer presents the pinned
    certificate byte for byte. Validity dates and key size of the pinned certificate do
    not matter, and the host name is not checked: panels are reached by IP address.
    """
    der = ssl.PEM_cert_to_DER_cert(pem)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers(_CIPHERS)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.sslobject_class = type(
        "PinnedSSLObject", (_PinnedSSLObject,), {"pinned_der": der}
    )
    return context


# Built at import: loading the CA store blocks, and Home Assistant imports off the loop.
_VERIFYING_CONTEXT = _ssl_context(verify=True)
_UNVERIFIED_CONTEXT = _ssl_context(verify=False)


def clean_json_text(text: str) -> str:
    """Remove the control characters the panel emits inside JSON strings.

    ``\\r``, ``\\n`` and ``\\f`` are removed, ``\\t`` becomes a space (API reference §2).
    """
    return text.translate(_CONTROL_TABLE)


async def _read_capped(
    response: aiohttp.ClientResponse, endpoint: str, status: int
) -> bytes:
    """Read the body, refusing anything above ``MAX_BODY_BYTES``."""
    declared = response.content_length
    if declared is not None and declared > MAX_BODY_BYTES:
        raise LupusResponseError(f"{endpoint} body is too large", status=status)
    body = bytearray()
    async for chunk in response.content.iter_chunked(64 * 1024):
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise LupusResponseError(f"{endpoint} body is too large", status=status)
    return bytes(body)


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
        pinned_certificate: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        token_ttl: float = TOKEN_TTL,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """Create a client. ``host`` may include a port. ``clock`` defaults to monotonic.

        ``pinned_certificate`` (PEM) makes an HTTPS client accept only that certificate;
        it replaces ``verify_ssl``.
        """
        self._session = session
        self._base_url = f"{'https' if https else 'http'}://{host}"
        credentials = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._auth_header = f"Basic {credentials}"
        if https and pinned_certificate:
            self._ssl_context = pinned_context(pinned_certificate)
        else:
            self._ssl_context = (
                _UNVERIFIED_CONTEXT if https and not verify_ssl else _VERIFYING_CONTEXT
            )
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._token_ttl = token_ttl
        self._clock = clock or time.monotonic
        self._lock = asyncio.Lock()
        self._token: str | None = None
        self._token_time = 0.0

    def __repr__(self) -> str:
        """Never include credentials or the token."""
        return f"LupusClient({self._base_url})"

    @property
    def base_url(self) -> str:
        """``http(s)://<host>`` without a trailing slash."""
        return self._base_url

    @property
    def token(self) -> str | None:
        """The current token, for redaction by the capture tool."""
        return self._token

    async def _send(
        self,
        method: str,
        endpoint: str,
        form: Mapping[str, str | int] | None,
        token: str | None,
        *,
        check_status: bool = True,
    ) -> RawResponse:
        headers = {
            "Authorization": self._auth_header,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }
        if token is not None:
            headers["X-Token"] = token
        try:
            async with self._session.request(
                method,
                f"{self._base_url}{endpoint}",
                data=None if form is None else dict(form),
                headers=headers,
                allow_redirects=False,
                ssl=self._ssl_context,
                timeout=self._timeout,
            ) as response:
                status = response.status
                body = await _read_capped(response, endpoint, status)
                retry_after = _retry_after(response.headers.get("Retry-After"))
        except TimeoutError as err:
            raise LupusTimeoutError(f"Timeout calling {endpoint}") from err
        except (aiohttp.ClientError, OSError) as err:
            raise LupusConnectionError(
                f"Cannot reach the panel: {type(err).__name__}"
            ) from None
        if not check_status:
            return RawResponse(status, body)
        if status == 401:
            raise LupusAuthenticationError(
                f"The panel rejected the credentials at {endpoint}"
            )
        if 300 <= status < 400:
            raise LupusResponseError(
                f"{endpoint} redirected (HTTP {status}); check the scheme and host",
                status=status,
            )
        if status in OVERLOAD_STATUSES:
            raise LupusOverloadError(
                f"{endpoint} answered HTTP {status} (panel overloaded)",
                status=status,
                retry_after=retry_after,
            )
        if not 200 <= status < 300:
            raise LupusResponseError(
                f"{endpoint} answered HTTP {status}", status=status
            )
        return RawResponse(status, body)

    async def _fresh_token(self) -> str:
        if (
            self._token is not None
            and self._clock() - self._token_time < self._token_ttl
        ):
            return self._token
        try:
            try:
                response = await self._send("GET", TOKEN_GET, None, None)
            except LupusAuthenticationError:
                # Panels have been seen to reject a good login once (API reference §2).
                # Only this read is repeated, never a command.
                response = await self._send("GET", TOKEN_GET, None, None)
        except LupusAuthenticationError as err:
            attempt = "first request" if self._token is None else "renewal"
            raise LupusAuthenticationError(f"{err} ({attempt})") from err
        try:
            token = json.loads(clean_json_text(response.text))["message"]
        except (ValueError, KeyError, TypeError) as err:
            raise LupusResponseError("tokenGet did not return a token") from err
        if not isinstance(token, str) or not token:
            raise LupusResponseError("tokenGet did not return a token")
        self._token = token
        self._token_time = self._clock()
        return token

    async def request_raw(
        self,
        method: str,
        endpoint: str,
        form: Mapping[str, str | int] | None = None,
        *,
        send_token: bool = True,
        token_override: str | None = None,
        check_status: bool = True,
    ) -> RawResponse:
        """Send one request and return status and body unparsed.

        ``endpoint`` starts with ``/action/``. ``send_token=False`` omits ``X-Token``
        (used by diagnostics probes); ``token_override`` sends a given token instead of
        the real one. With ``check_status=False`` every HTTP status is returned as a
        ``RawResponse`` (the capture tool records error bodies); transport failures still
        raise. Otherwise raises ``LupusAuthenticationError`` on 401,
        ``LupusResponseError`` on 3xx or any other non-2xx status, ``LupusTimeoutError``
        on timeouts and ``LupusConnectionError`` on every other transport failure.
        """
        async with self._lock:
            if endpoint == TOKEN_GET or not send_token:
                token = None
            elif token_override is not None:
                token = token_override
            else:
                had_token = self._token is not None
                token = await self._fresh_token()
                if had_token and check_status:
                    try:
                        return await self._send(method, endpoint, form, token)
                    except LupusAuthenticationError:
                        # A cached token can die early (panel reboot, other login).
                        # 401 means the panel did not act on the request.
                        self._token = None
                        token = await self._fresh_token()
            return await self._send(
                method, endpoint, form, token, check_status=check_status
            )

    async def get_json(self, endpoint: str) -> Any:
        """GET ``endpoint`` and parse the cleaned body as JSON.

        Raises ``LupusResponseError`` if the body is not JSON.
        """
        return self._parse(await self.request_raw("GET", endpoint), endpoint)

    async def post_json(self, endpoint: str, form: Mapping[str, str | int]) -> Any:
        """POST ``form`` (urlencoded) to ``endpoint``; parse the cleaned body as JSON."""
        return self._parse(await self.request_raw("POST", endpoint, form), endpoint)

    @staticmethod
    def _parse(response: RawResponse, endpoint: str) -> Any:
        try:
            return json.loads(clean_json_text(response.text))
        except ValueError as err:
            raise LupusResponseError(f"{endpoint} did not answer with JSON") from err

    async def stream(self, path_and_query: str) -> AsyncGenerator[bytes]:
        """Yield the body of a long-lived GET (camera passthru), chunk by chunk.

        It is not serialised by the request lock and sends no token (API reference §2:
        cameras use their own connection and Basic auth only), so it never delays polls.
        There is no total timeout, only one per read.
        """
        try:
            async with self._session.get(
                f"{self._base_url}{path_and_query}",
                headers={"Authorization": self._auth_header},
                allow_redirects=False,
                ssl=self._ssl_context,
                timeout=aiohttp.ClientTimeout(
                    total=None,
                    sock_connect=self._timeout.total,
                    sock_read=self._timeout.total,
                ),
            ) as response:
                if response.status == 401:
                    raise LupusAuthenticationError("The panel rejected the credentials")
                if not 200 <= response.status < 300:
                    raise LupusResponseError(
                        f"The camera stream answered HTTP {response.status}",
                        status=response.status,
                    )
                async for chunk in response.content.iter_any():
                    yield chunk
        except TimeoutError:
            raise LupusTimeoutError("Timeout reading the camera stream") from None
        except (aiohttp.ClientError, OSError) as err:
            # ``from None``: aiohttp errors can carry the request URL (camera secrets).
            raise LupusConnectionError(
                f"Cannot reach the panel: {type(err).__name__}"
            ) from None

    async def logout(self) -> None:
        """Call ``/action/logout`` once; never raises for transport errors.

        Without a token there is no session to end, so nothing is sent.
        """
        if self._token is None:
            return
        try:
            await self.request_raw("GET", LOGOUT_ENDPOINT)
        except LupusConnectionError, LupusResponseError, LupusAuthenticationError:
            return
        finally:
            self._token = None
