"""Patch fAthAwg's AC-DC Remastered VPX table (v1.3, JPSalas's LUCI table, SAM
ROM acd_170h) to play the Spike 3 AC/DC Remastered code through PAD.Controller
(PAD-1907).

    python patch_acdc_fathawg.py "AC-DC Remastered (Stern 2013) fAthAwg v1.3.vpx" <outdir>

writes <outdir>/AC-DC Remastered fAthAwg (PAD).vpx, PADSPIKE2.vbs beside it and
the patched script as a .script.vbs for reading.

The same recipe as ninuzzu's table (patch_acdc.py, PAD-1902): JPSalas built
this script on ninuzzu's, with the same SAM switch, coil and lamp numbers, and
ac_dc_remastered_fathawg.vpxmap.json (written by gen_acdc_fathawg_map.py) holds
them. What differs is how this script lays them out:

  system   controller.vbs -> PADSPIKE2.vbs; cGameName is this map's title (its
           `game`, ac_dc_remastered, picks the card); the cabinet switches
           are the Remastered ones. InitVpmFFlipsSAM (sam.vbs's
           fast flips) goes: the flippers are fast flips on the controller's
           game-on solenoid (UseSolenoids 2), as for ninuzzu's table.
  lamps    the LampTimer keeps each lamp's level in LampState and UpdateLamps
           reads it: PadLamp gives it on/off for the inserts, 0..255 as it is
           for the RGB inserts' channels (81-128) and the GI (130-136), and
           hands each flasher's level (177-191) to the table's own
           SolModCallback sub for solenoid n - 160 (Flasher17 and friends).
  keys     the table's handlers are Table1_KeyDown / Table1_KeyUp.
  exit     the table has no Table1_Exit: one is added to stop the run and the
           backglass.
  trough   TROUGH 5 and 6 stay held (PadSync): a six-ball game, a four-ball table.
  objects  one Timer (PadTestTimer, cloned from LampTimer).

Everything else - art, physics, the captive ball, both spinners, the bell,
the cannon - is the table's.
"""
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vpxfile  # noqa: E402
import vpxsounds  # noqa: E402
from patch_acdc import sync_block  # noqa: E402
from patch_metallica_spike import retrofit_items  # noqa: E402
from patch_walking_dead import cabinet_vars  # noqa: E402

import vpxusermaps  # noqa: E402
MAP = vpxusermaps.patcher_map(os.path.join(HERE, "ac_dc_remastered_fathawg.vpxmap.json"), __name__)  # PAD-2097: a player's own map
ROM = "acd_170h"


def patch_script(src, m):
    """The table script, rewired. Returns (text, report lines)."""
    rep = []
    cab_line, _ = cabinet_vars(m)
    out = []
    seen = set()
    cur_sub = None
    for raw in src.split("\n"):
        line = raw.rstrip("\r")
        s = line.strip()
        low = s.lower()
        msub = re.match(r"^(?:public |private )?sub\s+([A-Za-z0-9_]+)", s, re.I)
        if msub:
            cur_sub = msub.group(1).lower()
        if low == "end sub":
            cur_sub = None

        # ---- the header: our system script, our game, our conventions
        if low.startswith('executeglobal gettextfile("controller.vbs")'):
            out.append('ExecuteGlobal GetTextFile("PADSPIKE2.vbs")')
            seen.add("system")
            continue
        if low.startswith('if err then msgbox "you need the controller.vbs'):
            out.append('If Err Then MsgBox "You need PADSPIKE2.vbs beside this table (tools\\spike2_emu\\vpx)"')
            continue
        if re.match(r'^const cgamename\s*=\s*"%s"' % ROM, low):
            out.append('Const cGameName = "%s"\t\' PAD: Spike 3 AC/DC Remastered on this table\'s map (was %s)'
                       % (m["title"], ROM))
            seen.add("gamename")
            continue
        if re.match(r"^const usesolenoids\s*=", low):
            out.append("Const UseSolenoids = 2\t' PAD: fast flips on the controller's game-on solenoid")
            seen.add("usesol")
            continue
        if re.match(r"^const usevpmmodsol\s*=", low):
            out.append("Const UseVPMModSol = 0\t' PAD: the controller reports solenoids 0/1; "
                       "the flashers come from LEDs (PadLamp)")
            seen.add("modsol")
            continue
        if low.startswith("loadvpm ") and "sam.vbs" in low:
            out.append("' PAD: this title's cabinet (PADSPIKE2.vbs defaults to godzilla_le's)")
            out.append(cab_line)
            # PAD-1910: before LoadVPM, which starts DOF and the backglass by
            # it (this table sets cGameName after LoadVPM)
            out.append('PadB2SName = "%s"\t\' PAD: the backglass (B2S, DOF) knows the table by its ROM' % ROM)
            out.append('LoadVPM "01000000", "PADSPIKE2.vbs", 3.10')
            seen.add("loadvpm")
            continue

        # ---- Table1_Init
        if cur_sub == "table1_init" and re.match(r"^vpmnudge\.tiltswitch\s*=", low):
            out.append("    vpmNudge.TiltSwitch = swTilt\t' PAD: the Remastered TILT PENDULUM")
            out.append("    PadSync\t' PAD: TROUGH 5 and 6 held from the start")
            seen.add("tilt")
            continue
        if cur_sub == "table1_init" and low == "initvpmfflipssam":
            out.append("    ' PAD: no sam.vbs fast flips: the controller's game-on solenoid arms "
                       "the flippers (UseSolenoids 2)")
            seen.add("fflips")
            continue

        # ---- flipper callbacks on core.vbs's Consts
        mflip = re.match(r"^solcallback\((15|16)\)\s*=\s*(\"[^\"]*\")(.*)$", s, re.I)
        if mflip:
            const = "sLLFlipper" if mflip.group(1) == "15" else "sLRFlipper"
            out.append("SolCallback(%s) = %s%s\t' PAD: Remastered %s FLIPPER"
                       % (const, mflip.group(2), mflip.group(3),
                          "LEFT" if mflip.group(1) == "15" else "RIGHT"))
            seen.add("flip" + mflip.group(1))
            continue

        # ---- the LampTimer: each LED's level, as the table's lamp code wants it
        if cur_sub == "lamptimer_timer" and re.match(
                r"^lampstate\(chglamp\(ii,\s*0\)\s*\)\s*=\s*chglamp\(ii,\s*1\)", low):
            out.append("            PadLamp chgLamp(ii, 0), chgLamp(ii, 1)\t' PAD: an LED's 0..255")
            seen.add("lamp")
            continue
        if re.match(r"^sub\s+table1_exit\b", low):
            raise SystemExit("the script is not the one this patcher knows: it has a Table1_Exit")
        out.append(line)

    want = {"system", "gamename", "usesol", "modsol", "loadvpm", "tilt", "fflips",
            "flip15", "flip16", "lamp"}
    missing = want - seen
    if missing:
        raise SystemExit("the script is not the one this patcher knows: no %s" % ", ".join(sorted(missing)))
    text = "\n".join(out)
    text += "\n".join([""] + gen_pad_block(m) + [""])
    rep.append("SAM switch numbers kept: the controller reads them through switch_rewrite (%d)"
               % (len(m["switch_rewrite"]) - 1))
    rep.append("lamps through PadLamp: %d SAM numbers" % (len(m["raw_lamp_rewrite"]) - 1))
    return text, rep


