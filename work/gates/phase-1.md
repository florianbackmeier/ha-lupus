# Phase 1 gate — Library: read path

Verdict: **PENDING OWNER** (all exit criteria pass; sign-off needed before Phase 2).

## Exit criteria
| Criterion | Result |
|---|---|
| Coverage ≥ 98 % line + branch | pass, 99.5 % (library), integration modules unchanged |
| mypy strict clean | pass (library and integration) |
| Every fixture has a contract snapshot | pass: `XT2_0.0.3.5L`, `synthetic_xt2_full`, `synthetic_xt2` (`test_fixture_contract.py`) |
| ≥ 5 parsing rules sampled against ioBroker and fixtures | pass: 11 sampled, 2 mismatches found and fixed (`work/reviews/phase-1.md`) |

## Slices
1 transport (401 retry on a cached token, `LupusOverloadError`, `Retry-After` cap, body cap),
2+3 models and parsers, 4 device merge and `LogTracker`, 5 `LupusPanel`, 6 FakePanel
fault injection. Decisions D-21 to D-23.

## Checks
Clean clone: `scripts/check-all.sh` passes (hassfest needs Docker, runs in CI). Reviews:
Opus `security` and `parity` (see `work/reviews/phase-1.md`).
CI: the hacs job still fails while the repo is private (owner action from Phase 0).

## Owner actions
- Read this report and sign off Phase 1.
- Phase 0 items still open: public repo, protected tags, environments.

## Not verified on hardware (⚠ VERIFY, see STATUS.md)
Panel overload status (429/503 assumed), out-of-range arm mode, colour temperature formula,
meter/shutter/thermostat form names, token behaviour on writes.
