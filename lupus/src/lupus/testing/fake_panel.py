"""An HTTP fake of the panel (testing-strategy §3), including stateful writes."""

import asyncio
import base64
import json
import secrets
import ssl
import time
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aiohttp import web

from lupus.client import clean_json_text

FIXTURES_DIR = Path(__file__).parent / "fixtures"
DEFAULT_FIXTURE = "synthetic_xt2"
_OWN_ENDPOINTS = frozenset({"tokenGet", "logout"})
WRITE_ENDPOINTS = frozenset(
    {
        "panelCondPost",
        "haExecutePost",
        "deviceSwitchDimmerPost",
        "deviceEditShutterPost",
        "deviceEditThermoPost",
        "deviceEditMeterPost",
        "deviceEditPost",
        "deviceDoUPICPost",
        "nukiCmd",
        "sendSMSPost",
        "smsgwTestPost",
    }
)
_WRITE_OK = {"result": 1, "message": ""}
_REQUIRED_FIELDS = {
    "panelCondPost": ("area", "mode"),
    "haExecutePost": ("exec",),
    "deviceEditPost": ("id",),
}


_BOUNDARY = "frame"
# Two tiny but structurally valid JPEG-like frames (SOI ... EOI); content is irrelevant.
_CAMERA_FRAMES = (
    b"\xff\xd8\xff\xe0FAKE-FRAME-1\xff\xd9",
    b"\xff\xd8\xff\xe0FAKE-FRAME-2\xff\xd9",
)


