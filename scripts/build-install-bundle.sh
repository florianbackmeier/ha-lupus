#!/usr/bin/env bash
# Builds dist/ha-lupus-install.zip: the integration plus the library, laid out as the
# Home Assistant configuration directory expects (used until the library is on PyPI, D-26).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/config/custom_components" "$stage/config/deps" "$root/dist"
cp -r "$root/custom_components/lupus" "$stage/config/custom_components/lupus"
cp -r "$root/lupus/src/lupus" "$stage/config/deps/lupus"
cp "$root/lupus/LICENSE" "$stage/config/deps/lupus/LICENSE" 2>/dev/null || true
find "$stage" -name __pycache__ -type d -prune -exec rm -rf {} +
rm -f "$root/dist/ha-lupus-install.zip"
(cd "$stage" && python3 -m zipfile -c "$root/dist/ha-lupus-install.zip" config)

echo "wrote dist/ha-lupus-install.zip"
