# Device and entity mapping — ioBroker data points → Home Assistant

This is the target design for parity with ioBroker.lupusec, plus what Home Assistant can do
better. Each row is one entity. The `reviewer` agent with scope `parity` (`.claude/agents/reviewer.md`)
checks the implementation against this file. If a row is deliberately not implemented, it
moves to §8 with a reason.

Legend: **Cat** = entity category (`–` primary, `cfg` config, `diag` diagnostic).
**Def** = enabled by default (✓/✗). **Name** = `translation_key`; `None` means the entity
takes the device name (the main feature of the device). Units use HA constants.

All entities: `has_entity_name = True`; unique ID = `<entry_id>_<device_id>_<key>` (D-19: the panel has no UID).
Each Lupus device is one HA device with identifier `(DOMAIN, f"{entry_id}_{device_id}")`
and `via_device` = panel. Area 1 and area 2 are not devices.

**Device lifecycle.**
- New panel devices appear without a reload: each platform keeps a `known_ids` set and adds
  entities from a coordinator listener. Entities that need slow-form data are added after
  the first slow refresh that contains them.
- A device is stale only when it is absent from a *successful, complete* merged device list
  for 3 consecutive fast cycles. It is then removed with
  `async_update_device(..., remove_config_entry_id=entry.entry_id)`.
  `async_remove_config_entry_device` allows manual removal only for absent devices.
- ⚠ VERIFY in Phase 0 whether a re-learned device keeps its id.

**Pending state.** The library's `LupusPanel` owns pending state and the hold window (D-8).
Entities only read the effective state; the integration has no timers of its own.

## 1. Panel (one HA device, `identifiers = {(DOMAIN, panel_uid)}`)

| Source | Platform | Name | Device class / details | Cat | Def |
|---|---|---|---|---|---|
| `mode_pc_a1` + `alarm_ex` | alarm_control_panel | `area_1` | state map §1.1; `code_arm_required` from options | – | ✓ |
| `mode_pc_a2` + `alarm_ex` | alarm_control_panel | `area_2` | same; create only if area 2 is in use (⚠ VERIFY the signal) | – | ✓ |
| `dc_ex` | binary_sensor | `door_contacts` | `opening` (on = some contact open) | – | ✓ |
| `battery_ok` | binary_sensor | `backup_battery` | `battery` (on = low) | diag | ✓ |
| `ac_activation_ok` | binary_sensor | `mains_power` | `power` (on = present) | diag | ✓ |
| `tamper_ok` | binary_sensor | `tamper` | `tamper` | diag | ✓ |
| `interference_ok` | binary_sensor | `radio_interference` | `problem` | diag | ✓ |
| `sig_gsm_ok` | binary_sensor | `gsm_signal` | `problem` (on = no signal) | diag | ✗ |
| `rssi` | sensor | `signal_strength` | no unit, 0..9, `measurement` (GSM? ⚠ VERIFY, API ref §8.13) | diag | ✗ |
| `logsGet` rows | event | `panel_log` | `event_type` is the library's `LogCategory` (alarm, arm, disarm, tamper, contact, battery, power, other), classified from the row's `action` token first, then `msg`; data holds only `area`, `zone`, `message_key` (the action token; the raw message embeds device names). Only `{LOG_MSG_DEVICE_LB}`/`FAULT_DEV_LB` (battery) are confirmed by a capture; arm, disarm, tamper, power and contact tokens are ⚠ VERIFY. Dedup rules in §1.2 | diag | ✗ |
| SMS | action `send_sms` | – | fields: `config_entry_id`, `number` (digits and leading `+` only), `message`, `provider` (`sim`/`gateway`); registered in `async_setup`; admin-only; translated `ServiceValidationError` if the entry is not loaded; returns `{result}` | – | – |
| `reachable` (rssi > 0) | – | – | **not used** (D-27): panel availability follows request success only; the meaning of rssi 0 is unverified ⚠ VERIFY | – | – |

### 1.1 Alarm state mapping (default; remappable in the options flow)
| Lupus mode | HA state | Feature |
|---|---|---|
| 0 Disarm | `disarmed` | always |
| 1 Arm | `armed_away` | `ARM_AWAY` |
| 2 Home1 | `armed_home` | `ARM_HOME` |
| 3 Home2 | `armed_night` | `ARM_NIGHT` |
| 4 Home3 | `armed_custom_bypass` | `ARM_CUSTOM_BYPASS` |
| `alarm_ex == <area number>`, **in any mode** | `triggered` | – |

