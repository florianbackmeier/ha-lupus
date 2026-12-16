# Lupusec panel web API — reference

Lupus Electronics publishes no API documentation. This reference is reverse-engineered from
**ioBroker.lupusec v2.0.8+** (MIT, © Thorsten Stueben), commit `3f0a48c` (2026-12-04),
https://github.com/schmupu/ioBroker.lupusec. Line numbers point into that commit
(`L:` = `src/lib/lupusec.ts`, `D:` = `src/lib/datapoints.ts`, `T:` = `src/lib/tools.ts`,
`W:` = `src/lib/webcam.ts`).

Every statement here is **"what ioBroker does"**, not "what the panel guarantees".
Items marked **⚠ VERIFY** must be confirmed against fixtures captured from a real panel
(Phase 0) before code depends on them. When a capture contradicts this file, the capture
wins: update this file in the same change.

## 1. Supported panels

| Panel | ioBroker | Notes |
|---|---|---|
| XT1 (without Plus) | ✗ | Not supported by ioBroker (README). According to lupupy it uses a different API (`sensorListGet`, `pssStatusGet`). Out of scope. |
| XT1 Plus, XT2, XT2 Plus, XT3 | ✓ | Target. |
| XT4 | not listed | Same detector families as XT1+/XT2+/XT3. ⚠ VERIFY whether the API is the same. |

## 2. Transport and authentication (L:68-76, L:491-602)

- Base URL: `http://<host>` or `https://<host>`. The host may include a port. The panel uses
  a self-signed certificate, and ioBroker sets `rejectUnauthorized: false`.
- **TLS ciphers** (observed on one panel, 2026-12-16): TLS 1.2 with `AES128-GCM-SHA256`,
  i.e. static RSA key exchange and no forward secrecy. Python's default SSL context does
  not offer it, so the library adds it. ⚠ VERIFY on other models and firmware.
- Every request sends `Authorization: Basic base64(user:password)`.
- Every request sends `Content-Type: application/x-www-form-urlencoded; charset=UTF-8`.
- `GET /action/tokenGet` → `{"result":1,"message":"<token>"}`. ioBroker renews the token
  every **60 s** and sends it as the **`X-Token`** header on every other GET/POST.
  ⚠ VERIFY the token lifetime and what an expired token returns (probably 401).
- ⚠ VERIFY: one panel rejected a `tokenGet` with correct credentials (401) and accepted the
  same request the second time (observed 2026-12-16, cause unknown). The library repeats a
  rejected `tokenGet` once.
- POST bodies are `application/x-www-form-urlencoded` (`querystring.stringify`).
- Redirects are disabled (`maxRedirects: 0`). A 30x usually means a wrong scheme or a login page.
- Timeout: 15 s.
- **Concurrency:** ioBroker uses keep-alive agents with **`maxSockets: 1`**, so all requests
  to the panel are serialized over one connection. The panel CPU is weak: keep this
  behaviour for polls and commands (one connection, one request at a time). Camera
  streams are the exception (below).
- **Response cleanup (T:112-135):** responses are text. Before `JSON.parse`, ioBroker removes
  `\r`, `\n`, `\f` and replaces `\t` with a space. Panels emit raw control characters inside
  JSON strings, so a strict parser fails without this. If parsing still fails, the raw text
  is returned.
- `GET /action/logout` exists. ioBroker defines `logoutPost()` but **never calls it**, so
  whether to log out on unload is our own decision.
- **Availability:** ioBroker probes `host:port` over TCP every 10 s and polls only while the
  probe succeeds (`main.ts:212-238`). It also re-resolves the hostname via DNS before every
  request (T:79-87).
- **Cameras use a separate connection.** `passthru` requests use their own HTTPS agent
  without `maxSockets: 1` and send only Basic auth, no `X-Token` (W:182-210). An MJPEG
  stream is long-lived, so it must **never** share the poll/command lock.

## 3. Endpoints

