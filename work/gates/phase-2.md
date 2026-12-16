# Phase 2 gate: library write path

Date: 2026-12-16. Clean clone `/tmp/gate-phase-2b-*` at commit 8c4d19a.

| Criterion | Result |
|---|---|
| `scripts/check-all.sh --lib` (ruff, format, mypy strict, tests, coverage) | pass: 2371 tests, 99 % coverage (gate 98 %) |
| Every §6 row has a test asserting the exact request | pass (parity review) |
| Pending-state tests use time control | pass |
| `scripts/mutation.sh` ≥ 90 % on parsers and commands | pass, thin: 1181 of 1310 = 90.2 % |
| Opus security review, findings verified and fixed | pass (`work/reviews/phase-2.md`) |
| Opus parity review, findings verified and fixed | pass, minor items listed in STATUS.md |
| CI on 8c4d19a | library, integration, HA matrix, hassfest green; `hacs` fails only because the repo is private |
| Hardware tests | none (D-18); all write requests are ⚠ VERIFY |
| `0.1.0a1` installs from PyPI | **open, owner action** |

**Verdict: PENDING OWNER.** Owner: release `0.1.0a1` (TestPyPI, then PyPI), make the repo
public, protect tags, create the `release` and `pypi` environments.
