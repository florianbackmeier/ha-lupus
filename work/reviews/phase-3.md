# Phase 3 reviews (Opus: ha, security, parity)

Run on a clean clone of c2d3e7b. Every finding was checked against the code; resolutions are in
commit 0c6666e and later, decisions in `docs/decisions.md` D-27. The fixes were **not** re-reviewed
by a second Opus pass (see the gate report).

## ha (1 critical, 7 problems, suggestions)
| Finding | Verdict | Resolution |
|---|---|---|
| Slow coordinator stops when no entity listens (event entity disabled by default) | confirmed, critical | entry-level listener; test advances 60 s with the entity disabled |
| `log-when-unavailable` logs WARNING, duplicates HA | confirmed | INFO, fast coordinator only |
| No `CONFIG_SCHEMA` | confirmed | `config_entry_only_config_schema` |
| Update listener plus reauth/reconfigure reload twice | confirmed | `OptionsFlowWithReload`, listener removed; tests count reloads |
| `unique-config-entry` by host string only | confirmed | `_async_abort_entries_match`, host normalisation, device-id overlap |
| Device-id fingerprint never refreshed; empty set accepts any panel | confirmed | refreshed after polls; empty-set rule recorded (D-27) |
| No logout after failed setup or probe | confirmed | shutdown and logout on failure and in the probe `finally` |
| Options save deletes the stored code | confirmed | kept unless `remove_code` |
| Suggestions: SMS state on removal, icons override state icons, password prefill, duplicate logos | confirmed | fixed |
| Suggestions not done | – | `ATTR_CONFIG_ENTRY_ID` constant (same string value); double `unique_id` assignment; Gold rules still `todo` |

## security (no critical, 7 problems)
| Finding | Verdict | Resolution |
|---|---|---|
| TLS defaults: `ssl` off, no pinning | confirmed | `ssl` defaults on; pinning needs library support, moved to Phase 4 (D-27) |
| Password sent back in reconfigure form | confirmed | not suggested, password selector, empty keeps stored |
| Diagnostics redaction by key substring only | confirmed | library redactor on all strings, `dev-N` ids, key list extended; tests plant ZM address, e-mail, phone, IPv4 |
| PBKDF2 on the loop, no throttle | confirmed | executor plus lockout (30 s doubling to 15 min) |
| Options save drops the code | confirmed | see above |
| Probe client leaks session, can overlap a live entry | partly | logout added; probing through the live client is not done (reconfigure of a loaded entry may overlap one poll) ⚠ open |
| Failed first refresh leaks session | confirmed | fixed |
| Suggestions | – | host parsing done; SMS limiter persistence deferred (Phase 4); event `message` dropped |

## parity (24 of 65 rows ok before the round)
Fixed in Phase 3: detectors 14, 19/39, 21, 22/45, 23/46, 26, 81 alarm; tests for 12/13/58 and the
real capture; log categories classified in the library; typed `Device.active`/`version`; keypad and
siren names (17 and 37, 22 and 45); per-device reachability log; signal sensor only with a signal.
Decided: hidden mode shows its slot default; panel `reachable` not used (rssi meaning unverified).
Deferred to Phase 4 (PLAN item 0): §4 read-only sensors (20, 54, 78, meter), §7 unknown types,
`activity` events, `alarm_reason`, pinning. Phase 4 rows as planned: actuators, climate, cameras, Nuki, selects.