Fire, panic, water and other 24 h alarms must show as `triggered` even while the area is
disarmed. Test (mode 0–4) × (`alarm_ex` 0/1/2) × (area 1/2). Never reproduce ioBroker's
L:435 (`alarm_ex == 1` for both areas).

The options flow lets the user assign Home1/2/3 to any of `armed_home`, `armed_night`,
`armed_vacation`, `armed_custom_bypass`, or hide it. Validation: no HA state may be used twice.
While a write is unconfirmed, the entity shows the requested state (D-8) plus an attribute
`pending_mode` with the requested HA state; it reverts after the hold window if the panel never confirms. `arming` would wrongly suggest an exit delay. If the panel itself reports an
exit delay (⚠ VERIFY), map that to `arming`.
The panel has no code check over this API, so an **optional HA-side code**
(`code_format=NUMBER`) is stored in the options (D-7). Without a code, a repair issue
(warning, not fixable, ignorable, deleted once a code is set) tells the user that anyone
with HA access can disarm. Changing options reloads the entry.

### 1.2 Log events
Event types (fixed set, ⚠ VERIFY the category tokens): `alarm`, `arm`, `disarm`, `tamper`, `contact`, `battery`, `power`, `other`; a message maps by token (`TRIGGER`/`ALARM` → `alarm`, `DISARM` → `disarm`, `ARM` → `arm`, `DC_OPEN`/`DC_CLOSE` → `contact`, …), anything else → `other`. The panel device is named "Lupus <model>" (for example "Lupus XT2 Plus"; D-32), or "Lupus Electronics" for an entry without a model; alarm unique ids are `<entry_id>_area_<n>_alarm`. Arming without a code is refused by Home Assistant core (`code_arm_required`) when a code is stored; a wrong code raises `invalid_code`.
The library tracks the newest log row it has seen (timestamp + hash of the text). The first
poll after setup only sets this baseline and fires nothing. Rows older than the baseline
never fire. More than 10 new rows in one interval → debug log about the gap. Tests: a
restart replays nothing; 12 new rows in one cycle.

## 2. Common to every Lupus device (`type_all`)

| Source | Platform | Name | Details | Cat | Def |
|---|---|---|---|---|---|
| `reachable`/`rssi` | – | – | `available = reachable`. The fast coordinator logs once at INFO (device id only) when the device drops and once when it returns | – | – |
| `battery_ok` | binary_sensor | `battery` | `battery`; only for battery devices (field present) | diag | ✓ |
| `tamper_ok` | binary_sensor | `tamper` | `tamper` | diag | ✓ |
| `cond_ok` | binary_sensor | `condition` | `problem` | diag | ✗ |
| `rssi` | sensor | `signal_strength` | 0..9, `measurement` | diag | ✗ |
| `bypass` | switch | `bypass` | deactivate the device in the panel (security-relevant) | cfg | ✗ |
| `bypass_tamper` | switch | `bypass_tamper` | | cfg | ✗ |
| `area`, `zone`, `type` | – | – | device info and diagnostics only, no entities | – | – |
| `logmsg` / last log row | event | `activity` | per-device log events | diag | ✗ |
| `name` (RW) | – | – | read into the device name; never written (rename in HA) | – | – |
| `type_name` | – | – | device `model` | – | – |
| `send_notify` (RW string; types 4, 5, 7, 9, 11, 19, 20, 54, 58, 78, 93) | – | – | not ported in v1 (§8) | – | – |

## 3. Detectors (read-only)

