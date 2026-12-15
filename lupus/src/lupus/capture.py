"""Read-only capture of panel responses: ``python -m lupus.capture`` (testing-strategy §2).

Credentials come only from the environment: ``LUPUS_HOST``, ``LUPUS_USER``,
``LUPUS_PASSWORD``, optional ``LUPUS_HTTPS=1`` and ``LUPUS_VERIFY_SSL=1``. There are no
credential flags. This module only ever sends the requests in ``READ_ONLY_ENDPOINTS``;
writing to a panel is not possible from here.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .client import LupusClient
from .redaction import Redactor

READ_ONLY_ENDPOINTS: frozenset[str] = frozenset()
"""Every endpoint the capture may call (all of them read state only)."""

DEVICE_FORM_ENDPOINTS: Mapping[str, tuple[int, ...]] = {}
"""Endpoint → device types that get it. ``deviceEditGet`` goes to every device."""


class CaptureError(Exception):
    """The capture could not be completed (message never contains credentials)."""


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
      ``nukiGet``, ``ipcamGet``, ``logsGet``, ``systemGet``, ``recordListGet``);
    - ``<endpoint>__<dev-N>.txt`` for the per-device forms: ``deviceEditGet`` for every
      device, ``deviceEditMeterGet`` (type 50), ``deviceEditShutterGet`` (76) and
      ``deviceEditThermoGet`` (79);
    - ``probe_no_token.txt`` and ``probe_bad_token.txt``: ``panelCondGet`` without and with
      a wrong ``X-Token`` (API reference §8 item 2);
    - ``meta.json`` with ``model``, ``firmware``, ``capture_date`` (ISO), ``synthetic: false``,
      ``status`` (file stem → HTTP status, or ``"error"``) and ``latency_ms`` (endpoint →
      list of ``samples`` timings for the list endpoints, ``timer`` in seconds).

    Device ids found in the three device lists are registered with the redactor before
    anything is written, so file names and contents carry ``dev-N`` only. An endpoint that
    answers with an error status or fails is recorded in ``meta.json`` and does not stop the
    capture. Every body is passed through ``redactor.redact``; if ``find_leaks`` still finds
    something, raise ``CaptureError`` before writing that file. Bodies are written as raw
    bytes after redaction (control characters survive). Returns the fixture folder.
    """
    raise NotImplementedError


def settings_from_env(env: Mapping[str, str]) -> tuple[str, str, str, bool, bool]:
    """``(host, user, password, https, verify_ssl)`` from ``LUPUS_*`` variables.

    ``https`` is true if ``LUPUS_HTTPS`` is ``1``; ``verify_ssl`` only if
    ``LUPUS_VERIFY_SSL`` is ``1``. A missing ``LUPUS_HOST``, ``LUPUS_USER`` or
    ``LUPUS_PASSWORD`` raises ``CaptureError`` naming the variable (never its value).
    """
    raise NotImplementedError


def main(
    argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None
) -> int:
    """Command line entry. Flags: ``--out DIR`` (required), ``--samples N`` (default 5),
    ``--model TEXT``, ``--firmware TEXT``. No credential flags, no write flags. Returns the
    exit code (0 ok, 1 on ``CaptureError`` or a connection or authentication error, with a
    message that never contains credentials). Prints the written file names only."""
    raise NotImplementedError
