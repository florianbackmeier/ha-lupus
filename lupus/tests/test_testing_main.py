"""``python -m lupus.testing`` argument parsing (no server is started)."""

from __future__ import annotations

import asyncio
import json
from importlib import import_module
from typing import Any

import aiohttp
import pytest
from helpers import basic


def _main(argv: list[str]) -> int:
    main = import_module("lupus.testing.__main__").main
    result: int = main(argv)
    return result


def test_help_exits_zero_and_documents_the_flags(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _main(["--help"])
    out = capsys.readouterr().out
    assert (excinfo.value.code, "--port" in out, "--fixture" in out) == (0, True, True)


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--port", "notanumber"], id="port-not-int"),
        pytest.param(["--port"], id="port-missing-value"),
        pytest.param(["--fixture"], id="fixture-missing-value"),
        pytest.param(["--bogus"], id="unknown-flag"),
    ],
)
def test_bad_arguments_exit_with_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _main(argv)
    assert excinfo.value.code == 2


async def test_serve_serves_the_fake_panel_until_cancelled(
    capsys: pytest.CaptureFixture[str], session: aiohttp.ClientSession
) -> None:
    module = import_module("lupus.testing.__main__")
    task = asyncio.create_task(module._serve("127.0.0.1", 0, "synthetic_xt2"))
    announced = ""
    while "http://" not in announced:
        await asyncio.sleep(0.02)
        announced += capsys.readouterr().out
    url = announced.strip().rsplit(" ", 1)[-1]
    async with session.get(
        f"{url}/action/tokenGet",
        headers={"Authorization": basic()},
    ) as response:
        payload = json.loads(await response.read())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(aiohttp.ClientConnectorError):
        await session.get(f"{url}/action/tokenGet")
    assert payload["result"] == 1


def test_main_returns_zero_when_interrupted(monkeypatch: pytest.MonkeyPatch) -> None:
    module = import_module("lupus.testing.__main__")
    seen: list[Any] = []

    def interrupted(coroutine: Any) -> None:
        seen.append(coroutine)
        coroutine.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(module.asyncio, "run", interrupted)
    assert module.main(["--port", "0", "--fixture", "synthetic_xt2"]) == 0
    assert len(seen) == 1
