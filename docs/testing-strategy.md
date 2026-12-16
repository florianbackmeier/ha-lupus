# Testing strategy

Goal: every behaviour is proven by an automated test before it counts as done. The real
panel is used to **record** truth, never as a routine test dependency. An alarm system must
never be armed, disarmed or switched by an automated run unless that is explicitly allowed.

## 1. Test pyramid

| Layer | Where | Tooling | What it proves |
|---|---|---|---|
| Parser unit tests | library | pytest, `hypothesis` | each `{WEB_MSG_*}` rule, conversions, clamping, malformed input |
| Client tests | library | pytest + `aioresponses` | token handling, 401 → renew → retry once, timeouts, control-character JSON, serialization (never two requests in flight), redirects treated as errors, SSL options |
| Fixture contract tests | library | syrupy | every captured panel response parses into the expected model (snapshot) |
| Fake panel tests | library | `lupus.testing.FakePanel` (aiohttp test server) | full read/write round trips: a write changes the next read; lag simulation for the hold window |
| Integration tests | integration | `pytest-homeassistant` (official, version = HA version), syrupy `.ambr` | config, reauth, reconfigure and options flows; setup/unload; every platform via snapshot; actions; diagnostics; repairs; dynamic and stale devices; availability logging |
| End-to-end (local) | integration | HA dev container + FakePanel, or the real panel (read-only) | the integration loads in a real HA instance and the UI shows the expected entities |
| Live tests (opt-in) | library | `pytest -m live`, env `LUPUS_HOST/USER/PASSWORD` | the API reference still holds for the user's firmware. **Read-only by default** |

## 2. Fixtures: recorded truth

1. Phase 0 builds a **capture CLI** in the library: `python -m lupus.capture`. It reads
   `LUPUS_HOST`, `LUPUS_USER`, `LUPUS_PASSWORD` and `LUPUS_HTTPS` from the environment only;
   there are no credential flags.
   - It calls every read endpoint once (including `deviceEditGet` and the other per-type forms
     for each device), stores raw response text **byte for byte** and the HTTP status, and
     measures latency per endpoint (5 samples).
   - **Redaction:** password, token, phone numbers, SMS text, camera URLs and credentials,
     IP addresses, MAC addresses, Zigbee addresses (`ZM:…`), serials and free-text names are replaced with stable
     placeholders (`Device 3`, `+49000000000`). The same input always yields the same
     placeholder. The capture tool also moves all event times by one offset, so that the
     newest lands on 2000-01-01 12:00 UTC.
   - Redaction is a **text substitution on the raw response**. It never parses and
     re-serializes, so control characters survive. A test asserts that a fixture with raw
     `\t`/`\r`/`\f` inside strings still contains them after redaction.
   - A redaction test fails the build if a fixture contains an IPv4 or IPv6 address, a MAC
     address (`([0-9A-Fa-f]{2}[:-]){5}`), a Zigbee address, an e-mail address, `user:pass@` in a URL, a `+`
     followed by 8 or more digits, or a known secret string.
2. Fixtures live in `lupus/src/lupus/testing/fixtures/<panel_model>_<firmware>/<endpoint>.txt`
   plus `meta.json` (model, firmware, capture date, latency). They ship as package data, so
   the integration's tests can use them through the released library (D-11).
3. Synthetic fixtures for device types the user does not own are derived from the
   ioBroker code and marked `synthetic: true` in `meta.json`. Docs list those types as
   "untested on hardware".
4. **Write captures** (optional, `--allow-write <device_id>`): the user names one harmless
   device (a lamp plug). The CLI switches it on and off and records the request, the
   response, and how many seconds pass before the read model reflects the change. This
   measures the hold window. Arm/disarm capture needs a separate flag, `--allow-arm`, and
   an interactive confirmation.

## 3. FakePanel (shipped in the library as `lupus.testing`)

- It serves the recorded fixtures as its initial state and implements every endpoint in the
  API reference §3, including the token, Basic auth and `X-Token` checks.
- It is stateful: `panelCondPost`, `haExecutePost`, `deviceSwitchDimmerPost`, `nukiCmd` and
  the thermostat/shutter/meter posts change the state that later reads return.
- Fault injection knobs: `latency`, `apply_delay` (the panel shows the old value for N s),
  `fail_next(status=401|500|timeout)`, `garbage_json`, `token_ttl`, `concurrent_request_error`
  (returns an error if two requests overlap, to prove the client serializes).
- `python -m lupus.testing --port 8099 --fixtures <dir>` serves it over HTTP for
  `scripts/run-ha.sh` and manual testing.
- The integration test suite uses it through a fixture. Tests do not mock the integration's
  internals; they drive HA and assert states (HA guideline "test through Home Assistant").
- **Harness spike result (Phase 0, `pytest-homeassistant==2026.12.2`, Python 3.14.2):** a
  real localhost FakePanel works inside the HA harness; no in-process transport is needed.
  - `pytest-homeassistant` disables sockets for every test, so tests that start FakePanel or
    talk to it need the `socket_enabled` fixture (the `fake_panel` fixture in
    `tests/conftest.py` requests it; `allow_hosts` is not needed for `127.0.0.1`).
  - `enable_custom_integrations` is needed for `custom_components/lupus` (autouse fixture).
  - `async_get_clientsession(hass, ...)` works against the localhost server unchanged.
  - FakePanel is started and stopped in a fixture, before `hass` tears down. No
    `expected_lingering_tasks` / `expected_lingering_timers` were needed; entries that end in
    `SETUP_RETRY` are unloaded explicitly.
