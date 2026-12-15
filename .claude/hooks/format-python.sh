#!/usr/bin/env bash
# Formats a Python file after Claude edits it. Lint auto-fixes are left to check-all.sh,
# because removing a "unused" import between two edits causes loops. Never blocks the edit.
set -u
file=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null)
case "$file" in
  *.py) ;;
  *) exit 0 ;;
esac
for repo in aiolupusec ha-lupusec-xt; do
  case "$file" in
    "$CLAUDE_PROJECT_DIR/$repo/"*)
      (cd "$CLAUDE_PROJECT_DIR/$repo" && uv run --no-sync --quiet ruff format "$file") >/dev/null 2>&1
      ;;
  esac
done
exit 0
