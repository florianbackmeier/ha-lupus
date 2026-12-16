"""Read-only capture of panel responses: ``python -m lupus.capture`` (testing-strategy §2).

Credentials come only from the environment: ``LUPUS_HOST``, ``LUPUS_USER``,
``LUPUS_PASSWORD``, optional ``LUPUS_HTTPS=1`` and ``LUPUS_VERIFY_SSL=1``. There are no
credential flags. This module only ever sends the requests in ``READ_ONLY_ENDPOINTS``;
writing to a panel is not possible from here.
"""

import argparse
import asyncio
import datetime
import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import aiohttp

from .client import LupusClient, RawResponse, clean_json_text
from .exceptions import LupusConnectionError, LupusError
from .redaction import Redactor

_LIST_ENDPOINTS: tuple[tuple[str, tuple[str, ...], Mapping[str, str | int]], ...] = (
    ("/action/panelCondGet", ("GET",), {}),
    ("/action/deviceListGet", ("GET",), {}),
    ("/action/deviceListPSSGet", ("GET",), {}),
    ("/action/deviceListUPICGet", ("GET",), {}),
    ("/action/nukiGet", ("GET",), {}),
    ("/action/ipcamGet", ("GET",), {}),
    ("/action/logsGet", ("POST",), {"max_count": 10}),
    # Method unknown (API reference §3, §8): try GET, then POST.
    ("/action/systemGet", ("GET", "POST"), {}),
    ("/action/recordListGet", ("GET", "POST"), {}),
)

DEVICE_FORM_ENDPOINTS: Mapping[str, tuple[int, ...]] = {
    "deviceEditGet": (),
    "deviceEditMeterGet": (50,),
    "deviceEditShutterGet": (76,),
    "deviceEditThermoGet": (79,),
}
"""Endpoint → device types that get it. An empty tuple means every device."""

READ_ONLY_ENDPOINTS: frozenset[str] = frozenset(
    {path for path, _, _ in _LIST_ENDPOINTS}
    | {f"/action/{name}" for name in DEVICE_FORM_ENDPOINTS}
)
"""Every endpoint (full path) the capture may call; all of them read state only."""

MAX_SAMPLES = 20

_EVENT_TIME_FILES = ("logsGet", "recordListGet")
_EVENT_TIME = re.compile(r'("(?:log_time|time)"\s*:\s*"?)(\d{9,11})(?!\d)')
NEWEST_EVENT_TIME = 946728000
"""2000-01-01 12:00 UTC: where the newest captured event is moved to."""

_DEVICE_LISTS = (
    ("deviceListGet", "senrows"),
    ("deviceListPSSGet", "pssrows"),
    ("deviceListUPICGet", "upicrows"),
)


class CaptureError(Exception):
    """The capture could not be completed (message never contains credentials)."""


async def _read(
    client: LupusClient,
    method: str,
    endpoint: str,
    form: Mapping[str, str | int],
    redactor: Redactor | None = None,
) -> RawResponse:
    if endpoint not in READ_ONLY_ENDPOINTS:
        raise CaptureError(f"{endpoint} is not a read-only endpoint")
    response = await client.request_raw(
        method, endpoint, form or None, check_status=False
    )
    if redactor is not None and client.token:
        redactor.add_secret(client.token)
    return response


