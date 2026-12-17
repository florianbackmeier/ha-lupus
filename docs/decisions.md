# Decisions (ADR log)

Format: **D-n — title.** Status (`proposed` = needs the owner's OK before Phase 1 ends,
`accepted`, `superseded by D-m`). Context → decision → consequences. Claude Code appends
new decisions here and never edits an accepted decision in place; it supersedes it with a
new one.

## D-1 — Two repositories: async library + thin integration (accepted)
HA guidance says protocol parsing belongs in a PyPI library, and the Platinum rules
`async-dependency` and `inject-websession` require one. The Marketplace allows one
integration per repository.
→ `aiolupusec` (PyPI, MIT) holds the client, models, parsers, commands, `FakePanel` and the
capture CLI. `ha-lupusec-xt` holds `custom_components/lupusec_xt` and only maps library
models to HA entities.
→ Both repos sit side by side in one workspace. During development
`[tool.uv.sources] aiolupusec = { path = "../aiolupusec", editable = true }`. The
integration's CI uses a git source at a pinned library SHA. `manifest.json` `requirements`
always pins a released version (`aiolupusec==0.x.y`), and anything installed on real HA
needs a library (pre-)release first. The gate verifier points the path source at its clean
clone.

## D-2 — Domain `lupusec_xt`, display name "Lupus Electronics XT" (proposed)
`lupusec` belongs to the core integration. Reusing it would override core and makes the
catalog refuse the repository. A different domain coexists with core.
Risk: catalog reviewers could read "same hardware" as "replaces a core integration". If that
happens, users can still add it from a link. Alternatives: `lupus_xt`, `lupusec_xt2`.

Answer: lupus

## D-3 — PyPI name `aiolupusec` (proposed)
Free on PyPI as of 2026-12-15 (also free: `pylupusec`, `lupusec-xt`). The `aio` prefix
signals asyncio, following HA naming habits.

Answer: lupus

## D-4 — Supported panels: XT1 Plus, XT2, XT2 Plus, XT3; XT4 best-effort (accepted)
XT1 without Plus uses a different API and stays with the core integration.

## D-5 — Minimum HA 2026.11.0, Python 3.14 (accepted)
Needed for the Marketplace, the official `pytest-homeassistant` and the 2026.11 naming model.

## D-6 — Tiered polling, not user-configurable (accepted)
HA rule. Fast coordinator ~2 s, slow coordinator 60 s, one request in flight. Final values
come from Phase 0 latency measurements (testing-strategy §6).

## D-7 — Optional HA-side alarm code (accepted)
The panel API has no code check. The options flow stores an optional numeric code (hashed
with a salt, compared in constant time). Without a code, a repair issue informs the user.

## D-8 — Optimistic writes with a hold window (accepted)
ioBroker issue #116 shows that panel reads lag behind writes. Entities show the requested
state for up to `hold_window` (default 10 s, tuned from the Phase 0 write capture) or until
the panel confirms. If the panel never confirms, the entity reverts and logs a warning.

## D-9 — Licences (accepted)
`aiolupusec`: MIT, with ioBroker.lupusec's MIT notice reproduced in `NOTICE`, because
parsing rules and endpoint knowledge are derived from it. Integration: MIT. Vendored HA core
skills: Apache-2.0 headers kept, plus a `NOTICE`.

## D-10 — Brand images (proposed)
A self-made icon (shield + "XT"), not the Lupus Electronics logo, so that the project does
not look like an official Lupus product. The README states that it is unaffiliated.

Answer: Accepted.

## D-11 — Redacted panel fixtures are published (proposed)
Fixtures ship inside the library (`aiolupusec.testing`) so that the integration's tests can
use them. They are public on GitHub and PyPI. The owner reviews the redacted capture before
the first commit that contains it.

