#!/usr/bin/env bash
# Runs every local quality check. Usage: scripts/check-all.sh [--lib|--int]
# Thresholds live in pyproject (library fail_under) and scripts/check_coverage.py (integration).
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
only="${1:-}"
fail=0

run() {
  local dir="$1"; shift
  echo "── $dir: $*"
  (cd "$root/$dir" && "$@")
  local rc=$?
  if [ $rc -ne 0 ]; then echo "✗ $dir: $* (exit $rc)"; fail=1; fi
  return $rc
}

# pytest exit 5 = "no tests collected": acceptable only while a package is still a skeleton.
tests_or_skeleton() {
  local dir="$1" pkg="$2"; shift 2
  (cd "$root/$dir" && "$@"); local rc=$?
  if [ $rc -eq 5 ] && ! find "$root/$dir/$pkg" -name '*.py' ! -name '__init__.py' 2>/dev/null | grep -q .; then
    echo "· $dir: no tests yet (skeleton)"; return 0
  fi
  [ $rc -ne 0 ] && { echo "✗ $dir: tests (exit $rc)"; fail=1; }
  return $rc
}

has_py() { [ -n "$(find "$root/$1" -name '*.py' 2>/dev/null | head -1)" ]; }

if [ -f "$root/pyproject.toml" ]; then
  run . uv sync --quiet --all-packages
fi

if [ "$only" != "--int" ] && [ -d "$root/aiolupusec" ]; then
  run aiolupusec uv run --no-sync ruff check .
  run aiolupusec uv run --no-sync ruff format --check .
  run aiolupusec uv run --no-sync mypy src $(has_py aiolupusec/tests && echo tests)
  tests_or_skeleton aiolupusec src/aiolupusec uv run --no-sync pytest -q -m "not live" --cov=aiolupusec --cov-branch --cov-report=term-missing
fi

if [ "$only" != "--lib" ] && [ -d "$root/custom_components" ]; then
  run . uv run --no-sync ruff check custom_components tests
  run . uv run --no-sync ruff format --check custom_components tests
  run . uv run --no-sync mypy custom_components $(has_py tests && echo tests)
  if tests_or_skeleton . custom_components/lupusec_xt uv run --no-sync pytest -q tests --cov=custom_components.lupusec_xt --cov-branch --cov-report=json:coverage.json; then
    [ -f "$root/coverage.json" ] && run . python3 scripts/check_coverage.py coverage.json
  fi
  # TODO(phase 0): translation completeness check (en/de keys equal, every translation_key present)
  if command -v docker >/dev/null 2>&1; then
    run . docker run --rm -v "$root:/github/workspace" ghcr.io/home-assistant/hassfest
  else
    echo "· hassfest skipped (no docker); CI runs it"
  fi
fi

[ "$fail" -eq 0 ] && echo "✓ all checks passed" || echo "✗ some checks failed"
exit "$fail"
