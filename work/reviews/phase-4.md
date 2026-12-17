# Phase 4 reviews (Opus: ha, security, parity)

Run on a clean clone of 38660f9. Every finding was checked against the code; the fixes are in
24ca0d0, decisions in `docs/decisions.md` D-28 and D-29. The fixes were **not** re-reviewed by a
second Opus pass.

## security (1 critical, 4 problems, 4 suggestions)
| Finding | Verdict | Resolution |
|---|---|---|
| Setting switches, response and mode selects, device numbers had no admin check (D-25) | confirmed, critical | `async_require_admin`; tests with admin, non-admin and no-user contexts |
| Lock unlock and open needed no code although an alarm code is stored | confirmed | `code_format` plus shared check and lockout; D-29 |
| Camera stream not closed when the HA client leaves | confirmed | `aclosing`; test that the slot is free again |
| Stills not limited across slots | confirmed | one still at a time |
| Camera URL path or query could add parameters | confirmed (low risk) | `& = ? #` refused in the path, `cam`/`cmd` refused in the query |
| aiohttp error kept as `__cause__` (may carry the URL) | confirmed | `from None` |
| Log `action` unredacted in diagnostics | confirmed | only `{TEMPLATE}` tokens kept |
| Restored auto-off outside 0..180 | confirmed | clamped |
| Builder `ValueError` not mapped to a translated error | open | not changed; library wrapping is a Phase 5 item |

## ha (1 critical, 8 problems, suggestions)
| Finding | Verdict | Resolution |
|---|---|---|
| Admin-only missing (same as security) | confirmed | fixed |
| Vanished device raised `KeyError` in light capabilities and IR button name | confirmed | guarded; test over every platform |
| `turn_on_for` registered for every switch | confirmed | limited to the outlet device class; test |
| Camera: STREAM feature without `stream_source`, 200 headers before the one-stream check | confirmed | feature dropped; first frame read before `prepare()` |
| Auto-off kept after its number was removed | confirmed | cleared on removal |
| Diagnostics `pending` showed raw device ids | confirmed | placeholders |
| Climate snapshot differs on HA 2026.11 | confirmed | snapshot excludes `temperature_unit` |
| Wind direction averaged as a plain measurement | confirmed | `WIND_DIRECTION` with `MEASUREMENT_ANGLE` |
| `build()` made entities for every device on each update | confirmed | factories, only new keys are built |
| Shutter times filled in by the integration (rule 5) | open | suggestion; the library could offer a single-field setter |
| Untranslated fallback names (`Mode n`, `Camera n`), no service icon, brightness turn-on ignores auto-off | open | suggestions, not done |

## parity (30 of 34 rows ok, 2 mismatches, 2 partly, 1 header item)
| Finding | Verdict | Resolution |
|---|---|---|
| `sresp_*` selects on every device type (184 entities on the real capture) | confirmed | only types 7, 17, 37, 81 |
| `raw_status` enabled by default, mapping §7 says disabled | confirmed | disabled; test corrected |
| `alarm_reason` is a text sensor, mapping says enum | open | no fixture gives the value set; stays text (⚠ VERIFY) |
| Camera "separate connection" is a pooled second connection of the same session | accepted | no lock and no token; real behaviour is ⚠ VERIFY (API ref §8 item 12) |
| `async_remove_config_entry_device` | open | deferred to Phase 5 |
| ioBroker `always_off` on type 66, `status` text of type 4 | open | no home yet; candidates for Phase 5 |
| TLS pinning (`aiohttp.Fingerprint`) | open | deferred to Phase 5 |
| STATUS and mapping text stale | confirmed | updated |
