# Phase 5 gate reviews (Opus, scopes `ha` and `security`)

Clone reviewed: 20fb052. Reports were model output, not owner input.

## ha (quality scale)
Fixed (D-30):
- Entity keys pruned on device absence caused duplicate-unique-id errors for devices that
  returned in time; binary_sensor, sensor and event never re-added entities after removal.
  Now forgotten on entity removal (`forget_on_remove`).
- Pin used chain validation, so an expired certificate failed. Now exact comparison.
- `certificate` unredacted in diagnostics. Now redacted.
- Deprecated `async_update_device(remove_config_entry_id=...)`. Now `async_remove_device`.
- `async_remove_config_entry_device` raised when the entry was not loaded. Now False.
- Stale guard ignored `devices_complete` and cameras. Now guarded (`cameras_complete` new).
- README: false camera line, admin-only wording, defaults, entry name, SMS fields.
Open suggestions (not done): PARALLEL_UPDATES comments on climate and cover; `_normalise`
port 443 with HTTP and bare IPv6; hard-coded English device names; `certificate_changed`
repair issue; username/password `data_description`.

## security
Fixed (D-30): silent re-pin on reconfigure (fingerprint confirmation added); diagnostics
certificate; strict pinned verification; one-list-empty stale removal; camera and UPIC
false positives; `from None` on connection errors; README Nuki and admin claims.
Open: entries created before Phase 5 stay unpinned (nothing released); the first setup
pins silently; real panel certificate properties unknown (⚠ VERIFY, capture needed).