| Endpoint | Method | Payload | Used for | ioBroker |
|---|---|---|---|---|
| `/action/tokenGet` | GET | – | CSRF token | L:491 |
| `/action/logout` | GET | – | Logout (defined, never called) | L:1086 |
| `/action/panelCondGet` | GET | – | Panel status, modes for areas 1 and 2 | L:1110 |
| `/action/panelCondPost` | POST | `area=1\|2&mode=0..4` | Set the arm mode | L:2142-2155 |
| `/action/deviceListGet` | GET | – | All detectors and actuators (`senrows`) | L:1374 |
| `/action/deviceListPSSGet` | GET | – | Power switches, relays, meters (`pssrows`) | L:1374 |
| `/action/deviceListUPICGet` | GET | – | IR remote controllers (`upicrows`) | L:1374 |
| `/action/deviceGet` | – | – | Defined in ioBroker but unused | L:16 |
| `/action/deviceEditGet` | POST | `id=<dev>` | Device config form (`forms.ssform`) | L:977, L:1281 |
| `/action/deviceEditPost` | POST | full `ssform` + changed keys | Change device config | L:913-947 |
| `/action/deviceEditThermoGet` | POST | `id` | Thermostat form (`forms.thermoform`) | L:985 |
| `/action/deviceEditThermoPost` | POST | `id&act=…` | Thermostat writes | L:1995-2025 |
| `/action/deviceEditShutterGet` | POST | `id` | Shutter form (`forms.shutterform`) | L:1001 |
| `/action/deviceEditShutterPost` | POST | `id&on_time&off_time&turn_time` | Shutter timings | L:1963-1994 |
| `/action/deviceEditMeterGet` | POST | `id` | Meter form (`forms.meterform`) | L:993 |
| `/action/deviceEditMeterPost` | POST | `id&factor` | Impulses per kWh | L:1888 |
| `/action/haExecutePost` | POST | `exec=<query string>` | Switch, shutter, Hue commands | L:895, see §6 |
| `/action/deviceSwitchDimmerPost` | POST | `id&level` | Dimmer or shutter level | L:1939 |
| `/action/deviceSwitchPSSPost` | POST | ? | Defined, but no call site found | L:959 |
| `/action/deviceHueColorControl` | POST | ? | Defined, but no call site found | L:1077 |
| `/action/deviceDoUPICPost` | POST | `id&mode=<n>` or `id&led=query` | Send an IR command | L:1894-1906 |
| `/action/nukiCmd` | POST | `id&action=1\|2\|3` | Nuki unlock/lock/open | L:1907-1938 |
| `/action/nukiGet` | GET | – | Nuki bridge config (`forms.nukiform.url1`) | L:1093 |
| `/action/ipcamGet` | GET | – | Camera config (`forms.ipcamform`) | L:1139 |
| `/action/passthru` | GET | `?cam=<n>&cmd=<camera URL path without leading />` + the camera URL's own query appended unencoded as extra `&k=v` | Proxied MJPEG stream. ioBroker's "image" is the first JPEG frame cut from the stream | W:176-215 |
| `/action/logsGet` | POST | `max_count=10` | Recent log rows (`logrows`) | L:1224 |
| `/action/recordListGet` | – | – | History. Unused by ioBroker (lupupy uses it on XT2 to detect a triggered alarm, not verified here) | L:43 |
| `/action/sendSMSPost` | POST | `phone&smstext` | SMS via the panel's SIM | L:1052 |
| `/action/smsgwTestPost` | POST | `to&message` | SMS via the configured SMS gateway | L:1068 |
| `/action/systemGet` | – | – | Defined, unused. ⚠ VERIFY: likely firmware or model info, useful for device info | L:40 |

Response envelope: write endpoints answer `{"result":1,...}` on success. ioBroker checks
`result === 1` only for Nuki. ⚠ VERIFY the failure shape (`result:0` plus `message`?).

## 4. Read model

### 4.1 Panel status — `panelCondGet` (L:1110-1129)
- `updates` → panel-wide status keys (see §4.4).
- `forms.pcondform1` and `forms.pcondform2` → per-area keys. ioBroker flattens them as
  `<key>_pc_a1` and `<key>_pc_a2`. The key it uses is **`mode`** → `mode_pc_a1` and `mode_pc_a2`.
