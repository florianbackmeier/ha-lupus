"""Translation completeness for the integration.

- every language file under translations/ has the same key set as en.json;
- every ``translation_key="..."`` used in the integration exists somewhere in en.json;
- there is no strings.json (the Marketplace wants finished translations/*.json).
Usage: python3 scripts/check_translations.py [integration_dir]
"""

import json
import re
import sys
from pathlib import Path


def flatten(data: object, prefix: str = "") -> set[str]:
    if isinstance(data, dict):
        keys: set[str] = set()
        for key, value in data.items():
            keys |= flatten(value, f"{prefix}{key}.")
        return keys
    return {prefix.rstrip(".")}


def main(root: str) -> int:
    base = Path(root)
    problems: list[str] = []
    if (base / "strings.json").exists():
        problems.append("strings.json must not exist; ship translations/*.json only")
    files = sorted((base / "translations").glob("*.json"))
    english = base / "translations" / "en.json"
    if english not in files:
        problems.append("translations/en.json is missing")
        files = []
    reference = flatten(json.loads(english.read_text())) if files else set()
    for path in files:
        keys = flatten(json.loads(path.read_text()))
        for missing in sorted(reference - keys):
            problems.append(f"{path.name}: missing key {missing}")
        for extra in sorted(keys - reference):
            problems.append(f"{path.name}: extra key {extra}")
    used = {
        match
        for source in base.glob("*.py")
        for match in re.findall(r'translation_key\s*=\s*"([^"]+)"', source.read_text())
    }
    names = {part for key in reference for part in key.split(".")}
    for key in sorted(used - names):
        problems.append(f"translation_key {key!r} is not in translations/en.json")
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "custom_components/lupus"))
