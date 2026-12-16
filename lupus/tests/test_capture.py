"""run_capture against FakePanel (testing-strategy §2). Read-only by construction."""

from __future__ import annotations

import datetime
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp
import pytest
from helpers import FaultySession, endpoint_name, names

from lupus import LupusClient
from lupus.capture import (
    DEVICE_FORM_ENDPOINTS,
    READ_ONLY_ENDPOINTS,
    CaptureError,
    run_capture,
)
from lupus.redaction import Redactor, find_leaks
from lupus.testing import fake_panel
from lupus.testing.fake_panel import FIXTURES_DIR

if TYPE_CHECKING:
    from conftest import PanelStarter

    from lupus.testing import FakePanel

USER = "adm-ua"
PASSWORD = "Zx9-unique-pw"
DATE = datetime.date(2026, 12, 15)
RAW_IDS = {"dev-1": "SN1A2B3C", "dev-2": "SN4D5E6F", "dev-3": "SN7A8B9C"}
LEAKS = [
    "hunter2",
    "192.168.1.77",
    "camsecret",
    "10.9.8.7",
    "4915112345678",
    "owner@example.org",
    "aa:bb:cc:dd:ee:ff",
    "Living Room",
    "Kitchen Window",
    "Garage Plug",
    *RAW_IDS.values(),
]
STATE_ENDPOINTS = [
    "panelCondGet",
    "deviceListGet",
    "deviceListPSSGet",
    "deviceListUPICGet",
    "nukiGet",
    "ipcamGet",
    "logsGet",
    "systemGet",
    "recordListGet",
]
EXPECTED_FILES = {
    *(f"{e}.txt" for e in STATE_ENDPOINTS),
    *(f"deviceEditGet__dev-{n}.txt" for n in (1, 2, 3)),
    "probe_no_token.txt",
    "probe_bad_token.txt",
    "meta.json",
}
FORBIDDEN = {
    "panelCondPost",
    "haExecutePost",
    "deviceSwitchDimmerPost",
    "nukiCmd",
    "sendSMSPost",
    "smsgwTestPost",
    "deviceEditPost",
    "deviceEditThermoPost",
    "deviceEditShutterPost",
    "deviceEditMeterPost",
    "deviceDoUPICPost",
}


@dataclass
class Captured:
    folder: Path
    out: Path
    panel: FakePanel
    stdout: str
    stderr: str
    source: Path

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.folder.iterdir()}

    def meta(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads((self.folder / "meta.json").read_text())
        return loaded


def make_fixture_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "raw_ids"
) -> Path:
    """A copy of synthetic_xt2 with raw-looking ids, names and leaks, served by name."""
    source = FIXTURES_DIR / "synthetic_xt2"
    root = tmp_path / "fixtures"
    target = root / name
    target.mkdir(parents=True)
    replacements = {
        **RAW_IDS,
        "Device 1": "Living Room",
        "Device 2": "Kitchen Window",
        "Device 3": "Garage Plug",
    }
    for path in source.iterdir():
        data = path.read_bytes()
        file_name = path.name
        for old, new in replacements.items():
            data = data.replace(old.encode(), new.encode())
            file_name = file_name.replace(old, new)
        (target / file_name).write_bytes(data)
    (target / "nukiGet.txt").write_text(
        '{"forms":{"nukiform":{"url1":"http://admin:hunter2@192.168.1.77:8080/x"}}}'
    )
    (target / "ipcamGet.txt").write_text(
        '{"forms":{"ipcamform":{"url1":"rtsp://cam:camsecret@10.9.8.7/live",'
        '"phone":"+4915112345678"}}}'
    )
    (target / "systemGet.txt").write_text(
        '{"forms":{"system":{"hardware":"synthetic","mail":"owner@example.org",'
        '"wlan_mac":"aa:bb:cc:dd:ee:ff"}}}'
    )
    monkeypatch.setattr(fake_panel, "FIXTURES_DIR", root)
    return target


async def capture_from(
    panel: FakePanel,
    session: aiohttp.ClientSession,
    out: Path,
    **kwargs: Any,
) -> Path:
    client = LupusClient(session, panel.host, USER, PASSWORD)
    return await run_capture(client, out, redactor=Redactor([USER, PASSWORD]), **kwargs)


