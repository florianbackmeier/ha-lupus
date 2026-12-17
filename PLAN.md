# PLAN — Lupus Electronics XT integration for Home Assistant

Build a standalone Home Assistant integration for Lupus Electronics XT alarm panels. It must
match ioBroker.lupusec feature for feature, use current HA practice (Dec 2026), be published
through the HA Marketplace, and be proven by tests at every step.

**How to use this file:** start a session with *"Read CLAUDE.md and PLAN.md, then do Phase N"*.
Claude runs the phase as one sequence: slices → `scripts/check-all.sh` → push → phase gate (defined in `.claude/agents/orchestrator.md`),
stopping at the first 🧑 item, recording the stop point and owner actions in `work/STATUS.md`,
and writing "Next: Phase N+1" there at the end. A phase is done only when the gate
passes and the owner has signed off where marked 🧑. Progress lives in `work/STATUS.md`,
never only in chat.

---

## 0. Workspace layout

```
/                                 ← this repo = the GitHub repo HACS installs from
├── custom_components/lupus/ ← the integration (HACS needs it at the repo root)
├── hacs.json, README.md, tests/  ← integration manifest for HACS, README, integration tests
├── pyproject.toml                ← uv workspace root (members = ["lupus"]), tooling for the integration
├── lupus/                   ← async PyPI library: pyproject.toml, src/lupus/, tests/, NOTICE, CHANGELOG
├── .github/workflows/            ← one CI for both packages (path filters), two release workflows
├── CLAUDE.md, PLAN.md, docs/, .claude/, scripts/
├── reference/                    ← read-only sources, gitignored
│   ├── ioBroker.lupusec/         ← git clone, pinned to 3f0a48c
│   └── ha-core/                  ← sparse clone: .claude/skills, AGENTS.md, scaffold templates (read-only source)
├── work/
│   ├── STATUS.md                 ← current phase, done/next, open questions (cross-session memory)
│   ├── gates/phase-N.md          ← gate reports
│   ├── reviews/                  ← review findings per slice
│   └── ha-config/                ← throwaway HA config for local end-to-end runs (gitignored)
└── .env                          ← LUPUS_HOST, LUPUS_USER, LUPUS_PASSWORD (owner only, gitignored, never read by Claude)
```

**Library ↔ integration wiring (D-1, superseded in part by D-14):**
- Root `pyproject.toml` uses `[tool.uv.sources] lupus = { workspace = true }`, so the
  integration is always tested against the library in the same commit.
- `manifest.json` `requirements` always pins a **released** version (`lupus==0.x.y`).
  A CI job also installs that pinned PyPI version and runs the integration tests against it.
- Anything the owner installs on real HA needs a library pre-release first.
- Tags: `vX.Y.Z` = integration (GitHub release, `manifest.version == tag`);
  `lupus-vX.Y.Z` = library (PyPI trusted publishing only, no GitHub release).
  ⚠ VERIFY that HACS ignores non-release tags.

## 1. Working method (applies to every phase)

