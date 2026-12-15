#!/usr/bin/env bash
# Runs every local quality check. Usage: scripts/check-all.sh [--lib|--int]
# Thresholds live in pyproject (library fail_under) and scripts/check_coverage.py (integration).
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
only="${1:-}"
fail=0

run() {
  local repo="$1"; shift
  echo "── $repo: $*"
  (cd "$root/$repo" && "$@")
  local rc=$?
  if [ $rc -ne 0 ]; then echo "✗ $repo: $* (exit $rc)"; fail=1; fi
  return $rc
}

# pytest exit 5 = "no tests collected": acceptable only while a repo is still a skeleton.
tests_or_skeleton() {
  local repo="$1" pkg="$2"; shift 2
  (cd "$root/$repo" && "$@"); local rc=$?
  if [ $rc -eq 5 ] && ! find "$root/$repo/$pkg" -name '*.py' ! -name '__init__.py' | grep -q .; then
    echo "· $repo: no tests yet (skeleton)"; return 0
  fi
  [ $rc -ne 0 ] && { echo "✗ $repo: tests (exit $rc)"; fail=1; }
  return $rc
}

if [ "$only" != "--int" ] && [ -d "$root/aiolupusec" ]; then
  run aiolupusec uv sync --quiet
  run aiolupusec uv run --no-sync ruff check .
  run aiolupusec uv run --no-sync ruff format --check .
  run aiolupusec uv run --no-sync mypy src $( [ -n "$(find "$root/aiolupusec/tests" -name '*.py' 2>/dev/null)" ] && echo tests )
  tests_or_skeleton aiolupusec src/aiolupusec uv run --no-sync pytest -q -m "not live" --cov=aiolupusec --cov-branch --cov-report=term-missing
fi

if [ "$only" != "--lib" ] && [ -d "$root/ha-lupusec-xt" ]; then
  run ha-lupusec-xt uv sync --quiet
  run ha-lupusec-xt uv run --no-sync ruff check .
  run ha-lupusec-xt uv run --no-sync ruff format --check .
  run ha-lupusec-xt uv run --no-sync mypy custom_components $( [ -n "$(find "$root/ha-lupusec-xt/tests" -name '*.py' 2>/dev/null)" ] && echo tests )
  if tests_or_skeleton ha-lupusec-xt custom_components/lupusec_xt uv run --no-sync pytest -q --cov=custom_components.lupusec_xt --cov-branch --cov-report=json:coverage.json; then
    [ -f "$root/ha-lupusec-xt/coverage.json" ] && run ha-lupusec-xt python3 "$root/scripts/check_coverage.py" coverage.json
  fi
  # TODO(phase 0): translation completeness check (en/de keys equal, every translation_key present)
  if command -v docker >/dev/null 2>&1; then
    run ha-lupusec-xt docker run --rm -v "$root/ha-lupusec-xt:/github/workspace" ghcr.io/home-assistant/hassfest
  else
    echo "· hassfest skipped (no docker); CI runs it"
  fi
fi

[ "$fail" -eq 0 ] && echo "✓ all checks passed" || echo "✗ some checks failed"
exit "$fail"