- Mode values: `0 Disarm, 1 Arm, 2 Home1, 3 Home2, 4 Home3` (D:2790+).
- `alarm_ex`: `0` no alarm, `1` alarm in area 1, `2` alarm in area 2 (datapoint text, D:2875+).
  ⚠ VERIFY the value when both areas alarm, and whether 24 h alarms (fire, panic, water)
  set it while disarmed. **Do not copy** ioBroker's Apple-Home mapping (L:435), which
  treats `alarm_ex == 1` as triggered for both areas and so never triggers area 2.

### 4.2 Devices — merged from three lists (L:1374-1430)
Rows from `deviceListGet.senrows`, `deviceListPSSGet.pssrows` and
`deviceListUPICGet.upicrows` are merged **by `id || sid`**, with later lists overriding
earlier ones. The type is `type || stype`, the name is `name || sname`.

On **every** device poll cycle, in parallel with the lists (L:1166-1222), ioBroker also merges, per device:
- the `deviceEditGet` form (`ssform`) for types **4, 7, 17, 37, 46, 50, 54, 76, 79, 81**
- the `deviceEditMeterGet` form for type **50**
- the `deviceEditShutterGet` form for type **76**
- the `deviceEditThermoGet` form for type **79** (L:1272-1372)

It also merges one `logsGet` row per device. The log row's `source` contains
`{WEB_MSG_DEVICE_AREA_ZONE}\t<area>\t<zone>`, which maps to the device with that area and zone
(L:1224-1270). Because of a typo (`logtime` vs `log_time`, L:1245) the **last row in
`logrows` order** wins, whatever its time. `logmsg` comes from the row's `msg` field (L:648).

**Merge precedence on key collisions (L:1192-1197):** device-list values win over
ssform/thermo/shutter/meter form values, which win over log-row values.

### 4.3 Common device fields (`type_all`, D:2556+)
`name`, `area` (1|2), `zone` (0..500), `tamper_ok`, `cond_ok`, `battery_ok` (0/1, 1 = OK),
`rssi`, `reachable`, `type`, `type_name` (derived from the type table, L:631-633),
`bypass` (0/1, RW), `bypass_tamper` (0/1, RW), `logmsg`.

### 4.4 Panel fields (`status`)
`mode_pc_a1`, `mode_pc_a2`, `alarm_ex`, `dc_ex` (0 = some door contact open, 1 = all closed),
`battery_ok` (backup battery), `tamper_ok`, `interference_ok` (radio jamming),
`ac_activation_ok` (mains power), `rssi` (0..9), `reachable` (derived: rssi > 0),
`sig_gsm_ok`.

## 5. Parsing rules (L:604-853)

Values are embedded in the `status` string as `{WEB_MSG_*}` tokens followed by whitespace
or a tab and a value. Parse each token independently; tokens appear in any order.

