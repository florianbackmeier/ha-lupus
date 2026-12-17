"""The manifest installs the library from this repository until it is on PyPI."""

import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
URL = (
    "https://github.com/florianbackmeier/ha-lupus/archive/{sha}.zip#subdirectory=lupus"
)
PIN = re.compile(
    r"^lupus @ (https://github\.com/florianbackmeier/ha-lupus/archive/([0-9a-f]{40})\.zip#subdirectory=lupus)$"
)


def _pin() -> re.Match[str]:
    requirements = json.loads(
        (ROOT / "custom_components/lupus/manifest.json").read_text()
    )["requirements"]
    assert len(requirements) == 1
    match = PIN.match(requirements[0])
    assert match, requirements[0]
    return match


def test_requirement_is_a_commit_pinned_archive() -> None:
    sha = _pin().group(2)
    assert _pin().group(1) == URL.format(sha=sha)


def test_pin_is_not_stale() -> None:
    sha = _pin().group(2)
    known = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if known.returncode != 0:
        pytest.skip("pinned commit not in this checkout (shallow clone)")
    diff = subprocess.run(
        [
            "git",
            "diff",
            "--quiet",
            sha,
            "HEAD",
            "--",
            "lupus/src",
            "lupus/pyproject.toml",
        ],
        cwd=ROOT,
        check=False,
    )
    assert diff.returncode == 0, (
        "library changed since the pinned commit; run scripts/pin-library.sh"
    )
