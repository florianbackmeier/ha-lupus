# Phase 1 reviews (Opus, clean clone at 831ea3d)

## Security
| Finding | Verdict |
|---|---|
| `int()` on unbounded digit runs raises `ValueError` | Fixed: bounded, anchored digit patterns; tests in `test_security_gates.py` |
| `_RSSI` regex quadratic (`[^}]+` matches `{`) | Fixed: `[^{}]+`; 50 000 repeats run in under 0.5 s |
| Slow cycle ignores `LupusOverloadError` | Fixed (D-23): the cycle aborts and propagates, partial state is kept |
| `Camera.url` leaks through syrupy and `asdict` | Accepted: the url stays out of `repr`; a gate now scans every snapshot with `find_leaks`; diagnostics must redact `Camera.url` (Phase 3) |
| `Retry-After` of `1e308` accepted | Fixed: capped at 300 s |
| Response body unbounded | Fixed: 8 MiB cap |
| `float()` gives `inf` on long digit runs | Fixed: non-finite values return None |
| 401 replay applies to every method, including Phase 2 commands | Open, ⚠ VERIFY: decide in Phase 2 whether command POSTs replay after a token renewal (STATUS.md) |
| `parse_system_info` returns raw `sysform` (phones, mail, SMTP?) | Open: callers (diagnostics) must redact; add a test in Phase 3 |

## Parity (11 rules sampled against ioBroker and fixtures)
9 matched at once, 2 mismatched and are fixed:
- M1: a PSS-token `is_on` overrode senrows `status_ex`. Fixed in `merge.py`; tests added.
- M2: merge key order `sid || id` vs ioBroker `id || sid`. Fixed, docs aligned.
Also: log row choice deviates deliberately (D-21, newest row wins).
Gaps (parsers exist but are not wired into models): moved to Phase 4 per type slice (D-22).
