#!/usr/bin/env bash
# Runs every local quality check. Usage: scripts/check-all.sh [--lib|--int] [--no-hassfest]
# Thresholds live in pyproject (library fail_under) and scripts/check_coverage.py (integration).
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
only=""
hassfest=1
for arg in "$@"; do
  case "$arg" in
    --lib|--int) only="$arg" ;;
    --no-hassfest) hassfest=0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done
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

if [ "$only" != "--int" ] && [ -d "$root/lupus" ]; then
  run lupus uv run --no-sync ruff check .
  run lupus uv run --no-sync ruff format --check .
  run lupus uv run --no-sync mypy src $(has_py lupus/tests && echo tests)
  tests_or_skeleton lupus src/lupus uv run --no-sync pytest -q -m "not live" --cov=lupus --cov-branch --cov-report=term-missing
fi

if [ "$only" != "--lib" ] && [ -d "$root/custom_components" ]; then
  run . uv run --no-sync ruff check custom_components tests
  run . uv run --no-sync ruff format --check custom_components tests
  run . uv run --no-sync mypy custom_components $(has_py tests && echo tests)
  if tests_or_skeleton . custom_components/lupus uv run --no-sync pytest -q tests --cov=custom_components.lupus --cov-branch --cov-report=json:coverage.json; then
    [ -f "$root/coverage.json" ] && run . python3 scripts/check_coverage.py coverage.json
  fi
  run . python3 scripts/check_translations.py
  if [ "$hassfest" -eq 0 ]; then
    echo "· hassfest skipped (--no-hassfest); CI runs it as its own job"
  elif command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    run . docker run --rm -v "$root:/github/workspace" ghcr.io/home-assistant/hassfest
  else
    echo "· hassfest skipped (no running docker); CI runs it"
  fi
fi

[ "$fail" -eq 0 ] && echo "✓ all checks passed" || echo "✗ some checks failed"
exit "$fail"
