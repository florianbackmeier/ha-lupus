"""Generate the synthetic_xt2_full fixture (device types and states the owner's panel lacks).

Row shapes are copied from the real capture XT2_0.0.3.5L; type-specific values come from
the ioBroker.lupusec parsing rules (API reference §5) and are UNCONFIRMED on hardware.
Usage: python3 scripts/make_synthetic.py   (overwrites lupus/src/lupus/testing/fixtures/synthetic_xt2_full)
"""

import json
from pathlib import Path

OUT = Path("lupus/src/lupus/testing/fixtures/synthetic_xt2_full")
RSSI = "{WEB_MSG_STRONG}\t7"
COLOUR = (
    '"hue": "-1", "sat": "-1", "ctemp": "-1", "hue_cmode": "-1", "hue_cie_x": "-1", '
    '"hue_cie_y": "-1", "hue_color_cap": "0", "nuki": "-1", "shutter_turn": 0'
)

# (sid, type, area, zone, status, status_ex, extra json fragment)
DEVICES: list[tuple[str, int, int, int, str, str, str]] = [
    ("syn-01", 4, 1, 1, "{WEB_MSG_DC_OPEN}", "1", ""),
    ("syn-02", 5, 1, 2, "", "0", ""),
    ("syn-03", 9, 2, 1, "", "0", ""),
    ("syn-04", 17, 1, 3, "", "0", ""),
    ("syn-05", 37, 2, 2, "", "0", ""),
    (
        "syn-06",
        54,
        1,
        4,
        "{WEB_MSG_TS_DEGREE} 21.5 {WEB_MSG_RH_HUMIDITY} 48 {WEB_MSG_PRESSURE} 1012 {WEB_MSG_CO2} 640",
        "0",
        "",
    ),
    ("syn-07", 57, 1, 5, "{WEB_MSG_DL_LOCK}", "0", ', "nuki": "1"'),
    ("syn-08", 66, 1, 6, "{WEB_MSG_DIMMER_ON}", "1", ', "level": 80'),
    (
        "syn-09",
        74,
        2,
        3,
        "{WEB_MSG_DIMMER_ON}",
        "1",
        ', "level": 60, "hue": "127", "sat": "127", "ctemp": "300"',
    ),
    ("syn-10", 76, 1, 7, "", "0", ', "level": 100'),
    (
        "syn-11",
        78,
        1,
        8,
        "{WEB_MSG_TS_DEGREE} 20.0 {WEB_MSG_RH_HUMIDITY} 41 {WEB_MSG_LM_LUX} 12",
        "0",
        "",
    ),
    (
        "syn-12",
        79,
        1,
        9,
        "{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35 {WEB_MSG_TRV_SETPOINT} 21.0 {WEB_MSG_TS_DEGREE} 20.5",
        "0",
        "",
    ),
    ("syn-13", 81, 1, 10, "", "0", ""),
    (
        "syn-14",
        50,
        1,
        11,
        "{WEB_MSG_PSM_POWER} 120.0 {WEB_MSG_POWER_METER_ENERGY} 33.1",
        "0",
        ', "ammeter": "1"',
    ),
    ("syn-15", 53, 2, 4, "{WEB_MSG_PSS_OFF}", "0", ""),
]
EDIT_TYPES = {4, 7, 17, 37, 46, 50, 54, 76, 79, 81}


def row(
    sid: str, dtype: int, area: int, zone: int, status: str, status_ex: str, extra: str
) -> str:
    colour = COLOUR
    for key in ("hue", "sat", "ctemp", "nuki"):
        if f'"{key}": ' in extra:
            colour = ", ".join(
                p for p in colour.split(", ") if not p.startswith(f'"{key}"')
            )
    text = (
        f'{{"area": {area}, "zone": {zone}, "type": {dtype}, "type_f": "{{D_TYPE_{dtype}}}", '
        f'"name": "Device {sid[-2:].lstrip("0")}", "tag": "", "cond": "", "cond_ok": "1", '
        f'"battery": "", "battery_ok": "1", "tamper": "", "tamper_ok": "1", "bypass": 0, '
        f'"rssi": "{RSSI}", "resp_mode": [0,0,0,0,0,0], "ammeter": "0", "ver": "", '
        f'"bypass_tamper": 0, "sid": "{sid}", "su": 1, "alarm_status": "", '
        f'"status_ex": "{status_ex}", {colour}{extra}, "status": {json.dumps(status)}}}'
    )
    if '"ammeter"' in extra:
        text = text.replace('"ammeter": "0", ', "", 1)
    return text