## D-12 — Claude may push, including main (accepted)
CI feedback is part of every phase gate, so waiting for the owner to push stalls the loop.
→ Claude may push. Anything destructive, tagging, releasing, publishing and PRs stay with the owner,
enforced by the deny list in `.claude/settings.json`. Supersedes the "never push" part of the original
rule 8.

## D-13 — One orchestrator, no skills, no hooks (accepted)
Subagents cannot spawn subagents, and skills and hooks added hops without adding safety.
→ `claude --agent orchestrator` runs PLAN.md as the main session. Agents: `api-archaeologist`,
`test-designer`, `reviewer` (scopes `ha`, `security`, `parity`). Safety rests on the deny list
in `.claude/settings.json`. Vendored HA guidance lives in `docs/ha-core/` as Markdown.

## D-14 — One repository, uv workspace (accepted)
Supersedes the two-repository layout and the wiring in D-1 (the library/integration split
itself stands). One repo holds `custom_components/lupusec_xt/` and `tests/` at the root (HACS
requires that) and the library in `aiolupusec/`, a uv workspace member
(`aiolupusec = { workspace = true }`). `manifest.json` still pins a released library version,
and CI also tests against that PyPI release. Integration tag `vX.Y.Z` makes a GitHub release;
library tag `aiolupusec-vX.Y.Z` only publishes to PyPI. ⚠ VERIFY HACS tolerates the extra
tags and the library folder (check again when preparing the catalog PR in Phase 6).

## D-15 — Names: repo `ha-lupus`, domain `lupus`, library `lupus` (accepted)
Accepts D-2 with the owner's answer (domain `lupus`, display name "Lupus Electronics XT"; core has
no `lupus` integration) and D-3 (PyPI name `lupus`, import `lupus`, folder `lupus/`, tags
`lupus-vX.Y.Z`), and D-10 as answered. The GitHub repo is `ha-lupus`. Read `aiolupusec` in
D-1/D-14 and `lupusec_xt` in D-2 as the new names. ⚠ VERIFY the PyPI name at the first upload.

## D-16 — Phase 0 working decisions (accepted)
- **Fixture ids and names are redacted** (`dev-N`, `Device N`); the real id format is therefore
  not preserved in fixtures. ⚠ VERIFY that no parser rule depends on the id format.
- **Capture CLI is read-only by construction:** it only calls endpoints in
  `lupus.capture.READ_ONLY_ENDPOINTS` and has no write flags. `--allow-write` (PLAN task 11)
  is added after the owner's read capture shows the row fields it needs.
- **`systemGet` and `recordListGet`:** method unknown, so the capture tries GET, then POST with
  an empty body (both read state by name). Recorded per endpoint in `meta.json`.
- **Panel unique ID** is undecided until `systemGet` has been captured (API reference §8 items
  4 and 5). The Phase 0 config flow therefore sets none; Phase 3 adds it with the duplicate
  check and reauth.
- **`LupusResponseError.status`** carries the HTTP status (needed for overload detection).
- **Integration uses `probatio`** (`import probatio`), as core does since 2026.9.
- **Dev tooling:** `aioresponses` dropped (incompatible with aiohttp 3.14); library tests run
  with `-p no:pytest_homeassistant`.

## D-17 — Phase 0 security review: deferred items (accepted)
Opus `security` review of Phase 0 (2026-12-15). Fixed in Phase 0: redaction gaps (free-text
repeats of names, phone and IPv4 forms, key families, token learned mid-capture, meta.json leak
check), capture hardening (sample clamp, logout, no tracebacks), deny list, release environment,
uv pin. Deferred, with the phase that owns them:
- **Phase 1:** on 401 with a cached token, drop the token and retry once before raising
  `LupusAuthenticationError`; `logout()` should not fetch a new token just to log out.