def gen_pad_block(m):
    """PadLamp, the exit, PadSync and the test timer."""
    return ["", "",
            "'---- PAD: the controller reports each lamp as its Remastered LED's level",
            "'     0..255 (ac_dc_remastered_fathawg.vpxmap.json `raw_lamp_rewrite`).",
            "'     UpdateLamps reads LampState: on/off for the inserts (1-80), 0..255 for",
            "'     the RGB inserts' channels (81-128) and the GI (130-136). The flashers",
            "'     (177-191) go to the table's SolModCallback sub for solenoid n - 160.",
            "Sub PadLamp(n, v)",
            "\tIf n >= 177 Then",
            "\t\tLampState(n) = v",
            "\t\tIf SolModCallback(n - 160) <> \"\" Then Execute SolModCallback(n - 160) & \" \" & CInt(v)",
            "\tElseIf n >= 81 Then",
            "\t\tLampState(n) = v",
            "\tElseIf v > 32 Then",
            "\t\tLampState(n) = 1",
            "\tElse",
            "\t\tLampState(n) = 0",
            "\tEnd If",
            "End Sub",
            "",
            "'---- PAD: the run and the backglass stop with the table",
            "Sub Table1_Exit:Controller.Stop:PadStopB2S:End Sub",
            ""] + sync_block(m, "Table1")


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    src, outdir = argv[1], argv[2]
    os.makedirs(outdir, exist_ok=True)
    m = json.load(open(MAP, encoding="utf-8"))
    table = vpxfile.VpxTable(src)
    if not table.verify():
        print("refusing: %s does not verify against its own MAC" % src)
        return 1
    script, rep = patch_script(table.script(), m)
    script, streams = vpxsounds.quiet(script, table.ole, rep)   # PAD-858
    items = retrofit_items(table, m)
    table.ole.close()
    out_name = m.get("output") or os.path.splitext(os.path.basename(src))[0] + " (PAD).vpx"
    dst = os.path.join(outdir, out_name)
    mac = vpxfile.write_patched(src, dst, script=script, new_items=items, streams=streams)
    shutil.copyfile(os.path.join(HERE, "PADSPIKE2.vbs"), os.path.join(outdir, "PADSPIKE2.vbs"))
    open(os.path.join(outdir, out_name[:-4] + ".script.vbs"), "w", encoding="utf-8",
         newline="").write(script)
    ok = vpxfile.VpxTable(dst).verify()
    print("wrote %s\n  MAC %s  verify %s\n  +%d items (timers)"
          % (dst, mac.hex(), "OK" if ok else "MISMATCH", len(items)))
    for r in rep:
        print("  " + r)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
