"""Every captured and synthetic fixture parses into models (testing-strategy §1 snapshots)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from syrupy.assertion import SnapshotAssertion

from lupus import clean_json_text
from lupus.parsers import parse_device_rows, parse_log_rows, parse_panel_status
from lupus.testing.fake_panel import FIXTURES_DIR

FIXTURES = ["XT2_0.0.3.5L", "synthetic_xt2_full", "synthetic_xt2"]
LISTS = {
    "deviceListGet": "senrows",
    "deviceListPSSGet": "pssrows",
    "deviceListUPICGet": "upicrows",
}


def load(fixture: str, endpoint: str) -> Any:
    return json.loads(
        clean_json_text((FIXTURES_DIR / fixture / f"{endpoint}.txt").read_text())
    )


def test_fixture_list_is_complete() -> None:
    shipped = sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_dir())
    assert shipped == sorted(FIXTURES)


@pytest.mark.parametrize("fixture", [pytest.param(f, id=f) for f in FIXTURES])
def test_fixture_parses_into_models(fixture: str, snapshot: SnapshotAssertion) -> None:
    parsed = {
        "panel": parse_panel_status(load(fixture, "panelCondGet")),
        "devices": {
            endpoint: parse_device_rows(load(fixture, endpoint), list_name)
            for endpoint, list_name in LISTS.items()
        },
        "log": parse_log_rows(load(fixture, "logsGet")),
    }
    assert parsed == snapshot


@pytest.mark.parametrize("fixture", [pytest.param(f, id=f) for f in FIXTURES])
@pytest.mark.parametrize(
    ("endpoint", "list_name"),
    [pytest.param(e, n, id=n) for e, n in LISTS.items()],
)
def test_every_row_becomes_a_device(
    fixture: str, endpoint: str, list_name: str
) -> None:
    body = load(fixture, endpoint)
    devices = parse_device_rows(body, list_name)
    assert [d.raw["name"] for d in devices] == [r["name"] for r in body[list_name]]


@pytest.mark.parametrize("fixture", [pytest.param(f, id=f) for f in FIXTURES])
def test_every_log_row_becomes_an_entry(fixture: str) -> None:
    body = load(fixture, "logsGet")
    assert len(parse_log_rows(body)) == len(body["logrows"])
