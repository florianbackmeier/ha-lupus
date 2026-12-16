# Phase 0 gate report

- Date: 2026-12-16
- Gate commit: `9b4c5fa` (clean clone of `origin/claude/hopeful-noether-94gram`)
- Verdict: **PENDING OWNER** (event-time finding accepted by the owner) (all automated criteria pass; owner items below)

## Exit criteria
| Criterion | Result | Evidence |
|---|---|---|
| `scripts/check-all.sh` exits 0 on both packages | PASS | clean clone: library 704 tests, 99 % line+branch (gate 98 %); integration 23 tests, every module 100 % (gate > 95 %, `config_flow.py` 100 %); ruff, mypy strict clean. hassfest skipped locally (no Docker daemon), see CI |
| CI green on GitHub incl. hassfest and HACS action | PENDING OWNER | run 49904796288 on the branch: library, integration, HA 2026.11.0, HA stable, HA beta, **hassfest: success**; **hacs: failure** because the repository is private ("the HACS action can only validate public repositories"). Not a code problem; needs the repo to be public with description and topics |
| Transport tests pass; fixtures for every endpoint the panel answers; redaction test passes | PASS | `XT2_0.0.3.5L/` holds every captured endpoint (9 list endpoints, 23 `deviceEditGet`, 2 probes, `meta.json`); the fixture gate (`find_leaks == []` and `redact(text) == text`) runs over all three fixture folders |
| Harness spike test passes in CI | PASS | `tests/test_init.py::test_setup_and_unload` in the integration and matrix jobs; method documented in testing-strategy §3 |
| API reference §8 resolved or deferred with a reason | PASS | `docs/lupusec-api-reference.md` §8 table and §9; D-18, D-19 |
| Owner answered every open question that is due | PASS | Q1 (capture), Q2, Q3, Q7 answered; Q4–Q6 are due before Phase 1 ends |

Sampled judgement items (5): the 704-test count and coverage were read from the clean clone's
log; the `status_ex`/PSS token consistency of all 9 power devices was checked against the
fixtures; `probe_*` equals `panelCondGet` byte for byte (token not enforced for reads); the
latency medians in §9.4 were recomputed from `meta.json`; the CI job results were read through
the GitHub API.

## Findings (Opus `security` review of the clone)
- **Capture safe for a public repository: yes.** No names, addresses, phone numbers, e-mail,
  hosts, IP, MAC, radio addresses, serials, tokens, SMS or camera data remain.
- PROBLEM (low, owner decision): event times are shifted, but the gaps are kept, `meta.json`
  has the real `capture_date` and the commit time is public. Together they let a reader place
  about four weeks of events in real time (times of day of smoke detector events, one
  door-contact alarm that implies the home was empty). Options: coarsen `capture_date` to the
  month and keep only the newest 3–5 rows of `recordListGet.txt` and `logsGet.txt`; optionally
  round gaps to whole hours. Claude did not change the owner's capture inside the gate.
- SUGGESTION: Zigbee redaction only knows `ZM:` + 16 hex digits (`ZB:` or bare EUI-64 would
  pass); make the prefix `Z[A-Z]:` and treat 16-hex values under `id2`/`addr`/`eui` as serials.
- SUGGESTION: a wrong password costs two `tokenGet` attempts; lockout behaviour unknown.
  Retry only when a token had worked before, if the panel turns out to lock accounts.
- SUGGESTION: the panel only does RSA key exchange (no forward secrecy); note it in the docs.
- SUGGESTION (owner, GitHub): limit the `pypi` and `release` environments to tags `lupus-v*` and
  `v*` in addition to required reviewers.
- Still open, as planned: 401 with a cached token → drop token and retry once (Phase 1);
  TLS default and pinning, HTTP warning, duplicate check, logout after probe, password
  selector (Phase 3); `testing/__main__.py` accepts any `--host` (later); GitHub tag rulesets.
- Fixed and holding from the first review: redaction gaps, capture hardening, `logout()` without
  a token, pinned actions, trusted publishing.

## Owner actions
1. Make `florianbackmeier/ha-lupus` public; enable issues; set description and topics; rerun CI
   (the `hacs` job must pass).
2. ~~Decide on the event-time finding~~ Owner decision 2026-12-16: **keep the capture unchanged** (risk accepted; recommendation was to trim `recordListGet`/`logsGet` and coarsen `capture_date`).
3. Protect tags `v*`, `lupus-v*`; create environments `release` and `pypi` with required
   reviewers and tag deployment rules.
4. Sign off Phase 0.