- **Library tests run without the HA plugin** (`-p no:pytest_homeassistant` in
  `lupus/pyproject.toml`), because both packages share one environment and the plugin blocks
  sockets. `aioresponses` is not used: its last release (0.7.9) cannot build responses with
  aiohttp 3.14. Transport faults are produced by real localhost servers and FakePanel knobs.

## 4. Integration test checklist (each item is a test or a parametrized case)

- Config flow: success; `cannot_connect`, `invalid_auth`, `unknown` each recovering to
  success; duplicate panel (same host) aborts `already_configured`; HTTPS with a self-signed certificate.
- Reauth flow: success → `reauth_successful`, wrong password stays in the form,
  `wrong_panel` if a different panel answers (no `unique_id_mismatch`: the panel has no unique ID, see decisions D-19; the check is a device fingerprint).
- Reconfigure flow: host or scheme change → `reconfigure_successful`; a different panel aborts.
- Options flow: arm-mode mapping validation (duplicates rejected), code set/cleared,
  Nuki–door link.
- Setup: `ConfigEntryNotReady` on timeout, `ConfigEntryAuthFailed` → reauth started,
  unload releases everything (no leftover tasks or timers).
- Every platform: one `snapshot_platform`-style test per platform over the full fixture
  set, with `entity_registry_enabled_by_default`.
- Alarm triggered matrix: (mode 0–4) × (`alarm_ex` 0/1/2) × (area 1/2).
- Camera: a fast poll completes while an MJPEG stream is open.
- Log events: no replay after restart; 12 new rows in one cycle.
- Stale devices: one partial or failed list does not remove anything; 3 complete absences do.
- Actions: `send_sms` rejects non-admin users (`Unauthorized`), unknown or unloaded entries,
  and numbers with non-digit characters.
- Options change → entry reload.
- Commands: each write maps to exactly the request in the API reference §6, using
  FakePanel's request log; optimistic state is confirmed or rolled back after the hold window
  (`freezer`); errors raise translated `HomeAssistantError`.
- Alarm: every mode in both directions; triggered per area; code required and wrong code →
  `ServiceValidationError`.
- Availability: device unreachable → entity unavailable, logged once; returns → logged once.
  Panel offline → all unavailable; recovery.
- Dynamic devices: a device added on the panel appears without a reload. Stale devices: a
  removed device disappears from the device registry.
- Repairs: unknown device type → issue created once per type; no alarm code → issue.
- Diagnostics: snapshot, with redaction asserted.
- Actions: `send_sms` (both providers, admin-only, response data), `turn_on_for`.
- Translations: every `translation_key` used exists in `translations/en.json`
  (hassfest checks structure; a test checks completeness). A German `de.json` gets the same
  completeness check.

## 5. Gates (CI fails if any of these is red)

| Gate | Library | Integration |
|---|---|---|
| ruff check + ruff format --check | ✓ | ✓ |
| mypy `--strict` | ✓ | ✓ |
| Coverage | ≥ 98 % line + branch (`fail_under` in pyproject) | every module **> 95.0 %** line coverage (exact covered/total, HA rule), `config_flow.py` 100 %, enforced by `scripts/check_coverage.py` |
| Mutation testing (`scripts/mutation.sh`, mutmut) on `parsers.py` and `commands.py` | ≥ 90 % killed; nightly CI + at gates 2 and 5 | – |
| hassfest (`home-assistant/actions/hassfest`) | – | ✓ |
| HACS / Marketplace action (`hacs/action`, `category: integration`, no `ignore`) | – | ✓ |
| Redaction test on all fixtures | ✓ | ✓ (diagnostics) |
| HA version matrix | – | minimum supported (2026.11.x), current stable, current beta (allowed to fail, but reported). Each job runs `uv run --with pytest-homeassistant==<ha> pytest`, because one lockfile can hold only one HA version |

## 6. Polling budget (decided from Phase 0 measurements)

Starting values, to be confirmed with the measured latencies:
- **Fast coordinator, 2 s:** `panelCondGet`, `deviceListGet`, `deviceListPSSGet`. If one cycle
  takes > 50 % of the interval on the user's panel, raise the interval to 3–5 s.
- **Slow coordinator, 60 s:** edit forms (types listed in the API reference §4.2),
  `deviceListUPICGet`, `ipcamGet`, `logsGet`.
- Only one request in flight to the panel at any time. The lock is taken **per request**,
  never per cycle. Fast requests have priority, and the slow cycle yields between requests.
- The slow cycle spreads the per-device forms round-robin, with at most N requests per 60 s
  (budget from Phase 0 latencies), so 30 door contacts never block the 2 s poll.
- Both coordinators use `always_update=False` with value-equal models, so unchanged polls
  write no states.
- Camera streams use their own connection, outside the lock (device-mapping §6).
- A write triggers an immediate fast refresh once the hold-window logic allows it.
- `UpdateFailed(retry_after=…)` when the panel signals overload (⚠ VERIFY whether it returns 429 or 503).

## 7. Live test rules
- Marked `@pytest.mark.live`; skipped unless `LUPUS_LIVE=1`.
- Read-only unless `LUPUS_LIVE_WRITE_DEVICE=<id>` is set; never arms or disarms.
- Never run in CI.
