#!/usr/bin/env bash
# Mutation testing on the library's parsers and commands (mutmut). Writes
# work/gates/mutation.txt with the score the gate reads. Needs parsers.py and commands.py
# (Phase 1/2); until both exist the script exits 0 with "skipped".
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
out="$root/work/gates/mutation.txt"
mkdir -p "$root/work/gates"
src="$root/lupus/src/lupus"
if [ ! -f "$src/parsers.py" ] || [ ! -f "$src/commands.py" ]; then
  echo "skipped: parsers.py and commands.py do not exist yet" | tee "$out"
  exit 0
fi
cd "$root/lupus" || exit 1
rm -rf mutants
uv run --no-sync mutmut run 2>&1 | tr "\r" "\n" > "$out.run"
uv run --no-sync mutmut results > "$out.raw" 2>&1 || true
python3 - "$out" <<'PY'
import re, sys
run = open(sys.argv[1] + ".run", encoding="utf-8").read()
# The last progress line: 🎉 killed, ⏰ timeout, 🤔 suspicious, 🙁 survived, 🫥 no tests.
counts = re.findall(r"🎉 (\d+) 🫥 (\d+)\s+⏰ (\d+)\s+🤔 (\d+)\s+🙁 (\d+)", run)
killed, no_tests, timeout, suspicious, survived = (int(n) for n in counts[-1]) if counts else (0,) * 5
total = killed + no_tests + timeout + suspicious + survived
score = 100.0 * (killed + timeout) / total if total else 0.0
line = f"killed {killed + timeout} of {total} = {score:.1f} %"
open(sys.argv[1], "w", encoding="utf-8").write(line + "\n")
print(line)
sys.exit(0 if score >= 90.0 else 1)
PY
