#!/usr/bin/env bash
# Starts FakePanel and a real Home Assistant with this integration, completes onboarding and
# the config flow over the REST API, and dumps the states to work/gates/ha-states.json.
# Usage: scripts/run-ha.sh [fixture]     (default fixture: synthetic_xt2)
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
fixture="${1:-synthetic_xt2}"
cfg="$root/work/ha-config"
rm -rf "$cfg"
mkdir -p "$cfg" "$root/work/gates"
ln -s "$root/custom_components" "$cfg/custom_components"
cat > "$cfg/configuration.yaml" <<'YAML'
homeassistant:
  name: Test home
http:
  server_port: 18123
  server_host: 127.0.0.1
api:
config:
onboarding:
logger:
  default: warning
  logs:
    custom_components.lupus: debug
    lupus: debug
YAML
cd "$root"
pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null; done; wait 2>/dev/null; }
trap cleanup EXIT
uv run --no-sync python -m lupus.testing --port 8099 --fixture "$fixture" > "$cfg/fakepanel.log" 2>&1 &
pids+=($!)
uv run --no-sync hass -c "$cfg" > "$cfg/hass.log" 2>&1 &
pids+=($!)
sleep 2
uv run --no-sync python scripts/run_ha.py 127.0.0.1:8099 "$root/work/gates/ha-states.json"
rc=$?
[ $rc -ne 0 ] && tail -30 "$cfg/hass.log"
exit $rc