### 1.1 Slice loop
Work in **vertical slices** (for example "panel status → alarm entity", "type 48 switch +
power"). Each slice goes through:

1. **Spec check:** `api-archaeologist` confirms the behaviour from fixtures and ioBroker with
   line numbers. Contradictions are fixed in `docs/` first.
2. **Tests first:** `test-designer` writes failing tests. It gets only the spec excerpt and
   the public signatures (`python -c "import inspect, lupus; …"`), and lists every file
   it read. Reject the run if it read implementation bodies. **Only `test-designer` edits
   test files.** The main session may touch `tests/` only for `conftest.py` wiring; check
   `git diff --stat` before each commit.
3. **Implement** in the main session until those tests pass. If a test looks wrong, send it
   back to `test-designer` with the reason. After 2 rounds of disagreement, stop and ask the owner.
4. **Checks:** `scripts/check-all.sh` must be green.
5. **Review** (in parallel, `reviewer` agent): per slice only the scopes the diff touches
   (`ha` for integration code; `security` for transport, auth, commands, config flows,
   diagnostics, actions, logging or fixtures; `parity` once per batch of device slices).
6. **Verify each finding yourself** before fixing. List rejected ones with the reason in
   `work/reviews/<slice>.md`. One re-review round at most; leftovers go to `STATUS.md`.
7. **Commit:** one Conventional Commit per slice (scope `lib` or `ha`); `STATUS.md` updated. Claude pushes
   at the end of each slice batch and before every gate (never force, tags or releases; the
   deny list blocks those).

### 1.2 Phase gate
The orchestrator runs it after the last slice of a phase: push, one clean clone in `$G`,
`scripts/check-all.sh`, Opus `reviewer` runs (`security`, `ha` in rule batches from phase 3,
`parity` in phases 4 and 5), exit-criteria check, report in `work/gates/phase-N.md`. The gate
passes only if every exit criterion passes; 🧑 items not yet confirmed make it "pending
owner". Details: `.claude/agents/orchestrator.md`. Before the first gate of a session,
re-check the sources in `docs/ha-standards-2026.md` once and note changes there.

### 1.3 Rules that always apply
- Sources of truth, in order: captured fixtures > `docs/lupusec-api-reference.md` > ioBroker code.
- Never arm, disarm or switch a real device except through the capture CLI's explicit
  write flags with the owner present.
- Never read `.env`. The capture CLI and live tests read `LUPUS_*` from the environment
  themselves. There is no `--host`/`--password` flag, so credentials never appear in shell
  history or the transcript.
- Anything uncertain gets ⚠ VERIFY in the docs and an entry in `STATUS.md`. Never guess silently.

---

## Phase 0 — Bootstrap and ground truth 🧑
**Goal:** a reproducible workspace, green CI on skeletons, a working transport, recorded and
redacted data from the owner's panel, and a proven test harness. API reference §8 is
resolved or explicitly deferred.

Tasks:
1. 🧑 Owner answers decisions.md questions **Q2, Q3, Q7** (area 2, write-test device, GitHub
   names) and creates the GitHub repo `ha-lupus`: public, issues enabled, description, topics. The
   Claude pushes once the repo exists (CI needs it).
2. Clone `reference/ioBroker.lupusec` at `3f0a48c`. Sparse-clone HA core's `.claude/skills` (as a read-only source),
   `AGENTS.md` and `script/scaffold/templates/integration/integration/quality_scale.yaml`.
3. Vendor HA core's `ha-integration-knowledge`, `ha-quality-scale-verify` and `ha-review`
   skills as plain Markdown into `docs/ha-core/` (no `.claude/skills/`), with an Apache-2.0 header and `NOTICE`. Required adaptations:
   - `homeassistant/components/<domain>` → `custom_components/lupus`;
     `tests/components/<domain>` → `tests`;
   - base branch `dev` → `main`;
   - remove `.strict-typing` / `mypy.ini` / `script.hassfest -p mypy_config` (strict = `[tool.mypy] strict = true`);
   - remove the "regenerate translations from strings.json" step;
   - docs source = the repo README, not home-assistant.io;
   - brands = local `custom_components/lupus/brand/`, not the brands repo;
   - `prek` / `script.hassfest` → `scripts/check-all.sh` and the hassfest Docker image;
   - delete every instruction to start subagents (the caller does that).
4. Scaffold `lupus/` as a uv workspace member:
   - `pyproject.toml` (uv, hatchling, `requires-python = ">=3.14.2"`, `.python-version` `3.14.2`);
   - dev dependencies: ruff, mypy, pytest, pytest-asyncio, aioresponses, syrupy, hypothesis,
     coverage, mutmut;
   - loose runtime dependencies (`aiohttp>=3.11`, no upper pins);
   - `[tool.coverage.report] fail_under = 98`, branch coverage;
   - pytest markers `live`;
   - `src/lupus/py.typed`, `src/lupus/testing/` (FakePanel package with
     `fixtures/` as package data);
   - `NOTICE` with ioBroker's MIT notice; `CHANGELOG.md` (Keep a Changelog); `SECURITY.md`;
     `CODEOWNERS`; Renovate config (GitHub Actions SHA pins, dependencies);
   - Actions: lint, type check, tests with coverage, and a release workflow
     triggered by tags `lupus-v*` (build → PyPI trusted publishing, no GitHub release). All actions pinned to SHAs, with
     minimal `permissions:`.
5. Scaffold the integration at the repo root:
   - `custom_components/lupus/`: manifest with `version`, `issue_tracker`, `codeowners`,
     `iot_class: local_polling`, `integration_type: hub`, `config_flow: true`,
     `requirements: []` until the first library release;
   - `hacs.json`: `name`, `homeassistant: "2026.11.0"`, `render_readme: true`;
   - `translations/en.json`, `quality_scale.yaml` (all `todo`), `brand/` placeholder icon;
   - `tests/` with `pytest-homeassistant` at the newest HA version;
   - `pyproject` pytest settings from ha-standards-2026.md;
   - `CHANGELOG.md`, `SECURITY.md`, `CODEOWNERS`, `.github/ISSUE_TEMPLATE/`: a bug form that
     requires diagnostics and panel firmware, and an "unsupported device type" form linked
     from the repair issue; Renovate;
   - CI:
     - hassfest and `hacs/action` (`category: integration`);
     - lint and types;
     - tests on the HA matrix (minimum 2026.11.x / stable / beta, via
       `uv run --with pytest-homeassistant==<ha> pytest`);
     - a release workflow for tags `v*` that checks `manifest.version == tag` and creates a GitHub release.
6. Scripts:
   - complete `scripts/check-all.sh`;
   - finish `scripts/check_coverage.py` (per-module > 95.0 %, `config_flow.py` = 100 %, from
     `coverage json`);
   - add `scripts/mutation.sh` (mutmut on `parsers.py` and `commands.py`, writes a result
     file for the gate);
   - add `scripts/run-ha.sh`: starts `hass -c work/ha-config` with `custom_components`
     symlinked, completes onboarding and the config flow over the REST API against a
     FakePanel server, and dumps `/api/states` to `work/gates/`.
7. **Transport:** build `LupusClient` in the library (Phase 1 hardens it):
   - injected `aiohttp.ClientSession`, Basic auth, token + `X-Token`;
   - one request in flight, taken **per request**;
   - control-character cleanup.
8. **Capture CLI** on top of it (testing-strategy §2), with redaction tests. Fixtures are
   stored under `src/lupus/testing/fixtures/`.
9. **Harness spike:** FakePanel as an HTTP server (`python -m lupus.testing --port 8099`),
   plus one integration test that loads a dummy config entry against it through HA's shared
   client session. Document in testing-strategy §3 which fixtures are needed (socket
   allowance, teardown without lingering tasks). If a real server does not work inside the
   harness, switch FakePanel to an in-process transport and document that.
10. 🧑 Capture: the orchestrator checks the capture CLI and its redaction tests, then asks the
    owner to create `.env` (`LUPUS_HOST`, `LUPUS_USER`, `LUPUS_PASSWORD`, optional `LUPUS_HTTPS=1`)
    and print this command to run **in the owner's own terminal**, ideally with the ioBroker
    adapter stopped:
    `cd lupus && uv run --env-file ../.env python -m lupus.capture --out src/lupus/testing/fixtures`.
    The owner reviews the redacted files before commit (D-11). The owner runs the read-only capture. Claude resolves API reference §8
    from the data and updates both docs.
11. 🧑 Optional write capture (`--allow-write <device_id>`, a lamp plug only; never `--allow-arm`
    unless the owner asks, with someone at home) on one harmless device; confirms the hold window and whether a
    second connection (camera) is tolerated.
12. Synthetic fixtures for types the owner does not have (`synthetic: true`).
13. Record the owner's answers and decisions D-2, D-3, D-10, D-11 in `docs/decisions.md`.

**Exit criteria**
- `scripts/check-all.sh` exits 0 on both packages' skeletons; CI green on GitHub,
  including hassfest and the HACS action (only "no release yet" may fail).
- Transport tests pass; capture fixtures exist for every endpoint the panel answers; the
  redaction test passes.
- The harness spike test passes in CI.
- API reference §8: every item resolved, or deferred with a reason.
- Owner answered every open question that is due by now.

---

## Phase 1 — Library: read path
**Goal:** `lupus` reads everything ioBroker reads, into typed models.

Slices:
1. **Harden transport:** token TTL + renew on 401 with one retry; typed exceptions
   (`LupusConnectionError`, `LupusAuthenticationError`, `LupusTimeoutError`,
   `LupusResponseError`, `LupusCommandError`); redirects as errors; overload detection
   (status code from Phase 0) with a `retry_after` hint.
2. **Models:**
   - frozen, slotted dataclasses with `__eq__`: `PanelStatus`, `AreaStatus`, `Device`;
   - capability views (`SwitchState`, `MeterReading`, `ClimateState`, `CoverState`,
     `LightState`, `LockState`, …), `Camera`, `LogEntry`;
   - `DeviceType` `IntEnum` plus `UNKNOWN` that keeps the raw number.
3. **Parsers:** one pure function per rule in API reference §5; table-driven tests;
   hypothesis round trips (hue, saturation, colour temperature, setpoint).
4. **Device merge** with ioBroker's precedence (lists > forms > log rows); one log row per
   device; log deduplication and baseline (device-mapping §1.2).
5. **Facade `LupusPanel`:**
   - `async_update_fast()`: panel status + the two device lists;
   - `async_update_slow()`: forms round-robin with a per-cycle request budget, UPIC, cameras, logs;
   - fast requests have priority and the slow cycle yields between requests;
   - `.status`, `.devices`, `.cameras`;
   - `async_get_system_info()` returns the parsed `sysform` settings (no panel UID exists, D-19);
   - "list complete" flag, used for stale-device hysteresis.
6. **FakePanel (read-only)** + fault injection (testing-strategy §3).

**Exit criteria:**
- coverage ≥ 98 % line + branch; mypy strict clean;
- every fixture has a contract snapshot;
- the gate samples at least 5 parsing rules against ioBroker and the fixtures,
  and all match.

---

## Phase 2 — Library: write path and pre-release 🧑
**Goal:** every command in API reference §6, safe by construction.

Slices:
1. **Command builders:** pure functions returning `(endpoint, form)`, built only from
   validated ints and enums. Property tests prove that no input can inject `&`, `=`, `%`
   or a newline.
2. **Panel methods:**
   - `async_set_mode(area, mode)`;
   - `async_switch(device, on, auto_off=None)`, `async_set_level`, `async_cover(device, action)`;
   - `async_set_hue_color`, `async_set_color_temp`, `async_thermostat_*`;
   - `async_lock(device, action)` with retry; `async_ir_command`;
   - `async_set_device_config` (read-modify-write of `ssform`); `async_send_sms(provider, number, text)`.

   A response with `result: 0` raises `LupusCommandError` immediately and sets no pending state.
3. **Pending state (D-8):**
   - the effective state is the requested value until the panel confirms or `hold_window` ends;
   - `add_listener(cb)` fires on confirm, on revert (with a `PendingStateReverted` payload)
     and on expiry;
   - the integration only forwards this to `async_update_listeners()`.
4. **Write debounce** (500 ms, per device) for level, colour, colour temperature and setpoint.
5. **Stateful FakePanel** (`apply_delay`, request log); capture `--allow-write`; live tests (read-only by default).
6. README, CHANGELOG. The release of **`0.1.0a1`** (TestPyPI, then PyPI) moves to Phase 6 (D-26). The API stays 0.x
   (breaking changes allowed) until 1.0.0 in Phase 6.

**Exit criteria:**
- every row of API reference §6 has a test asserting the exact request;
- pending-state tests use time control;
- `scripts/mutation.sh` ≥ 90 % killed on parsers and commands;
- `0.1.0a1` installs from PyPI: deferred to Phase 6 (D-26).

---

## Phase 3 — Integration core (Bronze + Silver)
**Goal:** a loadable integration with config flows, coordinators, the alarm panel and the
read-only entities.

Slices:
1. **`__init__.py`:**
   - `runtime_data` dataclass (panel, fast and slow coordinators);
   - first refresh of the **fast** coordinator via `async_config_entry_first_refresh`; the
     slow coordinator's first refresh runs in the background;
   - `ConfigEntryNotReady`, `ConfigEntryAuthFailed`; unload; options update listener → reload;
   - `VERSION = 1`, `MINOR_VERSION = 1`, plus an `async_migrate_entry` skeleton;
   - logout on unload (our decision; ioBroker never logs out).
2. **`coordinator.py`:**
   - two `DataUpdateCoordinator`s with `always_update=False`;
   - `UpdateFailed(retry_after=…)` on overload;
   - log once when unavailable, once on recovery;
   - the listener bridge for pending state (Phase 2.3).
3. **`config_flow.py`:**
   - user step: host, username, password, HTTPS, verify SSL; no title, no interval;
     `test-before-configure`; no unique ID, duplicate check by host and "same panel" check by device fingerprint (D-19, supersedes "unique ID = panel UID");
   - reauth and reconfigure (both check the unique ID);
   - options: alarm-mode mapping, code (D-7), Nuki door link.
4. **`entity.py`:** base entity with `DeviceInfo` per the device mapping, availability from
   `reachable`, `has_entity_name`.
5. **Platforms:** `alarm_control_panel` (device mapping §1.1, including the triggered matrix
   test), `binary_sensor`, `sensor`, `event` (logs, §1.2).
6. **Actions** (Bronze `action-setup`):
   - `services.yaml` and `services.py` with `LupusService` / `LupusServiceArgument` `StrEnum`s;
   - `send_sms` registered in `async_setup` with `async_register_admin_service`, with
     `config_entry_id`, number validation and response data;
   - ⚠ VERIFY that the admin helper supports `SupportsResponse` in 2026.11; otherwise check
     `call.context.user_id` explicitly.
7. **Diagnostics** with redaction, `translations/en.json` and `de.json`, `icons.json`,
   `brand/` images, repair issue "no alarm code".
8. `quality_scale.yaml`: Bronze and Silver rules `done` with code and tests.

**Exit criteria:**
- every Bronze and Silver rule verified (measured: per-module coverage > 95.0 % and
  `config_flow.py` 100 %, via `scripts/check_coverage.py`);
- `scripts/run-ha.sh` loads the integration in a real HA against FakePanel, and the
  `/api/states` dump in the gate report matches the expected entities.

---

## Phase 4 — Full device coverage 🧑
**Goal:** parity with ioBroker, every row in device-mapping §1–§7.

Slices (reorder after Phase 0 shows what the owner has), each as a device-type slice (see the orchestrator):
0. Read-only leftovers from Phase 3 (D-27): sensors for types 20, 54, 78 and the meter sensors of 50; §7 unknown types (`raw_status` sensor + repair issue); per-device `activity` event; `alarm_reason` sensor; trust-on-first-use certificate pinning (library `Fingerprint`).
1. Switch 24/48/53 + power/energy (48) + `auto_off` number + entity service `turn_on_for`
   (registered in `async_setup` via `async_register_platform_entity_service`).
2. Light: 66 (dimmer or on/off), 74 (Hue HS + colour temperature + level).
3. Cover: 76 + timing numbers + slat switch.
4. Climate: 79 + valve sensor + offset number.
5. Lock: 57 (Nuki) + door link.
6. Button: 52 (IR modes).
7. Config selects and switches (`sresp_*` per-field option sets, `always_off`, `bypass`, …).
8. Camera (device-mapping §6: separate connection, stills cache, opt-in stream; test that
   polling continues while a stream is open).
9. Run `reviewer` scope `parity` after slices 3, 6 and 9.

Then: 🧑 release library `0.1.0aN`, pin it in `manifest.json`, and pre-release the
integration. The owner installs it via Settings → Marketplace → GitHub link, **with the
ioBroker adapter stopped** so two pollers do not overload the panel, and confirms their real
devices behave.

**Exit criteria:**
- `reviewer` scope `parity`: 100 % of rows implemented or moved to §8 with a reason;
- all command round-trip tests green;
- owner confirmation recorded in `work/gates/phase-4.md`.

---

## Phase 5 — Gold and Platinum
Tasks:
- dynamic devices and stale-device removal with hysteresis (device-mapping header);
  `async_remove_config_entry_device`;
- repair issues: unknown type, no alarm code, untested firmware;
- entity categories and disabled-by-default per the device mapping;
- translated exceptions; icon translations; strict typing in the integration;
- discovery: DHCP only if Phase 0 found a MAC OUI. If it is implemented, also
  `discovery-update-info`. Otherwise `exempt`, with the reason (⚠ VERIFY whether the
  Marketplace honours DHCP matchers of custom integrations);
- docs for every `docs-*` rule (README sections per the `docs-*` rules); migration guides from
  ioBroker.lupusec and from core `lupusec`. The README is in English; German is covered by
  `translations/de.json`.

**Exit criteria:**
- every rule in `quality_scale.yaml` is `done` or `exempt` with a valid reason, verified in
  the batched gate review;
- mutation score still ≥ 90 %;
- `run-ha.sh` state dump unchanged except for intended differences.

---

## Phase 6 — Release 🧑
1. Owner tests install and update between two integration pre-releases from the Marketplace.
2. Soak test: 7 days on the owner's system with debug logging. Every bug gets a regression
   test first.
3. Release library `1.0.0` (API frozen, semver from here) and integration `1.0.0`, as full
   GitHub releases with notes; `manifest.version` = tag.
4. Catalog: Claude prepares the `hacs/default` PR text and checklist. **The owner opens the
   PR from their personal account.**

**Exit criteria:** releases published; Marketplace install and update verified by the
owner; catalog PR text ready.
