#!/usr/bin/env python3
"""gen_acdc_fathawg_map.py - write ac_dc_remastered_fathawg.vpxmap.json (PAD-1907).

fAthAwg's "AC-DC Remastered (Stern 2013) fAthAwg v1.3" (VPUniverse file 32736)
is JPSalas's AC/DC LUCI table (SAM ROM acd_170h) with new art, a captive ball
at the coffin and a second spinner. JPSalas built its script on ninuzzu's, so
it uses the same SAM switch, coil and lamp numbers as ninuzzu's AC/DC Premium
1.4 (every one of them is in ac_dc_remastered.vpxmap.json, PAD-1902). Its map
IS that map, with what this table changes:

* its own name, credit and download page, so the Visual Pinball tab lists it
  as a table of its own beside ninuzzu's. It runs the same game
  (`game`: ac_dc_remastered). It is found by its ROM, acd_170h (ninuzzu's
  script names acd_168h, so each table fits its own map only);
* its own patcher (patch_acdc_fathawg.py): JPSalas's script keeps each lamp's
  raw level and reads it itself, so the lamp levels it wants differ;
* lamps this table drives that ninuzzu's has no insert for, fitted on the
  card's own drawing (PAD-1902's fit, run on this table's objects):
  38 (l038) is 14 px from ENCORE; 59, 60, 61 (l059 red, l060 green, l061
  blue, one spot at the lockbar) are the FIRE button, the Remastered ACTION
  BUTTON's red, green and blue.

Run it again after any change to ac_dc_remastered.vpxmap.json; a test checks
the written file is what this makes.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, "ac_dc_remastered.vpxmap.json")
OUT = os.path.join(HERE, "ac_dc_remastered_fathawg.vpxmap.json")
ROM = "acd_170h"

# SAM lamp -> (Remastered LED [node, index], note)
EXTRA_LAMPS = {
    38: ([8, 51], "ENCORE, 14 px from this table's insert l038"),
    59: ([1, 5], "ACTION BUTTON red, this table's FIRE button light l059 (red)"),
    60: ([1, 4], "ACTION BUTTON green, this table's FIRE button light l060 (green)"),
    61: ([1, 7], "ACTION BUTTON blue, this table's FIRE button light l061 (blue)"),
}


def build(base):
    m = json.loads(json.dumps(base))
    m["_"] = [
        "ac_dc_remastered on fAthAwg's 'AC-DC Remastered (Stern 2013)' v1.3 (VPUniverse 32736),",
        "JPSalas's AC/DC LUCI table (SAM acd_170h) with new art. WRITTEN by gen_acdc_fathawg_map.py",
        "from ac_dc_remastered.vpxmap.json (ninuzzu's table: the same SAM numbers, whose notes",
        "below hold): edit that one and run the generator again (PAD-1907).",
    ] + list(base["_"])
    m["title"] = "ac_dc_remastered_fathawg"
    m["game"] = "ac_dc_remastered"
    m["detect"] = [ROM, "SAM.VBS"]
    m.pop("detect_not", None)
    m["output"] = "AC-DC Remastered fAthAwg (PAD).vpx"
    m["patcher"] = "patch_acdc_fathawg.py"
    m["table"] = {"name": "AC-DC Remastered (Stern 2013) fAthAwg v1.3",
                  "by": "fAthAwg (from JPSalas)", "where": "VPUniverse",
                  "url": "https://vpuniverse.com/files/file/32736-acdc-remastered/"}
    raw = m["raw_lamp_rewrite"]
    raw["_"] = [
        "SAM lamp number -> the Remastered LED(s) it reads as 0..255 (the brightest of",
        "several: a one-colour SAM insert on an RGB insert lights in any colour). The patched",
        "LampTimer (PadLamp) turns the level into what this table's own lamp code wants: on/off",
        "for the inserts (1-80), 0..255 as it is for the RGB inserts' channels (81-128) and",
        "the GI (130-136), and the flashers (177-191) go to the table's SolModCallback sub",
        "for solenoid n - 160 with the level 0..255.",
    ]
    notes = m["lamp_notes"]
    for n, (led, note) in EXTRA_LAMPS.items():
        raw[str(n)] = led
        notes[str(n)] = note
    m["raw_lamp_rewrite"] = {"_": raw["_"], **{k: raw[k] for k in sorted(
        (k for k in raw if k != "_"), key=int)}}
    m["lamp_notes"] = {"_": notes["_"], **{k: notes[k] for k in sorted(
        (k for k in notes if k != "_"), key=int)}}
    un = m["unmapped"]["lamps"]
    un.pop("38", None)
    m["unmapped"]["solenoids"]["51"] = ("band member figures on the real machine; this table's "
                                        "TV video: no coil on the Remastered game")
    return m


def main():
    base = json.load(open(BASE, encoding="utf-8"))
    text = json.dumps(build(base), indent=1, ensure_ascii=False) + "\n"
    open(OUT, "w", encoding="utf-8", newline="\n").write(text)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
