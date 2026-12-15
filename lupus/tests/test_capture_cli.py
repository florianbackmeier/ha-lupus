"""settings_from_env and main of the capture CLI."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest

from lupus.capture import CaptureError, main, settings_from_env

if TYPE_CHECKING:
    from pathlib import Path

    from conftest import PanelStarter

USER = "cli-user-7"
PASSWORD = "Qw3-cli-secret"
BASE_ENV = {
    "LUPUS_HOST": "panel.example",
    "LUPUS_USER": USER,
    "LUPUS_PASSWORD": PASSWORD,
}


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        pytest.param(
            {}, ("panel.example", USER, PASSWORD, False, False), id="defaults"
        ),
        pytest.param(
            {"LUPUS_HTTPS": "1"},
            ("panel.example", USER, PASSWORD, True, False),
            id="https",
        ),
        pytest.param(
            {"LUPUS_HTTPS": "0"},
            ("panel.example", USER, PASSWORD, False, False),
            id="https-0",
        ),
        pytest.param(
            {"LUPUS_HTTPS": "1", "LUPUS_VERIFY_SSL": "1"},
            ("panel.example", USER, PASSWORD, True, True),
            id="verify",
        ),
        pytest.param(
            {"LUPUS_VERIFY_SSL": "yes"},
            ("panel.example", USER, PASSWORD, False, False),
            id="verify-only-for-1",
        ),
    ],
)
def test_settings_from_env(
    extra: dict[str, str], expected: tuple[str, str, str, bool, bool]
) -> None:
    assert settings_from_env({**BASE_ENV, **extra}) == expected


@pytest.mark.parametrize("missing", ["LUPUS_HOST", "LUPUS_USER", "LUPUS_PASSWORD"])
def test_settings_from_env_names_the_missing_variable_only(missing: str) -> None:
    env = {k: v for k, v in BASE_ENV.items() if k != missing}
    with pytest.raises(CaptureError) as excinfo:
        settings_from_env(env)
    message = str(excinfo.value)
    assert missing in message
    assert not any(value in message for value in env.values())


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--out", "x", "--host", "h"], id="host"),
        pytest.param(["--out", "x", "--password", "p"], id="password"),
        pytest.param(["--out", "x", "--user", "u"], id="user"),
        pytest.param(["--out", "x", "--allow-write", "dev"], id="allow-write"),
        pytest.param(["--out", "x", "--allow-arm"], id="allow-arm"),
        pytest.param([], id="out-required"),
        pytest.param(["--out", "x", "--samples", "many"], id="samples-not-int"),
    ],
)
def test_argument_errors_exit_with_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(argv, BASE_ENV)
    assert excinfo.value.code == 2


@pytest.mark.parametrize("missing", ["LUPUS_HOST", "LUPUS_USER", "LUPUS_PASSWORD"])
def test_main_missing_environment_exits_1_naming_the_variable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    env = {k: v for k, v in BASE_ENV.items() if k != missing}
    code = main(["--out", str(tmp_path)], env)
    seen = capsys.readouterr()
    text = seen.out + seen.err
    assert (code, missing in text) == (1, True)
    assert not any(value in text for value in env.values())
    assert list(tmp_path.iterdir()) == []


async def test_main_captures_and_prints_only_file_names(
    tmp_path: Path,
    start_panel: PanelStarter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    panel = await start_panel(username=USER, password=PASSWORD)
    env = {**BASE_ENV, "LUPUS_HOST": panel.host}
    argv = [
        "--out",
        str(tmp_path),
        "--samples",
        "2",
        "--model",
        "XT3",
        "--firmware",
        "9.9",
    ]
    code = await asyncio.to_thread(main, argv, env)
    seen = capsys.readouterr()
    meta = json.loads((tmp_path / "XT3_9.9" / "meta.json").read_text())
    assert code == 0
    assert (meta["model"], meta["firmware"], meta["synthetic"]) == ("XT3", "9.9", False)
    assert len(meta["latency_ms"]["deviceListGet"]) == 2
    assert "panelCondGet.txt" in seen.out + seen.err
    assert PASSWORD not in seen.out + seen.err
    assert "WEB_MSG" not in seen.out + seen.err


async def test_main_default_samples_is_five(
    tmp_path: Path, start_panel: PanelStarter
) -> None:
    panel = await start_panel(username=USER, password=PASSWORD)
    env = {**BASE_ENV, "LUPUS_HOST": panel.host}
    code = await asyncio.to_thread(main, ["--out", str(tmp_path)], env)
    meta = json.loads(
        await asyncio.to_thread((tmp_path / "unknown_unknown" / "meta.json").read_text)
    )
    assert (code, len(meta["latency_ms"]["deviceListGet"])) == (0, 5)


async def test_main_wrong_password_exits_1_without_leaking(
    tmp_path: Path,
    start_panel: PanelStarter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    panel = await start_panel(username=USER, password="the-right-one-99")
    env = {**BASE_ENV, "LUPUS_HOST": panel.host}
    code = await asyncio.to_thread(main, ["--out", str(tmp_path)], env)
    seen = capsys.readouterr()
    assert code == 1
    assert PASSWORD not in seen.out + seen.err


async def test_main_unreachable_panel_exits_1_without_leaking(
    tmp_path: Path,
    start_panel: PanelStarter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    panel = await start_panel()
    host = panel.host
    await panel.stop()
    env = {**BASE_ENV, "LUPUS_HOST": host}
    code = await asyncio.to_thread(main, ["--out", str(tmp_path)], env)
    seen = capsys.readouterr()
    assert code == 1
    assert PASSWORD not in seen.out + seen.err
