"""Patch the AC/DC Premium VPX table (ninuzzu's, SAM ROM acd_168h) to play the
Spike 3 AC/DC Remastered code through PAD.Controller (PAD-1902).

    python patch_acdc.py "AC-DC_Premium-1.4.vpx" <outdir>

writes <outdir>/AC-DC Premium (PAD).vpx, PADSPIKE2.vbs beside it and the
patched script as a .script.vbs for reading.

What changes, all in the script (ac_dc_remastered.vpxmap.json holds the numbers):

  system   controller.vbs -> PADSPIKE2.vbs (core.vbs's VPinMAME plumbing on
           PAD.Controller); the title is ac_dc_remastered; the cabinet
           switches are the Remastered ones.
  switches the table keeps its SAM switch numbers: the controller turns each
           into its Remastered switch (switch_rewrite).
  coils    the same: each Remastered coil reaches the SAM SolCallback the table
           already has (solenoids). The flippers are fast flips
           (UseSolenoids 2): the game arms them, the table flips them.
  lamps    the table's own LampTimer still draws every insert from
           ChangedLamps: the controller reports each SAM lamp number as its
           Remastered LED's 0..255 (raw_lamp_rewrite), and PadLamp turns it
           into what the table's lamp code wants: on/off for the inserts,
           0..100 for the RGB inserts' channels, 0..50 for the GI and 0..255
           for the flashers (the table's SolModCallback numbers 177-191).
  trough   the table's trough holds four balls; the Remastered game is a
           six-ball game: TROUGH 5 and 6 stay held (PadSync).
  objects  one Timer (PadTestTimer, cloned from LampTimer).

Everything else - art, physics, the trough, the cannon, the bell - is the table's.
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
from patch_metallica_spike import retrofit_items  # noqa: E402
from patch_walking_dead import cabinet_vars  # noqa: E402

import vpxusermaps  # noqa: E402
MAP = vpxusermaps.patcher_map(os.path.join(HERE, "ac_dc_remastered.vpxmap.json"), __name__)  # PAD-2097: a player's own map
ROM = "acd_168h"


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

        # ---- the header: our system script, our title, our conventions
        if low.startswith('executeglobal gettextfile("controller.vbs")'):
            out.append('ExecuteGlobal GetTextFile("PADSPIKE2.vbs")')
            seen.add("system")
            continue
        if low.startswith('if err then msgbox "you need the controller.vbs'):
            out.append('If Err Then MsgBox "You need PADSPIKE2.vbs beside this table (tools\\spike2_emu\\vpx)"')
            continue
        if re.match(r'^const cgamename\s*=\s*"%s"' % ROM, low):
            out.append('Const cGameName = "%s"\t\' PAD: Spike 3 AC/DC Remastered (was %s)'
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

        # ---- ACDC_Init
        if cur_sub == "acdc_init" and re.match(r"^vpmnudge\.tiltswitch\s*=", low):
            out.append("    vpmNudge.TiltSwitch = swTilt\t' PAD: the Remastered TILT PENDULUM")
            out.append("    PadSync\t' PAD: TROUGH 5 and 6 held from the start")
            seen.add("tilt")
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
        if cur_sub == "lamptimer_timer" and re.match(
                r"^fadinglevel\(chglamp\(ii,\s*0\)\s*\)\s*=\s*chglamp\(ii,\s*1\)\s*\+\s*4", low):
            seen.add("fade")
            continue

        # ---- the run and the backglass go with the table
        if low == "sub acdc_exit:controller.stop:end sub":
            out.append("Sub ACDC_Exit:Controller.Stop:PadStopB2S:End Sub\t' PAD: and the backglass")
            seen.add("exit")
            continue
        out.append(line)

    want = {"system", "gamename", "usesol", "modsol", "loadvpm", "tilt", "flip15", "flip16",
            "lamp", "fade", "exit"}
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
    """PadLamp, PadSync and the test timer."""
    out = ["", "",
           "'---- PAD: the controller reports each lamp as its Remastered LED's level",
           "'     0..255 (ac_dc_remastered.vpxmap.json `raw_lamp_rewrite`). The table's",
           "'     lamp code wants on/off for the inserts, 0..100 for the RGB inserts'",
           "'     channels (81-128), 0..50 for the GI (130-136) and 0..255 for the",
           "'     flashers (177-191, its SolModCallback numbers).",
           "Sub PadLamp(n, v)",
           "\tIf n >= 177 Then",
           "\t\tSetLampMod n, v",
           "\tElseIf n >= 130 Then",
           "\t\tLampState(n) = Int(v * 50 / 255)",
           "\tElseIf n >= 81 Then",
           "\t\tLampState(n) = Int(v * 100 / 255)",
           "\tElse",
           "\t\tIf v > 32 Then v = 1 Else v = 0",
           "\t\tLampState(n) = v",
           "\t\tFadingLevel(n) = v + 4",
           "\tEnd If",
           "End Sub",
           ""]
    return out + sync_block(m, "ACDC")


def sync_block(m, keys):
    """PadSync (TROUGH 5 and 6 held) and PadTestTimer, which feeds
    %TEMP%\\padvpx_keys.txt to the table's <keys>_KeyDown / <keys>_KeyUp."""
    holds = m["switch_holds"]
    out = ["'---- PAD: TROUGH 5 and 6 are two balls the table does not have: the",
           "'     Remastered game is a six-ball game and the table's trough holds four, so",
           "'     the game counts the table's four plus two. Re-sent every two seconds.",
           "Sub PadSync"]
    for sid in holds["always"]:
        out.append("\tController.Switch(%d) = 1" % (1000 + sid))
    out += ["End Sub",
            "Sub PadTestTimer_Timer",
            "\tOn Error Resume Next",
            "\tDim fso, p, f, parts",
            "\tPadSyncTick = PadSyncTick + 1",
            "\tIf PadSyncTick >= 20 Then",
            "\t\tPadSyncTick = 0",
            "\t\tPadSync",
            "\tEnd If",
            "\tSet fso = CreateObject(\"Scripting.FileSystemObject\")",
            "\tp = fso.GetSpecialFolder(2) & \"\\padvpx_keys.txt\"",
            "\tIf Not fso.FileExists(p) Then Exit Sub",
            "\tSet f = fso.OpenTextFile(p, 1)",
            "\tDo While Not f.AtEndOfStream",
            "\t\tparts = Split(Trim(f.ReadLine), \" \")",
            "\t\tIf UBound(parts) = 1 Then",
            "\t\t\tIf parts(0) = \"down\" Then %s_KeyDown CInt(parts(1))" % keys,
            "\t\t\tIf parts(0) = \"up\" Then %s_KeyUp CInt(parts(1))" % keys,
            "\t\tEnd If",
            "\tLoop",
            "\tf.Close",
            "\tfso.DeleteFile p",
            "End Sub",
            "Dim PadSyncTick : PadSyncTick = 0"]
    return out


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
