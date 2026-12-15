"""Enforce HA's test-coverage rule per module: strictly above 95.0 % line coverage.

config_flow.py must be at 100 %. Reads a coverage.py JSON report.
Usage: python3 scripts/check_coverage.py coverage.json
"""

import json
import sys
from pathlib import PurePath

MIN_PERCENT = 95.0
FULL_COVERAGE = {"config_flow.py"}


def main(report_path: str) -> int:
    with open(report_path, encoding="utf-8") as fh:
        files = json.load(fh)["files"]
    failures = []
    for path, data in sorted(files.items()):
        summary = data["summary"]
        total = summary["num_statements"]
        if total == 0:
            continue
        covered = summary["covered_lines"]
        percent = 100.0 * covered / total
        name = PurePath(path).name
        required_full = name in FULL_COVERAGE
        ok = covered == total if required_full else percent > MIN_PERCENT
        mark = "ok  " if ok else "FAIL"
        need = "100 %" if required_full else f"> {MIN_PERCENT} %"
        print(f"{mark} {path}: {covered}/{total} = {percent:.2f} % (needs {need})")
        if not ok:
            failures.append(path)
    if failures:
        print(f"{len(failures)} module(s) below the threshold")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "coverage.json"))
