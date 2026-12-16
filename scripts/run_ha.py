"""Drive a real Home Assistant against FakePanel and dump /api/states (sorted, no timestamps).

Called by scripts/run-ha.sh after both servers are up. Completes onboarding over the REST
API, runs the config flow of the integration and writes the states to work/gates/.
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HA = "http://127.0.0.1:18123"
CLIENT_ID = f"{HA}/"


def call(
    path: str,
    body: dict[str, object] | None = None,
    token: str | None = None,
    form: bool = False,
) -> object:
    data = None
    headers = {}
    if body is not None:
        if form:
            from urllib.parse import urlencode

            data = urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(HA + path, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    return json.loads(raw) if raw else {}


def wait_for_ha() -> None:
    for _ in range(240):
        try:
            call("/api/onboarding")
            return
        except urllib.error.URLError, ConnectionError, OSError:
            time.sleep(1)
    raise SystemExit("Home Assistant did not start")


def main(panel_host: str, out: str) -> int:
    wait_for_ha()
    onboarding = call("/api/onboarding")
    pending = [s["step"] for s in onboarding if not s["done"]]  # type: ignore[index, union-attr]
    if "user" in pending:
        created = call(
            "/api/onboarding/users",
            {
                "client_id": CLIENT_ID,
                "name": "Test",
                "username": "test",
                "password": "test-password-1",
                "language": "en",
            },
        )
        code = created["auth_code"]  # type: ignore[index]
        tokens = call(
            "/auth/token",
            {"client_id": CLIENT_ID, "grant_type": "authorization_code", "code": code},
            form=True,
        )
        token = tokens["access_token"]  # type: ignore[index]
        for step in ("core_config", "analytics", "integration"):
            body: dict[str, object] = {
                "client_id": CLIENT_ID,
                "redirect_uri": CLIENT_ID,
            }
            if step != "integration":
                body = {}
            call(f"/api/onboarding/{step}", body, token)
    else:
        raise SystemExit(
            "onboarding already done; remove work/ha-config/.storage first"
        )
    flow = call(
        "/api/config/config_entries/flow",
        {"handler": "lupus", "show_advanced_options": False},
        token,
    )
    result = call(
        f"/api/config/config_entries/flow/{flow['flow_id']}",  # type: ignore[index]
        {
            "host": panel_host,
            "username": "user",
            "password": "pass",
            "ssl": False,
            "verify_ssl": False,
        },
        token,
    )
    if result["type"] != "create_entry":  # type: ignore[index]
        print(f"config flow ended with {result}")
        return 1
    time.sleep(5)
    states = call("/api/states", token=token)
    lupus_states = sorted(states, key=lambda s: s["entity_id"])  # type: ignore[arg-type, index]
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            [
                {k: s[k] for k in ("entity_id", "state", "attributes")}
                for s in lupus_states
            ],
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    entries = call("/api/config/config_entries/entry", token=token)
    print(f"entries: {[(e['domain'], e['state']) for e in entries]}")  # type: ignore[union-attr]
    print(f"{len(lupus_states)} states written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