@pytest.fixture
async def captured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    capsys: pytest.CaptureFixture[str],
) -> Captured:
    source = make_fixture_copy(tmp_path, monkeypatch)
    panel = await start_panel(
        fixture="raw_ids",
        username=USER,
        password=PASSWORD,
        concurrent_request_error=True,
    )
    ticks = iter(i * 0.25 for i in range(10_000))
    out = tmp_path / "out"
    folder = await capture_from(
        panel,
        session,
        out,
        samples=3,
        model="XT2",
        firmware="synthetic",
        captured_on=DATE,
        timer=lambda: next(ticks),
    )
    seen = capsys.readouterr()
    return Captured(folder, out, panel, seen.out, seen.err, source)


def normalised(paths: Any) -> set[str]:
    return {endpoint_name(p) for p in paths}


async def test_returns_the_model_firmware_folder(captured: Captured) -> None:
    assert captured.folder == captured.out / "XT2_synthetic"


async def test_writes_exactly_the_documented_file_set(captured: Captured) -> None:
    assert set(captured.files()) == EXPECTED_FILES


async def test_meta_json_content(captured: Captured) -> None:
    meta = captured.meta()
    assert (
        meta["model"],
        meta["firmware"],
        meta["capture_date"],
        meta["synthetic"],
    ) == ("XT2", "synthetic", "2026-12-15", False)


async def test_meta_status_has_one_entry_per_captured_file(
    captured: Captured,
) -> None:
    stems = {Path(n).stem for n in EXPECTED_FILES - {"meta.json"}}
    assert set(captured.meta()["status"]) == stems


@pytest.mark.parametrize(
    "stem",
    [
        *[pytest.param(e, id=e) for e in STATE_ENDPOINTS],
        *[
            pytest.param(f"deviceEditGet__dev-{n}", id=f"edit-dev-{n}")
            for n in (1, 2, 3)
        ],
    ],
)
async def test_meta_status_is_200_for_answered_endpoints(
    captured: Captured, stem: str
) -> None:
    assert captured.meta()["status"][stem] == 200


@pytest.mark.parametrize(
    "stem", [pytest.param("probe_no_token"), pytest.param("probe_bad_token")]
)
async def test_meta_status_records_the_probes(captured: Captured, stem: str) -> None:
    status = captured.meta()["status"][stem]
    assert status in (401, "error")


async def test_redacting_the_metadata_changes_nothing(captured: Captured) -> None:
    text = json.dumps(captured.meta(), indent=2) + "\n"
    assert Redactor().redact(text) == text


@pytest.mark.parametrize(
    "endpoint", ["deviceListGet", "deviceListPSSGet", "deviceListUPICGet"]
)
async def test_latency_has_one_timing_per_sample_in_milliseconds(
    captured: Captured, endpoint: str
) -> None:
    timings = captured.meta()["latency_ms"][endpoint]
    assert timings == [pytest.approx(250.0)] * 3


async def test_device_ids_become_placeholders_in_names_and_contents(
    captured: Captured,
) -> None:
    files = captured.files()
    blob = b"".join(files.values()).decode()
    assert not any(raw in blob or raw in " ".join(files) for raw in RAW_IDS.values())
    assert b'"sid":"dev-1"' in files["deviceListGet.txt"]
    assert b'"szone":2' in files["deviceEditGet__dev-2.txt"]
    assert b'"szone":3' in files["deviceEditGet__dev-3.txt"]


@pytest.mark.parametrize("leak", [pytest.param(v, id=v) for v in LEAKS])
async def test_leaks_of_the_source_panel_are_gone(
    captured: Captured, leak: str
) -> None:
    blob = b"".join(captured.files().values()).decode()
    assert leak not in blob


async def test_every_written_file_passes_find_leaks(captured: Captured) -> None:
    results = {
        name: find_leaks(data.decode(), [USER, PASSWORD])
        for name, data in captured.files().items()
    }
    assert all(leaks == [] for leaks in results.values())