- **Phase 3 (config flow):** TLS. HTTPS panels are self-signed and `verify_ssl` defaults to
  `False`, which lets a LAN attacker read the Basic-auth header. Prefer trust-on-first-use
  certificate pinning (`aiohttp.Fingerprint`, fingerprint stored in the entry) over a plain
  off switch, and warn when plain HTTP is chosen. Unique ID plus `already_configured`
  (a duplicate entry breaks the one-request-in-flight rule). Log out after the config-flow
  probe and before raising `ConfigEntryNotReady`/`ConfigEntryAuthFailed`. Do not send the
  password back as a suggested value; use a password selector.
- **Later:** `python -m lupus.testing` may refuse non-loopback `--host` without a flag.
- **Owner (GitHub):** protect tags `v*` and `lupus-v*` with a ruleset; create the `release`
  and `pypi` environments with required reviewers.

## D-18 — Owner answers Q2 and Q3 (accepted, 2026-12-16)
- **Q2, area 2:** the owner's panel does not use it, but other users may. Area 2 is therefore
  supported like area 1 and must be covered by synthetic fixtures and tests (device-mapping
  §1.1 incl. the triggered matrix), never by hardware data. The "create the area 2 alarm
  entity only if in use" signal stays ⚠ VERIFY: the owner's capture shows what an unused
  area 2 looks like (`pcondform2`), but not what a used one looks like.
- **Q3, write-test device:** none available. PLAN Phase 0 tasks 11 (write capture) is
  **dropped**; `--allow-write` is not built. Consequences: the write model (API reference §6)
  stays "what ioBroker does" and is covered by FakePanel tests only, and the D-8 hold window
  keeps its default of 10 s (⚠ VERIFY, untuned). Whether a second connection (camera) is
  tolerated while polling (§8 item 12) also stays unconfirmed by hardware. Arm/disarm and
  switching are never tested on the owner's panel; everything that writes is marked
  "untested on hardware" in the support table until a user reports otherwise.

## D-19 — No panel unique ID in the API (accepted, 2026-12-16)
The XT2 capture (firmware 0.0.3.5L) exposes no serial, MAC or model in `systemGet`,
`panelCondGet` or any other captured read endpoint (API reference §8 items 4, 5). The host is
not an identifier. Decision for Phase 3:
- the config entry has **no unique ID**; duplicates are refused with
  `_async_abort_entries_match` on the normalised host (and port), which also protects the one
  request in flight rule;
- device registry identifiers are `(DOMAIN, f"{entry.entry_id}_{sid}")` and the panel device
  uses `(DOMAIN, entry.entry_id)`;
- reconfigure and reauth verify "same panel" by device fingerprint: at least one `sid` of the
  stored device set must still be present (reauth/reconfigure abort `wrong_panel` otherwise);
  this replaces the `unique_id_mismatch` wording in `docs/testing-strategy.md` §4;
- `DeviceInfo` has no model or firmware for the panel; the model is shown only if the user
  states it (not asked in v1); devices show `ver` as `sw_version`.
⚠ VERIFY on other models (XT1 Plus, XT2 Plus, XT3): if one exposes an ID, use it and migrate.

## D-20 — Keep the XT2 capture unchanged (accepted, 2026-12-16)
The Phase 0 security review noted that shifted event times keep their gaps, and with the real `capture_date` and the commit time they let a reader place about four weeks of events in real time. The owner accepts this and keeps `XT2_0.0.3.5L/` as committed. Future captures use the same tool; the owner can trim them before committing.

## D-21 — Newest log row per device, not ioBroker's last row (accepted, Phase 1)
ioBroker's "last row in `logrows` order wins" is the result of a typo and shows the oldest of
the rows, because the panel lists newest first. `assign_logs` picks the newest row per
(area, zone); ties go to the first row received; undated rows lose against dated ones.
`Device.id` uses `id || sid` like ioBroker.