def _rows(raw: bytes, key: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(clean_json_text(raw.decode("utf-8", errors="replace")))
        rows = data[key]
    except ValueError, KeyError, TypeError:
        return []
    return [row for row in rows if isinstance(row, dict)]


def _device_ids(bodies: Mapping[str, bytes]) -> list[tuple[str, int | None]]:
    devices: dict[str, int | None] = {}
    for stem, key in _DEVICE_LISTS:
        for row in _rows(bodies.get(stem, b""), key):
            dev = row.get("id") or row.get("sid")
            if not dev:
                continue
            raw_type = row.get("type", row.get("stype"))
            try:
                devices[str(dev)] = int(str(raw_type))
            except TypeError, ValueError:
                devices.setdefault(str(dev), None)
    return list(devices.items())


def shift_event_times(texts: Mapping[str, str]) -> dict[str, str]:
    """Move all event times by one offset, so that real dates and hours are not kept.

    Order and spacing survive, within and across the log and the alarm history.
    """
    times = [
        int(match[2])
        for stem in _EVENT_TIME_FILES
        for match in _EVENT_TIME.finditer(texts.get(stem, ""))
    ]
    shifted = dict(texts)
    if not times:
        return shifted
    offset = NEWEST_EVENT_TIME - max(times)
    for stem in _EVENT_TIME_FILES:
        if stem in shifted:
            shifted[stem] = _EVENT_TIME.sub(
                lambda match: f"{match[1]}{int(match[2]) + offset}", shifted[stem]
            )
    return shifted


async def run_capture(
    client: LupusClient,
    out_dir: Path,
    *,
    redactor: Redactor,
    samples: int = 5,
    model: str = "unknown",
    firmware: str = "unknown",
    captured_on: datetime.date | None = None,
    timer: Callable[[], float] | None = None,
) -> Path:
    """Capture every read endpoint and write the redacted fixture set.

    The fixture folder is ``out_dir/<model>_<firmware>`` (characters other than letters,
    digits, ``.``, ``-`` and ``+`` become ``_``). It receives:

    - ``<endpoint>.txt`` per endpoint in the API reference §3 that reads state
      (``panelCondGet``, ``deviceListGet``, ``deviceListPSSGet``, ``deviceListUPICGet``,
      ``nukiGet``, ``ipcamGet``, ``logsGet``, ``systemGet``, ``recordListGet``), only when
      the panel answered 2xx;
    - ``<endpoint>__<dev-N>.txt`` for the per-device forms: ``deviceEditGet`` for every
      device, ``deviceEditMeterGet`` (type 50), ``deviceEditShutterGet`` (76) and
      ``deviceEditThermoGet`` (79);
    - ``probe_no_token.txt`` and ``probe_bad_token.txt``: ``panelCondGet`` without and with
      a wrong ``X-Token``, written whatever the status (API reference §8 item 2);
    - ``meta.json`` with ``model``, ``firmware``, ``capture_date`` (ISO), ``synthetic: false``,
      ``status`` (file stem → HTTP status), ``method`` (stem → HTTP method, probes omitted)
      and ``latency_ms`` (endpoint → ``samples`` timings, ``timer`` in seconds).

    Everything is fetched and redacted before anything is written, so a leak leaves the
    folder untouched. Device ids found in the three device lists are registered with the
    redactor first, so file names and contents carry ``dev-N`` only. Returns the folder.
    """
    clock = timer or time.perf_counter
    status: dict[str, int | str] = {}
    methods: dict[str, str] = {}
    latency: dict[str, list[float]] = {}
    bodies: dict[str, bytes] = {}

    for endpoint, allowed, form in _LIST_ENDPOINTS:
        stem = endpoint.rsplit("/", 1)[-1]
        for method in allowed:
            timings: list[float] = []
            response = None
            for _ in range(min(max(samples, 1), MAX_SAMPLES)):
                started = clock()
                try:
                    response = await _read(client, method, endpoint, form, redactor)
                except LupusConnectionError as err:
                    if stem == "panelCondGet":
                        message = f"the panel could not be reached ({err})"
                        raise CaptureError(message) from err
                    response = None
                timings.append(round((clock() - started) * 1000, 1))
            latency[stem], methods[stem] = timings, method
            if response is None:
                status[stem] = "error"
                break
            status[stem] = response.status
            if 200 <= response.status < 300:
                bodies[stem] = response.body
                break

    devices = _device_ids(bodies)
    placeholders = {raw: redactor.add_identifier(raw) for raw, _ in devices}
    for raw, dev_type in devices:
        for name, types in DEVICE_FORM_ENDPOINTS.items():
            if types and dev_type not in types:
                continue
            stem = f"{name}__{placeholders[raw]}"
            methods[stem] = "POST"
            try:
                response = await _read(
                    client, "POST", f"/action/{name}", {"id": raw}, redactor
                )
            except LupusConnectionError:
                status[stem] = "error"
                continue
            status[stem] = response.status
            if 200 <= response.status < 300:
                bodies[stem] = response.body

    probes = (
        ("probe_no_token", {"send_token": False}),
        ("probe_bad_token", {"token_override": "invalid"}),
    )
    # No "method" entry: the probes are always GET, and the redactor would blank a
    # value under a key that contains "token".
    for stem, options in probes:
        try:
            response = await client.request_raw(
                "GET", "/action/panelCondGet", check_status=False, **options
            )
        except LupusConnectionError:
            status[stem] = "error"
            continue
        if client.token:
            redactor.add_secret(client.token)
        status[stem] = response.status
        bodies[stem] = response.body

    # Two passes: a name learned from one body is also removed from free text in the others.
    texts = {s: b.decode("utf-8", errors="surrogateescape") for s, b in bodies.items()}
    for _ in range(2):
        texts = {stem: redactor.redact(text) for stem, text in texts.items()}
    redacted: dict[str, bytes] = {}
    for stem, text in shift_event_times(texts).items():
        found = redactor.leaks(text)
        if found:
            raise CaptureError(f"redaction left {', '.join(found)} in {stem}")
        redacted[stem] = text.encode("utf-8", errors="surrogateescape")

    name = re.sub(r"[^A-Za-z0-9.+-]", "_", f"{model}_{firmware}")
    meta = {
        "model": model,
        "firmware": firmware,
        "capture_date": (captured_on or datetime.date.today()).isoformat(),
        "synthetic": False,
        "status": status,
        "method": methods,
        "latency_ms": latency,
    }
    meta_text = json.dumps(meta, indent=2) + "\n"
    found = redactor.leaks(meta_text + name)
    if found:
        raise CaptureError(f"--model/--firmware contain {', '.join(found)}")
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    for stem, body in redacted.items():
        (folder / f"{stem}.txt").write_bytes(body)
    (folder / "meta.json").write_text(meta_text)
    return folder


def settings_from_env(env: Mapping[str, str]) -> tuple[str, str, str, bool, bool]:
    """``(host, user, password, https, verify_ssl)`` from ``LUPUS_*`` variables.

    ``https`` is true if ``LUPUS_HTTPS`` is ``1``; ``verify_ssl`` only if
    ``LUPUS_VERIFY_SSL`` is ``1``. A missing ``LUPUS_HOST``, ``LUPUS_USER`` or
    ``LUPUS_PASSWORD`` raises ``CaptureError`` naming the variable (never its value).
    """
    values: list[str] = []
    for name in ("LUPUS_HOST", "LUPUS_USER", "LUPUS_PASSWORD"):
        if not env.get(name):
            raise CaptureError(f"{name} is not set")
        values.append(env[name])
    return (
        values[0],
        values[1],
        values[2],
        env.get("LUPUS_HTTPS") == "1",
        env.get("LUPUS_VERIFY_SSL") == "1",
    )


async def _capture_from_settings(
    settings: tuple[str, str, str, bool, bool], args: argparse.Namespace
) -> list[str]:
    host, user, password, https, verify_ssl = settings
    connector = aiohttp.TCPConnector(limit=1)
    async with aiohttp.ClientSession(connector=connector) as session:
        client = LupusClient(
            session, host, user, password, https=https, verify_ssl=verify_ssl
        )
        redactor = Redactor([password, user, host])
        try:
            folder = await run_capture(
                client,
                Path(args.out),
                redactor=redactor,
                samples=args.samples,
                model=args.model,
                firmware=args.firmware,
            )
        finally:
            await client.logout()
    return sorted(path.name for path in folder.iterdir())


def main(
    argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None
) -> int:
    """Command line entry. Flags: ``--out DIR`` (required), ``--samples N`` (default 5),
    ``--model TEXT``, ``--firmware TEXT``. No credential flags, no write flags. Returns the
    exit code (0 ok, 1 on ``CaptureError`` or a connection or authentication error, with a
    message that never contains credentials). Prints the written file names only."""
    parser = argparse.ArgumentParser(
        prog="python -m lupus.capture", description=__doc__
    )
    parser.add_argument("--out", required=True)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--model", default="unknown")
    parser.add_argument("--firmware", default="unknown")
    args = parser.parse_args(argv)
    try:
        settings = settings_from_env(os.environ if env is None else env)
        names = asyncio.run(_capture_from_settings(settings, args))
    except (CaptureError, LupusError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except Exception as err:
        # A traceback could show the host from the environment.
        print(f"error: unexpected {type(err).__name__}", file=sys.stderr)
        return 1
    print("\n".join(names))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