| Type | Device | Primary entity (name `None`) | Device class | Extra |
|---|---|---|---|---|
| 4 | Door/window contact | binary_sensor from `status_ex` | `door` (user can switch to window) | `alarm` binary_sensor (`safety`) from `alarm_status_ex`; config: `schar_latch_rpt` switch ✗ |
| 5 | Water | binary_sensor `alarm_status_ex` | `moisture` | |
| 7 | Panic button | binary_sensor | `safety` | config select `sresp_emergency` ✗ |
| 9 | Motion | binary_sensor | `motion` | ⚠ VERIFY: does it report while disarmed? Document if not |
| 11 | Smoke/heat | binary_sensor | `smoke` | |
| 12 | Gas | binary_sensor | `gas` | ioBroker: `type_unknown` |
| 13 | CO | binary_sensor | `carbon_monoxide` | |
| 58 | Heat | binary_sensor | `heat` | |
| 14 | Smoke/heat detector (V2?) | binary_sensor | `smoke` or `heat` ⚠ VERIFY: ioBroker names it "Hitzemelder" but uses `type_unknown`; its README says "Smoke detector V2" | |
| 19, 39 | Glass break | binary_sensor | `safety` | translation_key `glass_break` |
| 21 | "Med. Alarmmelder" (D) vs. "Siren inside" (ioBroker README) | binary_sensor | `safety` | ⚠ VERIFY; ioBroker gives it only generic data points |
| 22, 45 | Indoor siren / status indicator | binary_sensor | `safety` | diag |
| 23, 46 | Siren | binary_sensor | `safety` | diag. ioBroker README's "Siren outside (Type 48)" is a typo for 46 (D:177) |
| 26 | Repeater | binary_sensor `alarm` | `safety` (diag) | |
| 93 | Shock | binary_sensor | `vibration` | |
| 17, 37 | Keypad (outdoor) | – | – | config selects `sresp_button_123/456/789` (+ `_1.._4` for type 17) ✗ |
| 81 | Smart switch | binary_sensor `alarm` | `safety` | config selects `sresp_button_1..4` ✗ |

Every detector with `alarm_status` also gets a diagnostic enum sensor `alarm_reason` (✗)
with the raw reason (for example `CO`). ⚠ VERIFY the value set from fixtures.

The `sresp_*` fields become translated `SelectEntity`s with stable option keys (`doorbell`,
`burglar`, `smoke`, … `scene_16`). **The option sets differ per field:** `sresp_button_123`
and `sresp_emergency` include 3 `doorbell`; `456`/`789` have neither 3 nor 0;
`sresp_button_1..4` have 0 `no_answer` instead of `doorbell`.

## 4. Climate and measuring devices

| Type | Device | Entities |
|---|---|---|
| 20 | Temperature sensor | sensor `temperature` (°C) |
| 54 | Room sensor / Netatmo | sensors, created only when the token is present: `temperature`, `humidity`, `wind_direction` (°), `wind_speed`, `wind_gust` (km/h), `atmospheric_pressure` (mbar), `sound_pressure` (dB), `carbon_dioxide` (ppm) |
| 78 | Light sensor | sensor `light_level` (no unit until §8.6 of the API reference is resolved; `illuminance` only if it is lux), `temperature`, `humidity` |
| 79 | Radiator thermostat | **climate** (name `None`): `current_temperature`, `target_temperature` (step 0.5, panel range ⚠ VERIFY), `hvac_modes` [`heat`, `off`], `preset_modes` [`schedule`, `manual`]; sensor `valve_position` (%); number `temperature_offset` (−2.5..2.5, step 0.5, cfg) |
| 50 | Electric meter | sensor `power` (W, `measurement`), sensor `energy` (kWh, `total_increasing`), number `impulses_per_kwh` (cfg) |

## 5. Actuators

| Type | Device | Primary entity | Extras |
|---|---|---|---|
| 24 | Power switch, relay 1/2-channel | **switch** (`outlet`) | number `auto_off` (min, 0..180, cfg, restores its value) used as `pd` on the next switch-on; action `turn_on_for` (duration); select `switch_mode` (`switch`/`push_button` from `always_off`, cfg ✗; read from `always_off` in the edit form); power/energy: see §8 |
| 48 | Power switch meter | **switch** (`outlet`) | as 24, plus sensor `power` (W) and sensor `energy` (kWh, `total_increasing`) |
| 53 | Power switch | **switch** (`outlet`) | as 24 |
| 66 | Dimmer / light switch V2 / in-wall relay V3 | **light**: `brightness` if `level` is reported, else `ColorMode.ONOFF` (⚠ VERIFY per firmware) | `auto_off` number; power/energy if present |
| 74 | Hue | **light**: `HS` + `COLOR_TEMP` (kelvin 2200–6500, formula per API reference §5), brightness via `level`; `color_mode` from `hue_cmode` (0 → hs, 2 → color_temp) | |
| 76 | Shutter relay | **cover** (`shutter`; ⚠ VERIFY on hardware that level 100 means fully open: the integration assumes it): open/close/stop/set_position (`level`). No tilt API is known | switch `slat_turning` (`shutter_turn`, cfg ✗); numbers `open_time`, `close_time` (s, 0..240), `slat_turn_time` (ms), all cfg ✗ |
| 57 | Nuki | **lock**: locked/unlocked/open; `open` supported; retries as in the API reference §6; `status` text as diag sensor ✗ | optional door contact link (options flow) |
| 52 | IR controller (UPIC) | **button** per learned mode (`appliance_<a>.mode_name_<n>`; name from the panel label, so `_attr_name` from data, not a translation) | button `query_leds` (diag ✗) |