## D-22 — Capability views move to Phase 4 (accepted, Phase 1)
PLAN Phase 1 slice 2 listed capability views (`SwitchState`, `MeterReading`, `ClimateState`,
`CoverState`, `LightState`, `LockState`). Phase 1 ships the parsers (temperature, humidity,
wind, thermostat, shutter, hue and so on) but no typed views: only the real capture has
types 4, 11, 24, 48 and 93, and a view without a consumer would be guessed. Each view is
built with its device-type slice in Phase 4, together with the entity that reads it.
`Device.raw` carries every field until then.

## D-23 — Overload aborts the slow cycle (accepted, Phase 1)
A `LupusOverloadError` stops the slow cycle at once and propagates with `retry_after`
(capped at 300 s), so the integration can back off instead of sending the rest of the
cycle to a struggling panel. What the cycle already read is kept.

## D-24 — `deviceEditPost` sends the whole ssform (accepted, Phase 2)
ioBroker drops ssform fields whose value is `0`, `false` or `""`. A browser submits the whole
form, and a dropped zero could silently reset a setting, so `build_device_edit_form` keeps
every field. ⚠ VERIFY on hardware; writes stay untested on the owner's panel (D-18).

## D-25 — Write-path hardening (accepted, Phase 2)
From the Phase 2 security review:
- `LockAction.OPEN` is sent once. `LOCK` and `UNLOCK` keep their retries, serialised per device
  by an `asyncio.Lock`, so two callers never interleave.
- `LupusPanel.async_shutdown()` cancels debounce timers, flush tasks, lock retry loops and
  hold-window timers. Writes after it raise `LupusCommandError`. The integration calls it on unload.
- The ssform write refuses a form whose `id` differs from the device id, non-scalar values, flags
  outside 0/1, `sresp_*` outside 0..99, and names or `send_notify` that are too long or hold
  control or format characters.
- `Command` repr shows the field names only (no phone numbers or SMS text). Digits are ASCII only.
- Gate review additions: device-settings writes are serialised per device; every write is a
  task that `async_shutdown` cancels, also writes queued behind the client lock; the SMS
  provider is validated (`SmsProvider(provider)`); text validators reject control, format,
  surrogate, private-use, unassigned and separator characters.
- Hue colour, saturation and colour temperature are floored, as ioBroker does (`tools.ts`).
- The integration exposes `bypass`, `bypass_tamper` and `sresp_*` changes admin-only too.
- The integration must register the SMS action admin-only with a cooldown and an hourly cap, and
  must never retry a failed SMS or log its number or text.

## D-26 — No release and no public repo before Phase 6 (accepted by the owner, 2026-12-17)
Nothing is released or published until everything is finished and manually tested (Phase 6):
no `0.1.0a1`, no PyPI or TestPyPI upload, and the repo stays private. Consequences:
- Phase 2's exit criterion "`0.1.0a1` installs from PyPI" and Phase 2's 🧑 release step move to Phase 6.
- Until then `manifest.json` pins the planned version (`lupus==0.1.0a1`) but the integration is
  tested against the workspace library. The CI job that installs the pinned PyPI version, and the
  `hacs` job, are expected to fail or skip until the release; they are not gate blockers before Phase 6.
- Installing on a real HA before Phase 6 needs the library from the repo, not from PyPI.
- Owner actions "make the repo public, protect tags, create `release`/`pypi` environments" move to Phase 6.

## D-27 — Phase 3 gate: scope and decisions (accepted)
Opus `ha`, `security` and `parity` reviews of Phase 3. Fixed in the gate round: slow
coordinator kept alive, logout on failed setup and after probes, `CONFIG_SCHEMA`,
`OptionsFlowWithReload`, code kept when the options field is empty (explicit `remove_code`),
password selectors with no password suggested back, host normalisation (`invalid_host`),
duplicate detection by host plus device-id overlap, device-id fingerprint refreshed after polls,
PBKDF2 off the event loop plus code lockout, diagnostics redaction through the library
patterns, log classification in the library (`LogEntry.category`), typed `Device.active` and
`Device.version`, keypad type names, remaining read-only detector types, INFO-level log once.
Decisions:
- **Hidden home mode while active** shows the default HA state of its slot (home1 `armed_home`,
  home2 `armed_night`, home3 `armed_custom_bypass`). The duplicate check only covers visible modes.