def write(name: str, text: str) -> None:
    (OUT / name).write_text(text, encoding="utf-8")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # Area 1 disarmed, area 2 armed and triggered (alarm_ex 2): the case ioBroker gets wrong.
    write(
        "panelCondGet.txt",
        json.dumps(
            {
                "updates": {
                    "mode_a1": "{AREA_MODE_0}",
                    "mode_a2": "{AREA_MODE_1}",
                    "dc_ex": "0",
                    "alarm_ex": "2",
                    "battery_ok": "1",
                    "tamper_ok": "1",
                    "interference_ok": "1",
                    "ac_activation_ok": "1",
                    "rssi": "1",
                    "sig_gsm_ok": "1",
                },
                "forms": {
                    "pcondform1": {"mode": "0", "f_arm": "0"},
                    "pcondform2": {"mode": "1", "f_arm": "0"},
                },
            },
            indent=2,
        ),
    )
    rows = [row(*d) for d in DEVICES if d[1] not in (52, 53)]
    write("deviceListGet.txt", '{\n  "senrows": [\n' + ",\n".join(rows) + "\n]\n}")
    pss = [
        f'{{"area": {a}, "zone": {z}, "type": {t}, "type_f": "{{D_TYPE_{t}}}", "name": "Device {sid[-2:].lstrip("0")}", '
        f'"id": "{sid}", "level": {lvl}, "consumer_id": 0, "ammeter": {1 if t == 50 else 0}, "always_off": 0, '
        f'{COLOUR}, "status": {json.dumps(st)}}}'
        for sid, t, a, z, st, _ex, lvl in [
            ("syn-14", 50, 1, 11, DEVICES[13][4], "0", -1),
            ("syn-15", 53, 2, 4, "{WEB_MSG_PSS_OFF}", "0", -1),
        ]
    ]
    write("deviceListPSSGet.txt", '{\n  "pssrows": [\n' + ",\n".join(pss) + "\n]\n}")
    write(
        "deviceListUPICGet.txt",
        json.dumps(
            {
                "upicrows": [
                    {
                        "id": "syn-16",
                        "type": 52,
                        "type_f": "{D_TYPE_52}",
                        "name": "Device 16",
                        "area": 1,
                        "zone": 12,
                        "appliance_1.mode_name_1": "",
                        "mode_name_1": "Cool",
                        "mode_name_2": "Heat",
                    }
                ]
            },
            indent=2,
        ),
    )
    write(
        "nukiGet.txt", json.dumps({"forms": {"nukiform": {"url1": "", "token1": ""}}})
    )
    write(
        "ipcamGet.txt",
        json.dumps({"forms": {"ipcamform": {"url1": "", "name1": "", "type1": 0}}}),
    )
    write(
        "logsGet.txt",
        json.dumps(
            {
                "logrows": [
                    {
                        "log_time": "1",
                        "area": "2",
                        "mode": "{AREA_MODE_1}",
                        "action": "{LOG_MSG_DEVICE_LB}",
                        "user": "",
                        "source": "{WEB_MSG_DEVICE_AREA_ZONE}\t2\t1(Device 3)",
                        "device_type": "{D_TYPE_9}",
                        "msg": "{LOG_MSG_TRIGGER}",
                    }
                ]
            }
        ),
    )
    write(
        "systemGet.txt",
        json.dumps(
            {"forms": {"sysform": {"ac_t": 300, "jam_t": 120, "auto_logout": 1}}}
        ),
    )
    write("recordListGet.txt", json.dumps({"logrows": []}))
    ssform = (
        lambda sid, dtype, area, zone: {
            "forms": {
                "ssform": {  # noqa: E731
                    "sarea": area,
                    "szone": zone,
                    "stype": dtype,
                    "sname": f"Device {sid[-2:].lstrip('0')}",
                    "id": sid,
                    "scond_bypass": 0,
                    "bypass_tamper": 0,
                    "always_off": 0,
                    "send_notify": "",
                    "su": 1,
                }
            }
        }
    )
    for sid, dtype, area, zone, *_ in DEVICES:
        write(f"deviceEditGet__{sid}.txt", json.dumps(ssform(sid, dtype, area, zone)))
    write(
        "deviceEditShutterGet__syn-10.txt",
        json.dumps(
            {
                "forms": {
                    "shutterform": {"on_time": 300, "off_time": 280, "turn_time": 500}
                }
            }
        ),
    )
    write(
        "deviceEditMeterGet__syn-14.txt",
        json.dumps({"forms": {"meterform": {"factor": 1000}}}),
    )
    write(
        "deviceEditThermoGet__syn-12.txt",
        json.dumps(
            {"forms": {"thermoform": {"thermo_offset": 5, "thermo_setpoint": 2100}}}
        ),
    )
    for stem in ("probe_no_token", "probe_bad_token"):
        write(f"{stem}.txt", '{"result":0,"message":"redacted"}')
    (OUT / "meta.json").write_text(
        json.dumps(
            {
                "model": "XT2",
                "firmware": "synthetic",
                "capture_date": "2026-12-16",
                "synthetic": True,
                "note": "Generated by scripts/make_synthetic.py from the real XT2_0.0.3.5L row shapes plus ioBroker rules. UNCONFIRMED on hardware (VERIFY). Area 1 disarmed, area 2 armed and triggered (alarm_ex 2).",
                "types": sorted({d[1] for d in DEVICES} | {52}),
                "status": {},
                "latency_ms": {},
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
