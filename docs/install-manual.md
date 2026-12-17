# Installing Lupus XT by hand (offline bundle)

**Normal installation is HACS, see the README (D-31).** This manual is only for a Home Assistant
that cannot reach github.com. The library is not on PyPI yet.
You install two things by hand: the **integration** (`custom_components/lupus`) and the
**library** (`lupus`, the Python package it imports). One zip contains both, laid out as your
Home Assistant configuration directory expects.

Requirements: Home Assistant **2026.11 or newer** (Python 3.14) and network access from the
Home Assistant machine to the panel.

## 0. Before you start (safety)

- **Stop the ioBroker.lupusec adapter** (disable the instance). Two clients overload the panel.
- Create a **dedicated panel user** for Home Assistant in the panel's web interface, so you can revoke it.
- Plan the first arm/disarm test: **disable the siren or tell everyone**, and test first with a
  mode you can safely cancel. Back up Home Assistant (Settings → System → Backups).

## 1. Build the zip

On a machine with this repository checked out (branch `claude/hopeful-noether-94gram`):

```bash
git pull
```

```bash
scripts/build-install-bundle.sh
```

This writes `dist/ha-lupus-install.zip` (not committed). It contains:

```
config/custom_components/lupus/   the integration
config/deps/lupus/                the library
```

## 2. Copy it into Home Assistant

Unpack the zip so that the two folders land in your **configuration directory** (the one with
`configuration.yaml`):

| Your install | How to reach the config directory |
|---|---|
| Home Assistant OS / Supervised | Samba share add-on (`\\homeassistant\config`), or the *Advanced SSH & Web Terminal* / *Studio Code Server* add-on (`/config`) |
| Container | the folder you mounted as `/config` |
| Core (venv) | your config directory, see step 2b |

Result on disk:

```
<config>/custom_components/lupus/manifest.json
<config>/deps/lupus/__init__.py
```

Create `deps` if it does not exist. Do not rename the folders.

### 2a. Home Assistant OS, Supervised and Container

Home Assistant puts `<config>/deps` on the Python path, so nothing more is needed.

### 2b. Home Assistant Core in a virtual environment

`deps` is not used in a venv. Install the library into the same venv instead:

```bash
source /path/to/homeassistant-venv/bin/activate
```

```bash
pip install /path/to/ha-lupus/lupus
```

(Copy only `custom_components/lupus` into the config directory in this case.)

## 3. Restart Home Assistant

Settings → System → Restart (a full restart, not only reloading YAML).
If the log (Settings → System → Logs) shows `No module named 'lupus'`, the library is not
on the path: re-check step 2 (folder name `deps/lupus`, or the pip install for a venv).

## 4. Add the integration

1. Settings → Devices & services → **Add integration** → search **Lupus Electronics XT**.
2. Fill in:
   - **Host:** the panel's IP address (add `:port` if it is not 80/443).
   - **Username / Password:** the dedicated panel user.
   - **Use HTTPS:** on if you open the panel with `https://`.
   - **Verify SSL certificate:** leave **off** (panels use a self-signed certificate). The
     integration then remembers the certificate it sees on first connect and accepts only
     that one afterwards.
3. Submit. The panel and its devices appear under Devices.

If it fails: `Failed to connect` → check host/port/HTTPS and that nothing else is polling
the panel; `Invalid authentication` → check the user and password in the panel's web interface.

## 5. First checks (read-only)

1. Open the panel device and the area alarm panel(s): is the mode what the panel shows?
2. Walk past a motion sensor, open a door contact: do the sensors change within a few seconds?
3. Compare battery, tamper and signal values with the panel's web interface.
4. Settings → Devices & services → Lupus → ⋮ → **Download diagnostics**: credentials, phone
   numbers, camera addresses and the certificate are redacted; keep it for bug reports.

## 6. Options (optional)

Settings → Devices & services → Lupus → **Configure**:
- Map Home 1/2/3 to Home Assistant states (or hide one).
- Set an **alarm code** (4–8 digits). Without it anyone with access to Home Assistant can
  disarm the panel and unlock a Nuki lock, and a repair issue reminds you.

## 7. Active tests (only when you are present)

1. Arm one area in a mode you can cancel, then disarm. The state may show the requested mode
   for a few seconds until the panel confirms it.
2. Switch an outlet or light you can safely toggle; try a shutter only with nothing in its way.
3. Do not test the Nuki *open* action or `send_sms` unless you mean to.
4. Note anything that differs from the panel in `work/STATUS.md` ⚠ VERIFY items (cover
   level 100 = open, thermostat range, light colour temperature, Nuki, camera stream).

## 8. Updating

Pull the branch, rebuild the zip, copy `config/custom_components/lupus` and
`config/deps/lupus` over the old folders (delete the old folders first), and restart
Home Assistant.

## 9. Removing it again

1. Settings → Devices & services → Lupus → ⋮ → **Delete**.
2. Delete `<config>/custom_components/lupus` and `<config>/deps/lupus` (or
   `pip uninstall lupus` in a venv), and restart.
3. Delete the dedicated panel user if you no longer need it.

## Troubleshooting

| Symptom | What to do |
|---|---|
| Integration not in the list | The folder must be `<config>/custom_components/lupus` with `manifest.json` directly inside; restart fully |
| `No module named 'lupus'` in the log | Library missing: see steps 2 and 3 |
| Entities `unavailable` | Panel overloaded or offline; another client polls it; the log shows one message and "available again" later |
| Certificate error after a panel reset | Configure → Reconfigure: you see both fingerprints before anything is sent |
| A device only has common entities | Unknown device type; attach the diagnostics to an issue |
| Debug log | `logger:` → `logs:` → `custom_components.lupus: debug` and `lupus: debug` in `configuration.yaml` |