- **Panel availability does not use `PanelStatus.reachable`** (rssi 0 meaning is unverified, and
  marking an alarm panel unavailable on a guess is worse than a stale flag). ⚠ VERIFY.
- **TLS:** `ssl` now defaults to on (`verify_ssl` stays off, panels are self-signed). Trust-on-first-use
  certificate pinning (D-17) needs library support (`aiohttp.Fingerprint`) and moves to Phase 4.
- **Empty stored device-id set** (panel without devices at setup) accepts any panel in reauth and
  reconfigure; the set is filled on the first poll that sees devices.
- **Alarm code lockout:** from the third wrong code (arm or disarm, per entry, no decay) the code is
  locked for 30 s, doubling with each further failure, capped at 15 min; a locked code refuses even the
  right code (`code_locked`); a correct code resets. Hashing runs in the executor.
- **Detector alarm fallback:** `Device.alarm` (None only when `alarm_status` is absent; "" counts as no alarm,
  Phase 1 contract) decides, `Device.active` is the fallback; door contacts show `active`.
- **Signal sensor** is created only for devices with a non-zero rssi (`{WEB_MSG_NA}` parses to 0).
- **Deferred to Phase 4** (no slot before): §4 read-only sensors (types 20, 54, 78, sensors of 50),
  §7 unknown-type handling (`raw_status` sensor, repair issue), per-device `activity` event,
  `alarm_reason` sensor, SMS rate-limit persistence across restarts.

## Open questions for the owner
Q2, Q3 and Q7 are answered (D-18, D-15). The rest before Phase 1 ends.
1. Which panel model and firmware do you have? Which device types are installed? (Phase 0
   capture answers this automatically.)
2. Is area 2 in use? **Answered (D-18): not by the owner, but other users may use it.**
3. Which harmless device may the capture CLI switch for the write test? **Answered (D-18): none available.**
4. Keep the core `lupusec` integration installed in parallel during migration, or remove it?
5. Default mapping of Home1/Home2/Home3 → HA states (device-mapping §1.1): OK?
6. Should SMS sending be included in v1.0?
7. GitHub owner name and your codeowner handle (repo name: `ha-lupus`, see D-15).

## D-28 — Phase 4 parity review of the actuators (accepted)

- Power and energy sensors exist for types 48 and 50 only. ioBroker also parses them for
  24, 53 and 66, but no fixture shows the tokens there; moved to §8 until a capture exists.
- The Nuki `status` sensor and the door-contact link need a capture and are deferred (§8).
- OPEN on a lock is sent once and never retried (D-25); ioBroker retries it up to 10 times.
- Shutter time numbers refuse to write while one of the three times is unknown, because the
  panel takes all three together and a missing one would be written as 0.
- Open: cover direction (level 100 = open), the 5–30 °C thermostat range and `turn_time`'s
  unit are ⚠ VERIFY on hardware.

## D-29 — Phase 4 gate decisions (accepted)

- **Admin-only settings.** The setting switches (bypass, bypass tamper, latch report, slat
  turning), the response and mode selects and the device numbers need an admin user
  (`async_require_admin`). A call without a user (automation) is allowed, as for admin
  services. Reason: a non-admin could otherwise bypass a sensor or change a panic
  response without disarming (D-25).
- **Alarm code guards the door.** When an alarm code is stored, the Nuki lock sets
  `code_format` and needs the code for lock, unlock and open, through the same hashed
  compare and lockout as the alarm panel (D-7).
- **Response selects only on types 7, 17, 37 and 81** (ioBroker lupusec.ts:663). Every ssform
  carries the `sresp_*` fields, so the type decides.
