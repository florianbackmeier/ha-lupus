#!/usr/bin/env bash
# Blocks shell commands that could read secrets or publish anything. Exit 2 = block, message on stderr.
cmd=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))' 2>/dev/null)
if printf '%s' "$cmd" | grep -Eq '(^|[^A-Za-z0-9_.-])\.env([^A-Za-z0-9_]|$)|--env-file|LUPUS_PASSWORD|git( +-C +[^ ]+)? +push|uv +publish|twine|gh +(release|pr) +create|gh +workflow +run|--allow-arm'; then
  echo "Blocked by guard-bash.sh: this command touches secrets or publishes. Ask the owner to run it themselves." >&2
  exit 2
fi
exit 0
