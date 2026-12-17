# Phase 5 gate: Gold and Platinum

Gate tree: e1ec3ad (fresh clone).

- `scripts/check-all.sh` on the clean clone: passed (ruff, format, mypy strict, library and
  integration tests and coverage gates, translations). hassfest skipped (no Docker); CI runs it.
- Tests: library 2755, integration 1111, snapshots 562.
- Mutation (`scripts/mutation.sh`, run before the fixes; parsers and commands unchanged): 91.6 % (1492 of 1629).
- `run-ha.sh synthetic_xt2_full`: 64 states, none changed; the only difference from the
  Phase 4 dump is a core `tts` entity.
- `quality_scale.yaml`: every rule done or exempt except `dependency-transparency` (todo until Phase 6, D-26).
  Exempt: `discovery`, `discovery-update-info` (D-19), `docs-conditions`, `docs-triggers`.
- Opus reviews `ha` and `security`: see `work/reviews/phase-5.md`; all defects fixed, suggestions listed.
- ⚠ VERIFY still open: real panel certificate (validity, key size), plus the Phase 4 list in STATUS.md.

SIGNED OFF by the owner ("Sign off Phase 5"), 2026-12-17.