@pytest.mark.parametrize(
    "control",
    [
        pytest.param(b"\t", id="tab"),
        pytest.param(b"\r", id="cr"),
        pytest.param(b"\x0c", id="ff"),
    ],
)
async def test_control_characters_survive_in_written_files(
    captured: Captured, control: bytes
) -> None:
    written = captured.files()["deviceListGet.txt"]
    source = (captured.source / "deviceListGet.txt").read_bytes()
    assert written.count(control) == source.count(control) > 0


async def test_only_read_only_endpoints_were_requested(captured: Captured) -> None:
    requested = set(names(captured.panel))
    allowed = normalised(READ_ONLY_ENDPOINTS) | {"tokenGet", "logout"}
    assert (requested - allowed, requested & FORBIDDEN) == (set(), set())


async def test_the_documented_state_endpoints_are_all_requested(
    captured: Captured,
) -> None:
    assert set(STATE_ENDPOINTS) <= set(names(captured.panel))


async def test_requests_never_overlapped(captured: Captured) -> None:
    assert (
        captured.panel.max_concurrent,
        {r.status for r in captured.panel.request_log} - {200, 401},
    ) == (1, set())


async def test_probes_are_sent_without_and_with_a_wrong_token(
    captured: Captured,
) -> None:
    probes = [
        r
        for r in captured.panel.request_log
        if endpoint_name(r.endpoint) == "panelCondGet"
    ]
    tokens = [
        {k.lower(): v for k, v in r.headers.items()}.get("x-token") for r in probes
    ]
    assert [r.status for r in probes].count(401) == 2
    assert None in tokens


async def test_password_is_nowhere(captured: Captured) -> None:
    blob = b"".join(captured.files().values()).decode()
    assert PASSWORD not in blob + captured.stdout + captured.stderr + str(
        captured.folder
    )


async def test_nothing_is_printed_that_looks_like_content(captured: Captured) -> None:
    assert "WEB_MSG" not in captured.stdout + captured.stderr


async def test_read_only_tables_do_not_contain_write_endpoints() -> None:
    assert normalised(READ_ONLY_ENDPOINTS) & FORBIDDEN == set()
    assert set(STATE_ENDPOINTS) <= normalised(READ_ONLY_ENDPOINTS)


@pytest.mark.parametrize(
    ("endpoint", "types"),
    [
        pytest.param("deviceEditMeterGet", (50,), id="meter"),
        pytest.param("deviceEditShutterGet", (76,), id="shutter"),
        pytest.param("deviceEditThermoGet", (79,), id="thermo"),
    ],
)
async def test_device_form_endpoint_types(
    endpoint: str, types: tuple[int, ...]
) -> None:
    by_name = {endpoint_name(k): v for k, v in DEVICE_FORM_ENDPOINTS.items()}
    assert by_name[endpoint] == types


@pytest.mark.parametrize(
    ("model", "firmware", "folder"),
    [
        pytest.param("XT2", "1.2.3", "XT2_1.2.3", id="plain"),
        pytest.param("XT 2/Plus", "v1+b", "XT_2_Plus_v1+b", id="unsafe-chars"),
        pytest.param("../x", "a b", ".._x_a_b", id="no-path-escape"),
    ],
)
async def test_folder_name_is_sanitised(
    tmp_path: Path,
    panel: FakePanel,
    session: aiohttp.ClientSession,
    model: str,
    firmware: str,
    folder: str,
) -> None:
    client = LupusClient(session, panel.host, "user", "pass")
    result = await run_capture(
        client,
        tmp_path,
        redactor=Redactor(["pass"]),
        samples=1,
        model=model,
        firmware=firmware,
    )
    assert result == tmp_path / folder