Command entities read the library's effective state (pending + hold window, D-8).
`PARALLEL_UPDATES` is 1 for switch, number, button and lock. It is 0 for light, cover and
climate: their commands are debounced in the library, and a semaphore held during the
flush would serialise the calls and defeat the debounce. The library keeps one request in
flight (rule 7). A debounced pending request (level, colour, colour temperature, setpoint)
ends early when the panel reports the requested value (API reference §7).

Implementation notes (Phase 4):
- The climate entity's unique key is `thermostat`; presets are `schedule` and `manual`;
  range 5–30 °C step 0.5 ⚠ VERIFY on hardware; `hvac_action` comes from `valve_pct`; the
  `valve_position` sensor and the `temperature_offset` number belong to type 79.
- `bypass`, `bypass_tamper` and `slat_turning` are values of the device list row, which wins
  over the settings form; they change in the entity at the next fast poll after a write.
  `latch_report` (`schar_latch_rpt`) is exposed on type 4 only and comes from the form.
- `hue_cmode` (colour mode) ⚠ VERIFY.
- IR diagnostics keep only the mode numbers, not their labels (the owner's own words).

## 6. Cameras

`ipcamGet` → one **camera** entity per configured slot (`cam1..9`). The camera is its own
HA device with `via_device` = panel. Images go through `/action/passthru` (API ref §3),
proxied by HA (`async_camera_image`, `handle_async_mjpeg_stream`), with no extra port. This
replaces ioBroker's own web server on port 7000.
- Camera requests **bypass the poll/command lock** and use a separate connection.
- Still images: one frame cut from the stream, cached for at least 10 s.
- MJPEG streaming is opt-in (camera entity disabled by default), with at most one
  concurrent stream per panel.
- If Phase 0 shows the panel cannot handle a second connection while polling, ship stills
  only.
- Test: a fast poll completes while a stream is open (FakePanel).

## 7. Unknown types and gaps

- An unknown type creates the device with the common entities plus a diagnostic `raw_status`
  sensor (✗). It also opens a **repair issue** ("Unsupported Lupus device type X — please
  open an issue and attach diagnostics"), deduplicated per type.
- Types that ioBroker maps to `type_unknown` (0, 2, 3, 6, 12, 14, 16, 21, 27, 31, 33, 61, 67,
  73, 75) get the generic treatment, unless §3 gives a provisional mapping marked ⚠ VERIFY.

## 8. Deliberately not ported

| ioBroker feature | Reason |
|---|---|
| `apple_home_a1/a2` | HomeKit Bridge maps `alarm_control_panel` natively |
| Built-in webcam HTTP server (port 7000) | Replaced by HA's camera proxy |
| `sendTo('sendDoor'/'sendNuki')` | Admin-UI helpers; replaced by selectors in the options flow |
| User-configurable poll time, `option_pollfaster` | HA rule: polling is not user-configurable. Tiered polling instead |
| Writing the device `name` back to the panel | Renaming happens in HA; avoids accidental panel changes |
| Power/energy sensors on types 24, 53 and 66 | ioBroker parses `PSM_POWER` tokens for them, but no capture or fixture shows these tokens on those types; only 48 and 50 are implemented (decision in D-28). Revisit with a capture |
| Nuki `status` diagnostic sensor and door-contact link (`open` when unlocked and the door is open) | No Nuki capture exists (⚠ VERIFY the `nuki` field and its tokens); deferred until the owner has a Nuki to capture |
| `send_notify` (free-text push-notification setting) | Panel-side notification config with no known value set; candidate for v1.x as a text entity |
