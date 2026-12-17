# Phase 3 gate: Integration core (Bronze + Silver)

Clean clone of c2d3e7b (first gate run), then the review fixes (0c6666e, 22b39fa).

## Results
- Clean clone `scripts/check-all.sh`: passed (before the review fixes). After the fixes the same script passes on the working tree for both packages: library 2422 tests; integration 542 tests, 327 snapshots; every module above 95.0 %, `config_flow.py` 100 %; ruff, ruff format, mypy strict, translations.
- CI on 22b39fa: library, integration, HA 2026.11.0, HA stable, HA beta and hassfest green. `hacs` fails only because the repo is private (D-26). The pinned-PyPI install job is skipped until the release.
- `scripts/run-ha.sh synthetic_xt2_full`: real HA loads the integration; 44 states in `work/gates/ha-states.json`: both alarm panels (area 1 disarmed, area 2 triggered), panel flags, door contacts, per-device battery, tamper, detector and door alarm sensors. The log event and signal sensors are disabled by default and absent from the dump. No deprecation warnings from `lupus` after the fixes.
- hassfest runs only in CI (no Docker here); its quality-scale step does not appear to run the per-rule validators for a custom integration, so those rules are proven by tests and review only.

## Reviews
See `work/reviews/phase-3.md`. One critical (slow coordinator stopped polling by default), several problems, all fixed or recorded in D-27. **The fixes were not re-reviewed by a second Opus pass.**

## Open ⚠ items (also in `work/STATUS.md`)
- Reconfigure of a loaded entry probes through a second client, so one request can overlap a poll (rule 7). Needs the probe to use the live client.
- TLS certificate pinning (library change), moved to Phase 4 item 0.
- Event tokens for arm, disarm, tamper, power and contact are unconfirmed by any capture.
- Area-2 "in use" signal, panel `reachable` not used, `Device.alarm` for `""`.
- Deferred rows: §4 sensors, §7 unknown types, `activity` event, `alarm_reason`, SMS limiter persistence.
- Docs rules and `dependency-transparency` stay `todo` (Phases 5 and 6).

## Owner actions
1. Read this report and `work/reviews/phase-3.md`; decide whether the second Opus pass over the fixes is wanted before Phase 4.
2. Phase 3 sign-off.

**PENDING OWNER**
