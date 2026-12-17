# Phase 4 gate: Full device coverage

Clean clone of 24ca0d0 (after the first Opus review round on 38660f9 and its fixes).

## Results
- Clean clone `scripts/check-all.sh`: passed. Library 2722 tests (coverage gate 98 %). Integration 1053 tests, 562 snapshots; every module above 95.0 %, `config_flow.py` 100 %; ruff, ruff format, mypy strict, translations. hassfest is skipped locally (no Docker daemon).
- CI on 24ca0d0: library, integration, HA 2026.11.0, HA stable, HA beta and hassfest green. `hacs` fails only because the repo is private (D-26).
- `scripts/run-ha.sh synthetic_xt2_full`: real HA loads the integration; 65 states in `work/gates/ha-states.json` (alarm panels, binary sensors, sensors, two lights, climate, cover, lock, switch, numbers, buttons). Config entities (selects, setting switches, cameras, `raw_status`) are disabled by default and absent from the dump. No deprecation warnings from `lupus`.
- Phase exit criteria:
  - `reviewer` parity: every row of `docs/device-mapping.md` §1-7 is implemented or moved to §8 with a reason (D-28, D-29). Remaining differences are listed below.
  - Command round-trip tests are green (library write path and the integration platforms through FakePanel).
  - Polling continues while a camera stream is open (tested; FakePanel counts one request in flight).

## Reviews
See `work/reviews/phase-4.md`: Opus `ha`, `security` and `parity`. One critical (admin-only settings, D-25), several problems, all fixed or recorded in D-28 and D-29. **The fixes were not re-reviewed by a second Opus pass.** Parity reviews also ran after slices 1-6 (Sonnet).

## Open items
- Deferred to Phase 5 (D-29): TLS pinning, reconfigure probe through the live client (rule 7), `async_remove_config_entry_device`, library wrapping of builder `ValueError`, a library setter for single shutter times, Nuki status sensor and door link (no capture).
- Never confirmed on hardware (⚠ VERIFY, listed in `work/STATUS.md`): cover level 100 = open, `turn_time` unit, `hue_cmode`, colour-temperature scale, thermostat 5-30 °C, type 66 `level`, Nuki tokens, camera second connection, log tokens, `alarm_reason` value set.
- The owner installs it next to the real panel with the ioBroker adapter stopped (after the Phase 6 release, D-26). Entities that write (switches, covers, locks) must be tried by the owner on purpose; the tests use FakePanel only.

## Owner actions
1. Read this report and `work/reviews/phase-4.md`; decide whether a second Opus pass over the fixes is wanted before Phase 5.
2. Record the confirmation here and sign off Phase 4.

**SIGNED OFF by the owner ("Sign off Phase 5", read as: Phase 4 signed off, start Phase 5), 2026-12-17.** No second Opus pass over the fixes was requested.