async def test_defaults_to_unknown_model_and_today(
    tmp_path: Path, panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    client = LupusClient(session, panel.host, "user", "pass")
    result = await run_capture(client, tmp_path, redactor=Redactor(), samples=1)
    meta = json.loads((result / "meta.json").read_text())
    assert result.name == "unknown_unknown"
    assert datetime.date.fromisoformat(meta["capture_date"]) == datetime.date.today()


async def test_missing_endpoint_is_recorded_and_capture_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
) -> None:
    target = make_fixture_copy(tmp_path, monkeypatch)
    (target / "ipcamGet.txt").unlink()
    panel = await start_panel(fixture="raw_ids", username=USER, password=PASSWORD)
    folder = await capture_from(panel, session, tmp_path / "out", samples=1)
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["status"]["ipcamGet"] == 404
    assert {"systemGet.txt", "recordListGet.txt", "logsGet.txt"} <= {
        p.name for p in folder.iterdir()
    }
    assert meta["status"]["recordListGet"] == 200


@pytest.mark.parametrize(
    "exception",
    [
        pytest.param(aiohttp.ClientConnectionError("down"), id="connection"),
        pytest.param(TimeoutError(), id="timeout"),
    ],
)
async def test_failing_endpoint_is_recorded_as_error_and_capture_continues(
    tmp_path: Path,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
    exception: BaseException,
) -> None:
    panel = await start_panel()
    client = LupusClient(
        FaultySession(exception, fail_suffix="nukiGet", real=session),  # type: ignore[arg-type]
        panel.host,
        "user",
        "pass",
    )
    folder = await run_capture(client, tmp_path, redactor=Redactor(), samples=1)
    meta = json.loads((folder / "meta.json").read_text())
    assert (meta["status"]["nukiGet"], meta["status"]["systemGet"]) == ("error", 200)


async def test_unreachable_panel_error_names_the_cause_but_not_the_host(
    tmp_path: Path,
) -> None:
    client = LupusClient(
        FaultySession(aiohttp.ClientConnectionError("panel.secret:443")),  # type: ignore[arg-type]
        "panel.secret",
        "user",
        "pass",
    )
    with pytest.raises(CaptureError) as excinfo:
        await run_capture(client, tmp_path, redactor=Redactor(), samples=1)
    message = str(excinfo.value)
    assert "could not be reached" in message
    assert "ClientConnectionError" in message
    assert "panel.secret" not in message


class _NoRedaction(Redactor):
    def redact(self, text: str) -> str:
        return text


async def test_a_leak_slipping_through_raises_and_writes_nothing_for_that_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
) -> None:
    target = make_fixture_copy(tmp_path, monkeypatch, "leaky")
    (target / "panelCondGet.txt").write_text('{"x":"10.1.2.3"}')
    panel = await start_panel(fixture="leaky", username=USER, password=PASSWORD)
    client = LupusClient(session, panel.host, USER, PASSWORD)
    out = tmp_path / "out"
    with pytest.raises(CaptureError) as excinfo:
        await run_capture(client, out, redactor=_NoRedaction(), samples=1)
    written = [p for p in out.rglob("*") if p.is_file()]
    assert "10.1.2.3" not in str(excinfo.value)
    assert [p.name for p in written if p.name == "panelCondGet.txt"] == []
    assert all(b"10.1.2.3" not in p.read_bytes() for p in written)


async def test_event_times_move_to_a_fixed_date_and_keep_their_spacing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_panel: PanelStarter,
    session: aiohttp.ClientSession,
) -> None:
    target = make_fixture_copy(tmp_path, monkeypatch, "timed")
    (target / "logsGet.txt").write_text(
        '{"logrows":[{"log_time":"1800000000"},{"log_time":"1799999000"}]}'
    )
    (target / "recordListGet.txt").write_text(
        '{"logrows":[{"time" : 1799990000},{"time":""}]}'
    )
    panel = await start_panel(fixture="timed", username=USER, password=PASSWORD)
    client = LupusClient(session, panel.host, USER, PASSWORD)
    folder = await run_capture(client, tmp_path / "out", redactor=Redactor())

    newest = 946728000  # 2000-01-01 12:00 UTC
    assert (folder / "logsGet.txt").read_text() == (
        f'{{"logrows":[{{"log_time":"{newest}"}},{{"log_time":"{newest - 1000}"}}]}}'
    )
    assert (folder / "recordListGet.txt").read_text() == (
        f'{{"logrows":[{{"time" : {newest - 10000}}},{{"time":""}}]}}'
    )