| Field | Rule | Types |
|---|---|---|
| `rssi` | `{WEB_MSG_(.+)}(.*)` → number of group 2, else 0 | all |
| `reachable` | derived from `rssi` > 0 | all |
| `status` (text) | `{WEB_MSG_(DC\|DL)_(.+)}` → group 2 (e.g. `OPEN`, `CLOSE`); applied to every type, but only 4, 57 and unknown types expose `status` | 4, 57, unknown |
| `status_ex` | **raw field** from the API for most types ⚠ VERIFY on 4, 24, 48, 53 | 4, 24, 48, 53 |
| `status_ex` | `{WEB_MSG_DIMMER_(ON\|OFF)}` → bool | 66, 74 |
| `alarm_status_ex` | `bool(alarm_status)` | detectors |
| power (W) | `{WEB_MSG_PSM_POWER}\s*([\d.]+)`; parsed for 24, 48, 50, 53, 66 but **exposed only on 48 and 50** | 48, 50 |
| energy (kWh) | `{WEB_MSG_POWER_METER_ENERGY}\s*([\d.]+)`; same as power | 48, 50 |
| temperature °C | `{WEB_MSG_TS_DEGREE}\s*([-\d.]+)` (all climate regexes run for 20, 54 and 78; exposure follows the datapoint lists) | 20, 54, 78, 79 |
| humidity % | `{WEB_MSG_RH_HUMIDITY}\s*([\d.]+)`, clamp 0..100 | 54, 78 |
| light | `{WEB_MSG_LM_LUX}\s*([\d.]+)`, range 0..20 ⚠ VERIFY: level or lux? | 78 |
| wind angle ° | `{WEB_MSG_WIND_ANGLE}` | 54 (Netatmo) |
| wind / gust km/h | `{WEB_MSG_WIND_STRENGTH}`, `{WEB_MSG_GUST_STRENGTH}` | 54 |
| pressure mbar | `{WEB_MSG_PRESSURE}` | 54 |
| noise dB | `{WEB_MSG_NOISE}` | 54 |
| CO₂ ppm | `{WEB_MSG_CO2}` | 54 |
| valve % | `{WEB_MSG_TRV_VALVE}` | 79 |
| setpoint °C | `{WEB_MSG_TRV_SETPOINT}` | 79 |
| thermostat off | presence of `{WEB_MSG_TRV_OFF}` | 79 |
| thermostat mode | `{WEB_MSG_TRV_AUTO}` → 1, `{WEB_MSG_TRV_MANUAL}` → 0 | 79 |
| `thermo_offset` | raw ÷ 10, rounded to 0.5 | 79 |
| `on_time` / `off_time` | raw ÷ 10 (seconds) | 76 |
| hue | `floor(360·v/254)` (T:275) | 74 |
| saturation | `floor(100·v/254)` (T:301) | 74 |
| colour temperature | linear: 169 ↔ 6500 K, 500 ↔ 2200 K (T:327) ⚠ VERIFY: 169..500 looks like **mireds** (1e6/169 ≈ 5917 K, 1e6/500 = 2000 K). Measure on a real bulb before choosing the formula | 74 |
| keypad buttons | `sresp_panic/fire/medical` → buttons 1-3 / 4-6 / 7-9 | 17, 37 |
| IR modes | `appliance_<a>.mode_name_<n>` → label from `mode_name_<n>` | 52 |
| Nuki state | `nuki`: 0 opened, 1 locked, 3 unlocked. ioBroker maps `nuki` → `nuki_state` **only when a door link is configured**; then an open door plus state 3 is reported as 0 ⚠ VERIFY field names. Nuki `reachable` = TCP probe of the bridge URL from `nukiGet` (L:785, L:1093) | 57 |

## 6. Write model (L:1865-2160)

