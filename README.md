<p align="center"><img src="docs/assets/lupus-electronics.svg" alt="Lupus Electronics" width="320"></p>

# Lupus Electronics for Home Assistant

Control and monitor a Lupus Electronics XT alarm panel (XT1 Plus, XT2, XT2 Plus, XT3;
XT4 best effort) from Home Assistant. The integration talks to the panel's own web
interface on your local network. There is no cloud account and no extra hardware.

> **Open TODO:** publish the `lupus` library to PyPI (tag `lupus-v*`), then replace the
> GitHub archive URL in `custom_components/lupus/manifest.json` `requirements` with
> `lupus==<version>`. Until then the integration installs the library from this repository at a
> pinned commit (`scripts/pin-library.sh` updates the pin after every library change).

> **Status:** pre-release. It is tested against recorded panel data and a simulated panel;
> hardware tests are still pending. Safety first: this controls an alarm system. Do not rely
> on it as your only way to arm or disarm until you have tested it yourself.

The integration is a thin layer over the async library in [`lupus/`](lupus/), which handles
the protocol, parsing, commands and the short "pending state" shown while a command is
confirmed. Developer notes are in [`docs/development.md`](docs/development.md).

## Contents
- [What you get](#what-you-get)
- [Supported devices](#supported-devices)
- [Installation](#installation)
- [Configuration](#configuration)
- [Actions](#actions)
- [Data updates](#data-updates)
- [Examples and use cases](#examples-and-use-cases)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Removal](#removal)
- [Migration](#migration)

## What you get

- Alarm control panels for area 1 and area 2, with the panel's home modes mapped to the
  Home Assistant states you choose, and an optional alarm code checked by Home Assistant.
- Door contact, battery, mains, tamper, interference and GSM status of the panel.
- Every learned device as its own Home Assistant device with the matching entities.
- A log event entity that turns panel log rows into events (alarm, arm, disarm, tamper, ...).
- Devices appear and disappear without a reload.
- Diagnostics download with credentials, phone numbers and camera addresses redacted.

## Supported devices

| Lupus type | Device | Entities |
|---|---|---|
| 4, 5, 7, 9, 11-14, 21, 26, 58, 81, 93 | Door/window contact, water, panic, motion, smoke, gas, CO, heat, siren, repeater, shock, smart switch | binary sensors with the matching device class; diagnostics (battery, tamper, signal, bypass) |
| 20, 54, 78 | Temperature, room (Netatmo) and light sensors | sensors |
| 79 | Radiator thermostat | climate, valve position, offset |
| 50 | Electric meter | power and energy sensors, impulses per kWh |
| 24, 48, 53 | Power switches | switch, auto-off, `turn_on_for` action; power and energy on type 48 |
| 66, 74 | Dimmer, light relay, Hue | light |
| 76 | Shutter relay | cover, run times, slat turning |
| 57 | Nuki | lock (locked, unlocked, open) |
| 52 | IR controller | one button per learned mode |
| other | Unknown types | common entities only, plus a repair issue |

Cameras configured on the panel appear as camera entities (disabled by default).
The full mapping is in [`docs/device-mapping.md`](docs/device-mapping.md).

## Installation

Requires Home Assistant 2026.11 or newer.

1. Install through HACS (custom repository until the integration is in the default list):
   HACS → Integrations → menu → Custom repositories → add
   `https://github.com/florianbackmeier/ha-lupus` as *Integration*, then download **Lupus
   Electronics XT**.
2. Restart Home Assistant. The first start installs the `lupus` library from GitHub, so the
   Home Assistant machine needs internet access to `github.com` once.
3. Settings → Devices & services → Add integration → **Lupus Electronics XT**.

Manual installation: copy `custom_components/lupus` into your configuration directory (the
library is installed from GitHub on start, as above).

**Before you start:**
- If the ioBroker.lupusec adapter or another client polls the panel, stop it. The panel
  handles very few requests at the same time.
- Create a dedicated panel user for Home Assistant so you can revoke it separately.

## Configuration

### Setup parameters

| Field | Meaning |
|---|---|
| Host | IP address or host name of the panel; append a port if needed (`192.0.2.10:8080`) |
| Username, Password | A panel user |
| Use HTTPS | Connect with HTTPS (default: on) |
| Verify SSL certificate | Default: off. Panels use a self-signed certificate. With HTTPS on and verification off, the integration stores the certificate it sees on first connect and then accepts only that one (trust on first use) |

The panel reports no serial number, so the integration identifies it by the ids of its
devices; it refuses to be set up twice for the same panel and refuses to be pointed at a
different panel by reauthentication or reconfiguration.

Use **Reconfigure** to change host, scheme or credentials (this also pins the certificate
again) and **Reauthenticate** when the password changed.

### Options

| Option | Meaning |
|---|---|
| Home 1, Home 2, Home 3 | Which Home Assistant state each home mode maps to (armed home, night, vacation, custom bypass) or hidden. A state can be used once |
| Alarm code | Optional, 4 to 8 digits. The panel does not check a code on this interface, so Home Assistant checks it. When set, it is also required to operate Nuki locks; without a code anyone with access to Home Assistant can disarm the panel and unlock the door |
| Remove the alarm code | Deletes the stored code |

Without an alarm code, a repair issue reminds you that anyone with access to Home Assistant
can disarm the panel. Changing the options reloads the entry.

Polling intervals are not configurable by design.

## Actions

| Action | Purpose |
|---|---|
| `lupus.send_sms` | Send an SMS through the panel. Fields: `config_entry_id` (the panel), `number` (digits, optional leading `+`), `message`, `provider` (`sim` or `gateway`, default `sim`). Administrators only; limited to a few messages per hour |
| `lupus.turn_on_for` | Switch an outlet on for a duration, then off |

Standard Home Assistant actions work on the alarm panel, switches, lights, covers, climate,
locks, numbers, selects and buttons. Changing the panel's settings for a device (the setting switches and selects, and the
shutter, meter and thermostat numbers) is limited to administrators.

## Data updates

The integration polls the panel; it cannot push. Status and the sensor and switch lists are
read every 2 seconds. Slower data (log, cameras, IR controller, device settings forms) is
read every 60 seconds, a few forms per cycle. Only one request is in flight at any time.
After you send a command, the requested state is shown until the panel confirms it or a
short hold window runs out. If the panel stops answering, entities become unavailable and
one message is logged; another is logged when it returns.

## Examples and use cases

Notify when the alarm triggers:

```yaml
automation:
  - alias: Alarm triggered
    triggers:
      - trigger: state
        entity_id: alarm_control_panel.lupus_xt_panel_area_1
        to: triggered
    actions:
      - action: notify.notify
        data:
          message: "The alarm was triggered"
```

Arm when the last person leaves:

```yaml
automation:
  - alias: Arm when away
    triggers:
      - trigger: state
        entity_id: zone.home
        to: "0"
    actions:
      - action: alarm_control_panel.alarm_arm_away
        target:
          entity_id: alarm_control_panel.lupus_xt_panel_area_1
        data:
          code: !secret alarm_code
```

Switch a pump on for ten minutes:

```yaml
actions:
  - action: lupus.turn_on_for
    target:
      entity_id: switch.garden_pump
    data:
      duration: "00:10:00"
```

Other uses: a dashboard with all door contacts, heating with the radiator thermostats,
energy monitoring with power-switch meters, a camera snapshot in a notification, and
reacting to panel log events.

## Known limitations

- Polling only; commands are confirmed by the next poll.
- The panel reports no serial, MAC address or model, so discovery is not possible and the
  panel device has no model or firmware.
- Camera entities are disabled by default because they load the panel; enable them per camera. They show still images and an MJPEG stream through the panel; only one stream or still is read at a time, so viewing a camera can slow polling.
- Unverified on hardware: shutter position 100 = open, thermostat range, light colour
  temperature scale, Nuki details (status sensor, door link), detector and log tokens.
- A device that disappears from the panel is removed from Home Assistant after about
  half an hour.
- A pinned certificate is the only one accepted. If the panel gets a new or renewed
  certificate, reconfigure the entry and confirm the new fingerprint.
- XT4 is best effort.

## Troubleshooting

- **Cannot connect:** check host, port and the HTTPS switches; open the panel's address in a
  browser from the Home Assistant machine. Stop other clients that poll the panel.
- **Invalid authentication:** use the credentials of the panel's web interface; Home Assistant
  starts reauthentication when they stop working.
- **Certificate error after a panel firmware update or reset:** reconfigure the entry. If the certificate changed, you are shown both fingerprints before anything is sent; compare them with the panel's. An expired panel certificate still works, because only the pinned certificate counts.
- **Entities unavailable:** the panel is overloaded or offline. Look for one message in the log
  and wait for "The panel is available again".
- **A device shows only common entities:** its type is unknown. Open an issue and attach the
  diagnostics download of the entry.
- Enable debug logging with `logger: logs: custom_components.lupus: debug` and `lupus: debug`.
  Credentials are never logged.

## Removal

1. Settings → Devices & services → Lupus Electronics XT → ⋮ → **Delete**.
2. Remove automations that refer to its entities.
3. Remove the integration with HACS (or delete `custom_components/lupus`) and restart.
4. Optionally delete the dedicated panel user.

## Migration

### From ioBroker.lupusec

1. Stop (or disable) the ioBroker adapter instance; two clients overload the panel.
2. Install and set up this integration with the same host and credentials.
3. Map what you used:

| ioBroker | Home Assistant |
|---|---|
| `mode_pc_a1` / `mode_pc_a2` | alarm control panel, area 1 / area 2 |
| `alarm_ex` | state `triggered` |
| `dc_ex`, `battery_ok`, `ac_activation_ok`, `tamper_ok` | panel binary sensors (diagnostic category) |
| Device `status_ex`, `alarm_status_ex`, `bypass`, ... | binary sensors on the device |
| Switch, dimmer, Hue, shutter, thermostat objects | switch, light, cover, climate |
| `sresp_*`, `schar_latch_rpt`, `shutter_turn`, times | configuration entities (administrators only) |
| SMS state | `lupus.send_sms` action |

Differences: the adapter state `alarm_ex == 1` applies to both areas there; here each area
reports its own alarm. Alarm codes are checked in Home Assistant. Entity ids are new, so
update automations and dashboards.

### From the core `lupusec` integration

The core integration uses another domain (`lupusec`) and the old `lupusec_api` library, so
both can exist side by side, but only one should talk to the panel.

1. Note the entities you use (alarm panel, binary sensors, switches).
2. Delete the core Lupus entry (Settings → Devices & services → Lupusec → Delete).
3. Add **Lupus Electronics XT** and use the table of device types above.
4. Re-point automations, scripts and dashboards. Entity ids differ, and there are many
   more entities (diagnostic ones are hidden by default).

## License

MIT, see [LICENSE](LICENSE).