@dataclass(frozen=True, slots=True)
class LoggedRequest:
    """One request the fake panel received."""

    method: str
    endpoint: str
    form: dict[str, str]
    headers: dict[str, str] = field(repr=False)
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
    password: str = "pass"  # noqa: S105
    token_ttl: float | None = None
    latency: float = 0.0
    apply_delay: float = 0.0
    concurrent_request_error: bool = False
    request_log: list[LoggedRequest] = field(default_factory=list)
    max_concurrent: int = 0
    # Camera passthru (``/action/passthru``): Basic auth only, no token, never serialised.
    camera_frames: list[bytes] = field(default_factory=lambda: list(_CAMERA_FRAMES))
    camera_endless: bool = False
    camera_status: int = 200
    passthru_log: list[LoggedRequest] = field(default_factory=list)
    open_streams: int = 0
    max_open_streams: int = 0
    _runner: web.AppRunner | None = field(default=None, init=False, repr=False)
    _host: str = field(default="127.0.0.1", init=False, repr=False)
    _port: int = field(default=0, init=False, repr=False)
    _tokens: dict[str, float] = field(default_factory=dict, init=False, repr=False)
    _failures: list[int] = field(default_factory=list, init=False, repr=False)
    _in_flight: int = field(default=0, init=False, repr=False)
    _files: dict[str, bytes] = field(default_factory=dict, init=False, repr=False)
    writes: list[LoggedRequest] = field(default_factory=list)
    _write_results: list[tuple[int, str | None]] = field(
        default_factory=list, init=False, repr=False
    )
    _timers: list[asyncio.TimerHandle] = field(
        default_factory=list, init=False, repr=False
    )
    _endpoint_faults: dict[str, list[tuple[int, dict[str, str]]]] = field(
        default_factory=dict, init=False, repr=False
    )

    def _load_fixture(self) -> None:
        folder = Path(self.fixture)
        if not folder.is_dir():
            folder = FIXTURES_DIR / self.fixture
        self._files = {
            path.stem: path.read_bytes() for path in sorted(folder.glob("*.txt"))
        }

    async def start(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        """Start serving. ``port=0`` picks a free port; ``ssl_context`` serves HTTPS."""
        self._load_fixture()
        app = web.Application()
        app.router.add_route("*", "/action/{name}", self._handle)
        self._runner = web.AppRunner(
            app, handle_signals=False, access_log=None, handler_cancellation=True
        )
        await self._runner.setup()
        site = web.TCPSite(self._runner, host, port, ssl_context=ssl_context)
        await site.start()
        self._host = host
        self._port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        """Stop serving and release the socket. Safe to call twice."""
        for timer in self._timers:
            timer.cancel()
        self._timers.clear()
        runner, self._runner = self._runner, None
        if runner is not None:
            await runner.cleanup()

    @property
    def host(self) -> str:
        """``127.0.0.1:<port>`` once started; usable as ``LupusClient`` host."""
        return f"{self._host}:{self._port}"

    def fail_next(self, status: int) -> None:
        """Answer the next non-token request with ``status`` and an empty body."""
        self._failures.append(status)

    def set_response(
        self,
        name: str,
        body: str | bytes | Mapping[str, object],
        *,
        device_id: str | None = None,
    ) -> None:
        """Serve ``body`` for an endpoint (or for one device's form of it)."""
        key = name if device_id is None else f"{name}__{device_id}"
        if isinstance(body, Mapping):
            body = json.dumps(dict(body))
        self._files[key] = body.encode() if isinstance(body, str) else body

    def fail_endpoint(
        self,
        name: str,
        status: int,
        *,
        times: int = 1,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """Answer the next ``times`` requests to ``name`` with ``status``."""
        queue = self._endpoint_faults.setdefault(name, [])
        queue.extend([(status, dict(headers or {}))] * times)

    def clear_faults(self) -> None:
        """Drop every queued failure."""
        self._failures.clear()
        self._endpoint_faults.clear()
        self._write_results.clear()

    def write_result(
        self, result: int, *, times: int = 1, endpoint: str | None = None
    ) -> None:
        """Answer the next ``times`` writes with ``result`` and apply nothing."""
        self._write_results.extend([(result, endpoint)] * times)

    def _document(self, name: str) -> dict[str, Any]:
        return dict(json.loads(clean_json_text(self._files[name].decode())))

    def _store(self, name: str, document: Mapping[str, object]) -> None:
        self._files[name] = json.dumps(document).encode()

    def _apply(self, change: Any, *args: Any) -> None:
        if self.apply_delay > 0:
            loop = asyncio.get_running_loop()
            self._timers.append(loop.call_later(self.apply_delay, change, *args))
        else:
            change(*args)

    def _set_mode(self, area: str, mode: str) -> None:
        document = self._document("panelCondGet")
        document["forms"][f"pcondform{area}"]["mode"] = mode
        document["updates"][f"mode_a{area}"] = f"{{AREA_MODE_{mode}}}"
        self._store("panelCondGet", document)

    def _set_switch(self, area: int, zone: int, on: bool) -> None:
        token, other = (
            ("{WEB_MSG_PSS_ON}", "{WEB_MSG_PSS_OFF}")
            if on
            else ("{WEB_MSG_PSS_OFF}", "{WEB_MSG_PSS_ON}")
        )
        for name, key in (
            ("deviceListGet", "senrows"),
            ("deviceListPSSGet", "pssrows"),
        ):
            if name not in self._files:
                continue
            document = self._document(name)
            changed = False
            for row in document.get(key, []):
                if (int(row.get("area", 0)), int(row.get("zone", -1))) != (area, zone):
                    continue
                changed = True
                if key == "senrows":
                    row["status_ex"] = "1" if on else "0"
                    row["status"] = str(row.get("status", "")).replace(
                        "{WEB_MSG_DIMMER_ON}" if not on else "{WEB_MSG_DIMMER_OFF}",
                        "{WEB_MSG_DIMMER_ON}" if on else "{WEB_MSG_DIMMER_OFF}",
                    )
                else:
                    status = str(row.get("status", "")).replace(other, token)
                    row["status"] = status if token in status else f"{token} {status}"
            if changed:
                self._store(name, document)

    def _set_ssform(self, form: dict[str, str]) -> None:
        """Store a posted settings form, keeping the integer type of numeric settings."""
        name = f"deviceEditGet__{form['id']}"
        previous: Mapping[str, Any] = {}
        if name in self._files:
            previous = self._document(name).get("forms", {}).get("ssform", {})
        stored: dict[str, Any] = {}
        for key, value in form.items():
            was = previous.get(key)
            numeric = value.lstrip("-").isdigit()
            keep_int = isinstance(was, int) and not isinstance(was, bool) and numeric
            stored[key] = int(value) if keep_int else value
        self._store(name, {"forms": {"ssform": stored}})

    def _execute(self, query: str) -> None:
        values = {
            k: v[0]
            for k, v in urllib.parse.parse_qs(query, keep_blank_values=True).items()
        }
        if "sw" in values and values["sw"] in ("on", "off"):
            self._apply(
                self._set_switch,
                int(values["a"]),
                int(values["z"]),
                values["sw"] == "on",
            )

    def _write(self, name: str, form: dict[str, str]) -> web.Response:
        if self._write_results:
            result, only = self._write_results[0]
            if only is None or only == name:
                self._write_results.pop(0)
                return self._json({"result": result, "message": "nope"})
        required = _REQUIRED_FIELDS.get(name, ())
        if any(field not in form for field in required):
            return web.Response(status=400)
        if name == "panelCondPost":
            self._apply(self._set_mode, form["area"], form["mode"])
        elif name == "haExecutePost":
            self._execute(form["exec"])
        elif name == "deviceEditPost":
            self._apply(self._set_ssform, form)
        return self._json(_WRITE_OK)

    def _expected_auth(self) -> str:
        pair = f"{self.username}:{self.password}".encode()
        return f"Basic {base64.b64encode(pair).decode()}"

    def _token_valid(self, token: str | None) -> bool:
        issued = self._tokens.get(token or "")
        if issued is None:
            return False
        return self.token_ttl is None or time.monotonic() - issued < self.token_ttl

    async def _passthru(self, request: web.Request) -> web.StreamResponse:
        self.passthru_log.append(
            LoggedRequest(
                request.method,
                "/action/passthru",
                dict(request.query),
                dict(request.headers),
                self.camera_status,
            )
        )
        if request.headers.get("Authorization") != self._expected_auth():
            return web.Response(status=401)
        if self.camera_status != 200:
            return web.Response(status=self.camera_status)
        response = web.StreamResponse(
            headers={"Content-Type": f"multipart/x-mixed-replace; boundary={_BOUNDARY}"}
        )
        await response.prepare(request)
        self.open_streams += 1
        self.max_open_streams = max(self.max_open_streams, self.open_streams)
        try:
            while True:
                for frame in self.camera_frames:
                    part = (
                        f"--{_BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                        f"Content-Length: {len(frame)}\r\n\r\n"
                    ).encode()
                    await response.write(part + frame + b"\r\n")
                    if self.camera_endless:
                        await asyncio.sleep(0.02)
                if not self.camera_endless:
                    break
            await response.write_eof()
        except ConnectionResetError, asyncio.CancelledError:
            raise
        finally:
            self.open_streams -= 1
        return response

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        if name == "passthru":
            return await self._passthru(request)
        self._in_flight += 1
        self.max_concurrent = max(self.max_concurrent, self._in_flight)
        try:
            form = {k: str(v) for k, v in (await request.post()).items()}
            if self.latency:
                await asyncio.sleep(self.latency)
            response = self._answer(request, name, form)
        finally:
            self._in_flight -= 1
        self.request_log.append(
            LoggedRequest(
                request.method,
                f"/action/{name}",
                form,
                dict(request.headers),
                response.status,
            )
        )
        return response

    def _answer(
        self, request: web.Request, name: str, form: dict[str, str]
    ) -> web.Response:
        if request.headers.get("Authorization") != self._expected_auth():
            return web.Response(status=401)
        if name == "tokenGet":
            token = secrets.token_hex(16)
            self._tokens[token] = time.monotonic()
            return self._json({"result": 1, "message": token})
        if not self._token_valid(request.headers.get("X-Token")):
            return web.Response(status=401)
        if self.concurrent_request_error and self._in_flight > 1:
            return web.Response(status=500, text="concurrent request")
        if queue := self._endpoint_faults.get(name):
            status, headers = queue.pop(0)
            return web.Response(status=status, headers=headers)
        if self._failures:
            return web.Response(status=self._failures.pop(0))
        if name in WRITE_ENDPOINTS:
            if request.method != "POST":
                return web.Response(status=404)
            self.writes.append(
                LoggedRequest(
                    request.method,
                    f"/action/{name}",
                    form,
                    dict(request.headers),
                    200,
                )
            )
            return self._write(name, form)
        if name == "logout":
            self._tokens.pop(request.headers.get("X-Token", ""), None)
            return self._json({"result": 1})
        key = (
            f"{name}__{form['id']}"
            if "id" in form and f"{name}__{form['id']}" in self._files
            else name
        )
        if name in _OWN_ENDPOINTS or key not in self._files:
            return web.Response(status=404)
        return web.Response(body=self._files[key], content_type="application/json")

    @staticmethod
    def _json(payload: dict[str, object]) -> web.Response:
        return web.Response(text=json.dumps(payload), content_type="application/json")