| Action | Request |
|---|---|
| Arm or disarm an area | `panelCondPost` `area=<1\|2>&mode=<0..4>` |
| Switch on/off (24, 48, 53, 66, 74) | `haExecutePost` `exec=a=<area>&z=<zone>&sw=<on\|off>&pd=<pd>` where `pd` is `""` or `":<seconds>"` (auto-off; ioBroker stores minutes and sends minutes·60) |
| Dimmer, Hue or shutter level (66, 74, 76) | `deviceSwitchDimmerPost` `id=<dev>&level=<0..100>` (debounced 500 ms) |
| Shutter up/down/stop (76) | `haExecutePost` `exec=a=…&z=…&shutter=<on\|off\|stop>` (on = up, off = down) |
| Shutter timings (76) | `deviceEditShutterPost` `id&on_time=<s·10>&off_time=<s·10>&turn_time=<ms>` (always all three) |
| Hue colour (74) | `haExecutePost` `exec=a=…&z=…&dimmer=on&hue=<h254>,<s254>,-1,-1,-1&pd=` (type 74 has no `pd` datapoint, so `pd` is always empty) |
| Hue colour temperature (74) | `haExecutePost` `exec=a=…&z=…&dimmer=on&hue=-1,-1,<ctemp>,-1,-1&pd=…` |
| Thermostat setpoint (79) | `deviceEditThermoPost` `id&act=t_setpoint&thermo_setpoint=<trunc(100·round(2·°C)/2)>` |
| Thermostat auto/manual (79) | `deviceEditThermoPost` `id&act=t_schd_setting&thermo_schd_setting=<1\|0>` |
| Thermostat on/off (79) | `deviceEditThermoPost` `id&act=t_mode&thermo_mode=<0 off \| 4 on>` |
| Thermostat offset (79) | `deviceEditThermoPost` `id&act=t_offset&thermo_offset=<°C·10>` |
| Meter factor (50) | `deviceEditMeterPost` `id&factor` |
| IR command (52) | `deviceDoUPICPost` `id&mode=<n>`. LED query: `id&led=query` |
| Nuki (57) | `nukiCmd` `id&action=<1 unlock \| 2 lock \| 3 open>`, retry up to 10× with 1 s pause until `result==1` |
| Device config (4, 7, 17, 37, 81, …) | `deviceEditPost`: read `deviceEditGet` first, then post the ssform merged with the changed keys (changed keys are type-coerced to the current value's type). ioBroker **drops** ssform fields whose value is `0`, `false` or `""` (L:928-941) ⚠ VERIFY whether the panel needs them. Key mapping: `name`→`sname`, `bypass`→`scond_bypass`, `sresp_button_123`→`sresp_panic`, `…456`→`sresp_fire`, `…789`→`sresp_medical`; others are 1:1 (`send_notify`, `bypass_tamper`, `schar_latch_rpt`, `always_off`, `shutter_turn`, `sresp_emergency`, `sresp_button_1..4`). Also sends `sarea`, `szone` |
| SMS (SIM) | `sendSMSPost` `phone&smstext` |
| SMS (gateway) | `smsgwTestPost` `to&message` |

`exec` values are built by string concatenation. The new library must build them only from
validated integers and enums, never from free text.

## 7. Behaviour worth copying

- **Stale-read guard ("updatedelay", L:1466-1554, issue #116).** After a write, ioBroker
  ignores conflicting poll values for poll time × `option_updatedelay` (L:1473; 10 s with the
  defaults of 1 s × 10) so a state does not jump back. The panel reports the old value for a few seconds after a command.
  → In HA: optimistic state plus a per-entity hold window. It is cleared early when the
  panel confirms.
- **Write debounce ("execdelay", default 500 ms)** for level, hue, saturation, `ctemp`/`ctempk` and setpoint. Nuki commands run immediately (0 ms timer) with retries.
- **Polling.** ioBroker runs two independent loops at the poll time (default 1 s): status,
  and devices (lists + edit forms + logs, in parallel). A webcam loop (≥ 10 s) runs only
  when webcam providing is enabled. This is too
  aggressive for HA. See testing-strategy §6 for the measured choice.
- **Unknown device types** are kept with a generic datapoint set (`TYPE_0`), and a warning
  is logged.
- **Nuki door link** (optional config): pairs a Nuki with a door contact for an "open" state.

## 8. Known unknowns (to resolve in Phase 0)
1. `status_ex` source for types 4, 24, 48, 53 (raw field? which list?).
2. Token lifetime, expiry response, and behaviour when another client (the app) logs in.
3. Failure shape of write endpoints; HTTP codes for wrong credentials vs. expired token.
4. `systemGet` content: model, firmware, serial for `DeviceInfo` and the config entry unique ID.
5. Stable unique ID for the panel itself. Candidates: serial or MAC from `systemGet`. The
   host is not acceptable.
6. Colour-temperature encoding of type 74 and light-level encoding of type 78.
7. Whether type 66 devices without a dimmer ("Light Switch V2") report `level`.
8. How a triggered alarm appears per area across `alarm_ex`, `alarm_status` and `recordListGet`,
   including 24 h alarms while disarmed.
9. Response times per endpoint on the user's panel. These set the polling budget.
10. XT4 compatibility.
11. Where `always_off` (types 24, 48, 53, 66) is read from: these types get no `deviceEditGet`, so it must be in `pssrows`.
12. Whether the panel accepts a second connection (camera stream) while polling.
13. Whether panel `rssi` is the GSM signal or something else.
