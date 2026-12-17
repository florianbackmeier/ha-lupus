#!/usr/bin/env bash
# Pins manifest.json "requirements" to the last commit that changed the library.
# Run it in its own commit after every library change (until the library is on PyPI).
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
sha="$(git -C "$root" log -1 --format=%H -- lupus/src lupus/pyproject.toml)"
python3 - "$root/custom_components/lupus/manifest.json" "$sha" <<'PY'
import json, sys
path, sha = sys.argv[1:]
manifest = json.load(open(path))
url = f"https://github.com/florianbackmeier/ha-lupus/archive/{sha}.zip#subdirectory=lupus"
manifest["requirements"] = [f"lupus @ {url}"]
json.dump(manifest, open(path, "w"), indent=2, ensure_ascii=False)
open(path, "a").write("\n")
PY
echo "pinned lupus to $sha (the commit must be pushed before Home Assistant can install it)"
