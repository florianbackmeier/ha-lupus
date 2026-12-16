# STATUS

Cross-session memory. Claude Code updates this at the end of every session. Keep it short.

**Current phase:** 0 — stopped at the first owner item (task 10, capture). Gate not run.
**Last gate:** –

## Done in Phase 0 (2026-12-15)
- Tasks 2–3: `reference/` cloned (gitignored; ioBroker at `3f0a48c`, HA core sparse); HA guidance vendored in `docs/ha-core/` with NOTICE.
- Task 4: `lupus/` library scaffold (uv workspace, hatchling, Python 3.14.2, MIT + ioBroker NOTICE, CHANGELOG, SECURITY, CODEOWNERS, `fail_under = 98`).
- Task 5: integration skeleton (`manifest`, `hacs.json`, `translations/en.json`, `quality_scale.yaml` all `todo`, `brand/` placeholder icons, minimal user config flow, setup/unload with logout), issue templates, Renovate.
- Task 6: `scripts/check-all.sh` (flags `--lib`, `--int`, `--no-hassfest`), `check_coverage.py`, `check_translations.py`, `mutation.sh` (skips until `parsers.py`/`commands.py` exist; its mutmut output parsing is untested), `run-ha.sh` (real HA + FakePanel; entry loads, states dumped to `work/gates/ha-states.json`).
- Task 7: `LupusClient` (Basic auth, token/X-Token with TTL renewal, one request in flight, control-char cleanup, redirects as errors).
- Task 8: capture CLI `python -m lupus.capture` (read-only by construction) + redaction with leak gate over all fixtures.
- Task 9: harness spike passes; real localhost FakePanel works in `pytest-homeassistant` (see testing-strategy §3).
- Task 12 (partly): `synthetic_xt2` fixture (hand-written, `synthetic: true`).
- Task 13: D-16 in `docs/decisions.md`.
- CI workflows written (SHA-pinned): not yet run on GitHub.
- `scripts/check-all.sh` green locally: library 446 tests / 99 %, integration 23 tests / 100 % per module. hassfest NOT run (no Docker daemon here).

## Owner actions (🧑) — Phase 0 stops here
1. ~~Q2, Q3~~ answered 2026-12-16 (D-18): area 2 unused by the owner but supported via synthetic data; no write-test device, so task 11 is dropped.
2. GitHub repo `florianbackmeier/ha-lupus` exists but is private with no description or topics: make it public, enable issues, set description and topics (needed for the HACS action).
3. Create `.env` in `lupus/`: `LUPUS_HOST`, `LUPUS_USER`, `LUPUS_PASSWORD`, optional `LUPUS_HTTPS=1` (and `LUPUS_VERIFY_SSL=1` only with a valid certificate). Stop the ioBroker adapter. Then run in your own terminal:
   `cd lupus && uv run --env-file .env python -m lupus.capture --out src/lupus/testing/fixtures --model XT2 --firmware <firmware>`
   (model and firmware only name the folder). Review the redacted files (names, ids, log messages, camera and Nuki data) before committing (D-11). Claude never reads `.env`.
4. GitHub settings: protect tags `v*` and `lupus-v*` (ruleset), create environments `release` and `pypi` with required reviewers (D-17).

## Next
- After the capture is committed: resolve API reference §8 from the data (update both docs), decide the panel unique ID, add synthetic area-2 fixtures, run the Phase 0 gate (clean clone, `check-all.sh`, Opus `security` review, CI check, `work/gates/phase-0.md`), then Phase 1.

## Not done / deviations
- Task 11 (write capture) dropped (D-18): hold window stays at the untuned default; all write paths are "untested on hardware".
- No reauth step yet in the config flow and no unique ID (Phase 3 / after capture).
- Repo is not pushed to `main`: this session was told to develop on branch `claude/hopeful-noether-94gram`. No PR opened (CLAUDE.md rule 8).
- ⚠ VERIFY: the CI HA-version matrix job (`uv pip install pytest-homeassistant==…` after `uv sync`) and the hacs/hassfest actions have never run.
- ⚠ VERIFY: HACS tolerance of the `lupus-v*` library tags and the `lupus/` folder (D-14).
- ⚠ VERIFY: PyPI name `lupus` was free on 2026-12-15 (404); check again at the first upload.
- `.claude/settings.json` did not exist; created with the deny list CLAUDE.md describes.

- Security review findings deferred to Phases 1 and 3: D-17.

## ⚠ VERIFY items still open
Capture `XT2_0.0.3.5L` is redacted but untracked until the owner approves it (D-11). The
synthetic fixture writes `log_time` as a date string; the panel sends Unix seconds.
§2: `tokenGet` rejected once with a correct login, then accepted (cause unknown).
`docs/lupusec-api-reference.md` §8: all 13 open; the capture answers 1–5, 7–9, 11–13 in part.

## Device types: support status
| Type | Device | Fixture | Library | Integration | Tested on hardware |
|---|---|---|---|---|---|
| 4, 24, 48 | door contact, switches | synthetic | – | – | no |