- **Camera stills** are fetched one at a time across slots and a stream is closed explicitly
  when its HA client goes away. The camera URL path may not contain `& = # ?` and its
  query may not use `cam` or `cmd`.
- **Camera flag.** The camera does not set `CameraEntityFeature.STREAM`: it has no
  `stream_source`, only the MJPEG proxy.
- `raw_status` is disabled by default (mapping §7).
- **Deferred to Phase 5 (owner decision at the gate):** TLS pinning with
  `aiohttp.Fingerprint`, probing the reconfigure flow through the live client,
  `async_remove_config_entry_device`, a Nuki capture for the status sensor and door link.

## D-30 — Phase 5 gate fixes: pinning by exact certificate, stale-device guards (accepted, 2026-12-17)
- Pinning compares the peer certificate byte for byte after the handshake
  (`pinned_context`), with no chain validation, so an expired or weak self-signed
  panel certificate still works and any other certificate fails before a request is sent.
- Reconfigure never sends credentials to a panel that shows another certificate than the
  pinned one: it shows both SHA-256 fingerprints first (`confirm_certificate`). Reauth
  keeps an existing pin and pins only an entry that has none. The user step pins silently
  (first use). No migration for entries without a pin: nothing is released yet.
- Stale removal counts only while the fast lists that once had rows still have rows
  (`has_fast_devices`), and the UPIC list and the camera list have been read
  (`devices_complete`, `cameras_complete`). Manual removal is refused until then and
  while the entry is not loaded. Removal uses `async_remove_device`.
- Platforms forget a device's entity keys when the entity is removed, not when the device
  is absent from one poll.
- `certificate` is redacted in diagnostics. `LupusConnectionError` no longer chains the
  aiohttp error (it can carry host and certificate details).

## D-31 — Public repo: HACS install with the library pinned to a commit (accepted, 2026-12-17)
The repository is public (supersedes the "stays private" and "pins `lupus==0.1.0a1`" parts of
D-26 and the PyPI wording of D-14). The integration must work through HACS without a PyPI release:
- `manifest.json` `requirements` is `lupus @ https://github.com/florianbackmeier/ha-lupus/archive/<sha>.zip#subdirectory=lupus`.
  The archive form needs no git binary in the Home Assistant container. Verified: `uv pip install`
  of that URL into a clean venv imports `lupus`. ⚠ VERIFY: hassfest accepts a URL requirement; fallback
  `git+https://...@<sha>#subdirectory=lupus`.
- The pin is the last commit that changed `lupus/src` or `lupus/pyproject.toml`. `scripts/pin-library.sh`
  writes it; run it in its own commit after every library change and push before users update.
  `tests/test_manifest_pin.py` fails when the library changed after the pinned commit.
- Open TODO (README top): publish to PyPI, then pin `lupus==<version>` and drop the URL.
- No tag or release exists yet, so HACS installs the default branch until the owner tags `vX.Y.Z`.

## D-32 — Panel model chosen by the user; brand name without "XT" (accepted, 2026-12-17)
The API reports no model (D-19), so the config flow asks for it (`model`: XT1 Plus, XT2, XT2 Plus,
XT3, XT4; reconfigure can change it).
- The panel device is named `Lupus <model>` and carries `model=<model>`; the manufacturer stays
  `Lupus Electronics`. Entity friendly names follow the device name.
- The integration name and entry title are `Lupus Electronics` (no "XT").
- No entry migration: an entry without `model` keeps working as `Lupus Electronics` with no device
  model, because guessing a model would be wrong more often than not.
- Existing entity ids are not renamed (the registry keeps them); only the device name changes.
- Brand images: `brand/logo*.png`, `dark_logo*.png` (wordmark) and `icon*.png`, `dark_icon*.png`
  (wolf mark), rendered from `docs/assets/lupus-electronics.svg`.
