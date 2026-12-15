"""Redaction gate: no shipped fixture may contain a leak (testing-strategy §5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lupus.redaction import Redactor, find_leaks
from lupus.testing.fake_panel import FIXTURES_DIR

FIXTURE_FILES = sorted(p for p in FIXTURES_DIR.glob("**/*") if p.is_file())


def test_fixture_discovery_found_files() -> None:
    assert FIXTURE_FILES


@pytest.mark.parametrize(
    "path",
    [pytest.param(p, id=str(p.relative_to(FIXTURES_DIR))) for p in FIXTURE_FILES],
)
def test_fixture_has_no_leaks(path: Path) -> None:
    assert find_leaks(path.read_bytes().decode()) == []


@pytest.mark.parametrize(
    "control",
    [
        pytest.param("\t", id="tab"),
        pytest.param("\r", id="cr"),
        pytest.param("\x0c", id="ff"),
    ],
)
def test_redacting_the_synthetic_device_list_keeps_control_characters(
    control: str,
) -> None:
    text = (FIXTURES_DIR / "synthetic_xt2" / "deviceListGet.txt").read_bytes().decode()
    assert text.count(control) > 0
    assert Redactor().redact(text).count(control) == text.count(control)


@pytest.mark.parametrize(
    "path",
    [pytest.param(p, id=str(p.relative_to(FIXTURES_DIR))) for p in FIXTURE_FILES],
)
def test_redacting_a_fixture_changes_nothing(path: Path) -> None:
    text = path.read_bytes().decode()
    assert Redactor().redact(text) == text
