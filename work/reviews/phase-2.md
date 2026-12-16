# Phase 2 reviews

Reviewers: Opus `reviewer` (security, parity) on commit b36bebd. Earlier Opus security
review of the write path (a87ff5c) led to b36bebd (D-25). Every finding below was
checked by the orchestrator before it was fixed.

## Security (gate review)
| Finding | Verdict | Resolution |
|---|---|---|
| Concurrent `async_set_device_config` overwrites a change (stale ssform) | valid, reproduced | per-device lock, 8c4d19a |
| Writes queued behind the client lock are sent after `async_shutdown()` | valid, reproduced | every write is a cancellable task, 8c4d19a |
| `async_send_sms` sends any non-`SIM` provider through the gateway | valid | `SmsProvider(provider)`, 8c4d19a |
| Surrogates, private use and separators pass text validation | valid | wider category set, 8c4d19a |
| D-25 silent about admin gating for bypass/sresp | valid | added to D-25 |
| Plain `ValueError`/`TypeError` from validation | accepted | Phase 3 maps them to translated errors |
| `LoggedRequest` repr shows auth headers | valid | `repr=False`, 8c4d19a |
Verified fixed from the first review: OPEN once, per-device lock, shutdown, repr, ASCII digits, Cf, overflow.

## Parity
15 of 16 §6 rows match ioBroker. Mismatch fixed: Hue hue/saturation/colour temperature now
floor (T:292, T:318, T:348), with literal expected requests in the tests (8c4d19a).
Left open (STATUS.md): auto-off cap 180 min vs 24 h, Hue auto-off, setpoint range,
`turn_time` unit `ms`, config field order.
