"""run_capture tolerates odd panel answers and records transport failures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp
import pytest
from helpers import FaultySession, endpoint_name, names
from test_capture import PASSWORD, USER, capture_from, make_fixture_copy

from lupus import LupusClient
from lupus.capture import CaptureError, _read, run_capture
from lupus.redaction import Redactor

if TYPE_CHECKING:
    from conftest import PanelStarter

    from lupus.testing import FakePanel

FORM_ENDPOINTS = {"deviceEditMeterGet", "deviceEditShutterGet", "deviceEditThermoGet"}


async def _capture_with_device_list(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    body: bytes,
) -> tuple[Path, FakePanel]:
    target = make_fixture_copy(tmp_path, monkeypatch)
    (target / "deviceListGet.txt").write_bytes(body)
    panel = await start_panel(fixture="raw_ids", username=USER, password=PASSWORD)
    folder = await capture_from(panel, session, tmp_path / "out", samples=1)
    return folder, panel


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b"<html>login</html>", id="not-json"),
        pytest.param(b"", id="empty"),
        pytest.param(b'{"unixtime":0}', id="no-rows-key"),
        pytest.param(b'{"senrows":[{"name":"x","type":4}]}', id="row-without-id"),
        pytest.param(b'{"senrows":"nope"}', id="rows-not-a-list"),
        pytest.param(b'{"senrows":[5,null]}', id="rows-not-objects"),
    ],
)
async def test_odd_device_list_is_tolerated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    body: bytes,
) -> None:
    folder, _ = await _capture_with_device_list(
        tmp_path, monkeypatch, start_panel, session, body
    )
    files = {p.name for p in folder.iterdir()}
    assert {"meta.json", "deviceListGet.txt", "deviceEditGet__dev-1.txt"} <= files


async def test_non_numeric_type_still_gets_the_device_form_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
) -> None:
    body = b'{"senrows":[{"sid":"SN1A2B3C","type":"abc"}]}'
    folder, panel = await _capture_with_device_list(
        tmp_path, monkeypatch, start_panel, session, body
    )
    assert (folder / "deviceEditGet__dev-1.txt").is_file()
    assert FORM_ENDPOINTS & set(names(panel)) == set()


@pytest.mark.parametrize(
    ("type_", "endpoint"),
    [
        pytest.param(50, "deviceEditMeterGet", id="meter"),
        pytest.param(76, "deviceEditShutterGet", id="shutter"),
        pytest.param(79, "deviceEditThermoGet", id="thermo"),
    ],
)
async def test_typed_devices_get_their_extra_form(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    type_: int,
    endpoint: str,
) -> None:
    body = json.dumps({"senrows": [{"sid": "SN1A2B3C", "type": type_}]}).encode()
    _, panel = await _capture_with_device_list(
        tmp_path, monkeypatch, start_panel, session, body
    )
    forms = [r.form for r in panel.request_log if endpoint_name(r.endpoint) == endpoint]
    assert forms == [{"id": "SN1A2B3C"}]


async def test_read_refuses_endpoints_outside_the_read_only_set(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    client = LupusClient(session, panel.host, "user", "pass")
    with pytest.raises(CaptureError):
        await _read(client, "POST", "/action/panelCondPost", {"area": 1, "mode": 1})
    assert panel.request_log == []


class _ProbeFailingSession(FaultySession):
    """Fails panelCondGet requests that do not carry the legitimate token."""

    def __init__(self, real: aiohttp.ClientSession) -> None:
        super().__init__(aiohttp.ClientConnectionError("probe down"), real=real)
        self.good_token: str | None = None

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        token = kwargs["headers"].get("X-Token")
        self.good_token = self.good_token or token
        is_probe = str(url).endswith("panelCondGet") and token != self.good_token
        return (
            super().request(method, url, **kwargs)
            if is_probe
            else self._real.request(method, url, **kwargs)  # type: ignore[union-attr]
        )


async def test_probe_transport_failures_are_recorded_and_capture_continues(
    tmp_path: Path, panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    stand_in = _ProbeFailingSession(session)
    client = LupusClient(stand_in, panel.host, "user", "pass")  # type: ignore[arg-type]
    folder = await run_capture(client, tmp_path, redactor=Redactor(), samples=1)
    status = json.loads((folder / "meta.json").read_text())["status"]
    assert (
        status["probe_no_token"],
        status["probe_bad_token"],
        status["systemGet"],
    ) == (
        "error",
        "error",
        200,
    )


async def test_device_form_transport_failures_are_recorded(
    tmp_path: Path, panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    stand_in = FaultySession(
        aiohttp.ClientConnectionError("down"), fail_suffix="deviceEditGet", real=session
    )
    client = LupusClient(stand_in, panel.host, "user", "pass")  # type: ignore[arg-type]
    folder = await run_capture(client, tmp_path, redactor=Redactor(), samples=1)
    status = json.loads((folder / "meta.json").read_text())["status"]
    assert [status[f"deviceEditGet__dev-{n}"] for n in (1, 2, 3)] == ["error"] * 3
    assert status["systemGet"] == 200
