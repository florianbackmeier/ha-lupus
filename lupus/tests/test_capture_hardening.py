"""Capture hardening: token redaction, two passes, meta check, sample clamp, main."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp
import pytest
from aiohttp import web
from helpers import endpoint_name, names
from test_capture import PASSWORD, USER, make_fixture_copy

from lupus import LupusClient
from lupus import capture as capture_module
from lupus.capture import (
    MAX_SAMPLES,
    READ_ONLY_ENDPOINTS,
    CaptureError,
    main,
    run_capture,
)
from lupus.redaction import Redactor

if TYPE_CHECKING:
    from conftest import Handler, PanelStarter, ServerStarter

    from lupus.testing import FakePanel

ENV_USER = "cli-user-7"
ENV_PASSWORD = "Qw3-cli-secret"


async def test_renewed_tokens_never_appear_in_output(
    tmp_path: Path, start_server: ServerStarter, session: aiohttp.ClientSession
) -> None:
    issued: list[str] = []

    async def token(_: web.Request) -> web.StreamResponse:
        issued.append(f"tok-{len(issued) + 1}-Zk{len(issued) * 7919}")
        return web.json_response({"result": 1, "message": issued[-1]})

    async def echo(request: web.Request) -> web.StreamResponse:
        return web.json_response(
            {"rows": [], "senrows": [], "echo": request.headers.get("X-Token", "")}
        )

    routes: dict[str, Handler] = {endpoint_name(e): echo for e in READ_ONLY_ENDPOINTS}
    host = await start_server({**routes, "tokenGet": token})
    client = LupusClient(session, host, "u", "p", token_ttl=0.0)
    folder = await run_capture(client, tmp_path, redactor=Redactor(), samples=2)
    written = "".join(p.read_text() for p in folder.iterdir())
    assert len(issued) > 3
    assert [t for t in issued if t in written] == []


async def test_a_name_found_only_in_the_device_list_is_removed_from_earlier_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
) -> None:
    target = make_fixture_copy(tmp_path, monkeypatch)
    (target / "logsGet.txt").write_text(
        '{"logrows":[{"log_time":"2026-12-15 10:00:00",'
        '"msg":"Max Mustermann armed the system"}]}'
    )
    (target / "deviceListGet.txt").write_text(
        '{"senrows":[{"sid":"SN1A2B3C","name":"Max Mustermann","type":4}]}'
    )
    panel = await start_panel(fixture="raw_ids", username=USER, password=PASSWORD)
    client = LupusClient(session, panel.host, USER, PASSWORD)
    folder = await run_capture(
        client, tmp_path / "out", redactor=Redactor([USER, PASSWORD]), samples=1
    )
    blob = "".join(p.read_text() for p in folder.iterdir())
    assert "Mustermann" not in blob


@pytest.mark.parametrize(
    ("model", "firmware"),
    [
        pytest.param("owner@example.org", "1.0", id="email-in-model"),
        pytest.param("XT2", "me@example.org", id="email-in-firmware"),
        pytest.param("XT2", "10.0.0.5", id="ip-in-firmware"),
        pytest.param("192.168.1.20", "1.0", id="ip-in-model"),
    ],
)
async def test_leaky_meta_values_raise_and_write_nothing(
    tmp_path: Path,
    panel: FakePanel,
    session: aiohttp.ClientSession,
    model: str,
    firmware: str,
) -> None:
    client = LupusClient(session, panel.host, "user", "pass")
    out = tmp_path / "out"
    with pytest.raises(CaptureError) as excinfo:
        await run_capture(
            client, out, redactor=Redactor(), samples=1, model=model, firmware=firmware
        )
    written = [p for p in out.rglob("*") if p.is_file()]
    assert written == []
    assert not any(
        v in str(excinfo.value) for v in ("example.org", "10.0.0.5", "192.168.1.20")
    )


def test_max_samples_is_twenty() -> None:
    assert MAX_SAMPLES == 20


@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        pytest.param(1000, 20, id="clamped-high"),
        pytest.param(0, 1, id="clamped-low"),
        pytest.param(-5, 1, id="negative"),
        pytest.param(3, 3, id="inside"),
    ],
)
async def test_samples_are_clamped(
    tmp_path: Path,
    panel: FakePanel,
    session: aiohttp.ClientSession,
    samples: int,
    expected: int,
) -> None:
    client = LupusClient(session, panel.host, "user", "pass")
    folder = await run_capture(client, tmp_path, redactor=Redactor(), samples=samples)
    timings = json.loads((folder / "meta.json").read_text())["latency_ms"]
    requests = [
        r for r in panel.request_log if endpoint_name(r.endpoint) == "deviceListGet"
    ]
    assert len(timings["deviceListGet"]) == expected
    assert len(requests) <= expected + 1
    assert len(requests) <= MAX_SAMPLES + 1


async def test_main_always_logs_out_last(
    tmp_path: Path, start_panel: PanelStarter
) -> None:
    panel = await start_panel(username=ENV_USER, password=ENV_PASSWORD)
    env = {
        "LUPUS_HOST": panel.host,
        "LUPUS_USER": ENV_USER,
        "LUPUS_PASSWORD": ENV_PASSWORD,
    }
    code = await asyncio.to_thread(
        main, ["--out", str(tmp_path), "--samples", "1"], env
    )
    last = panel.request_log[-1]
    assert (code, last.method, endpoint_name(last.endpoint)) == (0, "GET", "logout")


async def test_unexpected_exceptions_exit_1_without_the_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def boom(client: LupusClient, *_: object, **__: object) -> Path:
        await client.request_raw("GET", "/action/panelCondGet")
        raise ValueError("host-secret")

    monkeypatch.setattr(capture_module, "run_capture", boom)
    panel = await start_panel(username=ENV_USER, password=ENV_PASSWORD)
    env = {
        "LUPUS_HOST": panel.host,
        "LUPUS_USER": ENV_USER,
        "LUPUS_PASSWORD": ENV_PASSWORD,
    }
    code = await asyncio.to_thread(main, ["--out", str(tmp_path)], env)
    seen = capsys.readouterr()
    assert code == 1
    assert "error: unexpected ValueError" in seen.err
    assert "host-secret" not in seen.out + seen.err
    assert names(panel)[-1] == "logout"


class _TokenlessClient(LupusClient):
    """A client that reports no current token (nothing to register for redaction)."""

    @property
    def token(self) -> str | None:
        return None


async def test_capture_works_when_the_client_reports_no_token(
    tmp_path: Path, panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    client = _TokenlessClient(session, panel.host, "user", "pass")
    folder = await run_capture(client, tmp_path, redactor=Redactor(), samples=1)
    assert (folder / "meta.json").is_file()
