"""PR #101 (PAD-2253) emulator proof: the start menu PAD draws, on Godzilla Premium/LE 1.17.

    python scripts/proof_pr101_rig.py <out> --slot N [--off]

A project with PAD's example start menu, Practice Mode and Flipper Techniques, through the app's Try it (Write's own
code) on rig slot N (hidden, muted). In attract both flippers are held 1.6 s: the menu opens. The right flipper steps
through its top level and round to the first entry, Action opens folders, both flippers held goes back, and Start on a
Flipper Techniques length must begin its ball, whose end (tilted away) must bring the start menu back. --off: Custom start menus switched off, so the game's own start menu must come up instead.

Saved in <out>: steps.txt (what mode.log said after every press), mode.log and a frame per step.
"""
import json
import os
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2004_rig as Q  # noqa: E402

P, REPO, say = Q.P, Q.REPO, Q.say
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2253")
CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
LEFT, RIGHT, ACTION, START = 60, 59, 34, 36


def main():
    out, slot = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--slot") + 1]
    off = "--off" in sys.argv
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import (block_modes as BM, flipper_techniques as FT, practice_menu as PM,
                                                 service_menu as SM, start_menu as ST, video_mode_build as VMB)
    rig = P.Rig(slot, out)
    scratch = P.rig_scratch.make("pr101rig-")
    project = os.path.join(scratch, "Godzilla LE 1.17 Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    SM.save(project, {"on": ["mode_select", ST.COUNT_KEY, ST.MENUS_KEY], "values": {}})
    FT.save(project, on=True)
    PM.save(project, PM.EXAMPLE)
    if off:
        ST.save_menus(project, False)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": CARD,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2253", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"})
    api, state = P.webui_shot.api, P.webui_shot.state
    steps = open(os.path.join(out, "steps.txt"), "w", encoding="utf-8")

    def note(what, wait=1.5):
        time.sleep(wait)
        steps.write("== %s\n" % what)
        for ln in rig.new_lines():
            steps.write("   %s\n" % ln.strip()[-220:])
        steps.flush()
        rig.shot(what.replace(" ", "_") + ".png")
        say("step:", what)
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("tryit asked:", api(url, "modes.tryit"))
        t0, last, ts, asked = time.time(), None, {}, False
        while time.time() - t0 < 1500:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%4ds tryit %s" % (time.time() - t0, now))
                last = now
            if now[0] in ("live", "ended", "failed"):
                break
            if now[0] == "idle" and time.time() - t0 > 45:
                say("tryit never started:", json.dumps(state(url).get("modes", {}))[:1500])
                break
            if now[0] == "idle" and time.time() - t0 > 15 and not asked:
                asked = True
                say("tryit asked again:", api(url, "modes.tryit"))
            time.sleep(2)
        if ts.get("state") != "live":
            return 1
        P.wait_line(rig, r"armed", 180, [])
        time.sleep(15)
        for _ in range(3):
            rig("coin")
        note("00 attract")
        rig("both", 1600)
        note("01 menu open", 2)
        if off:
            rig("press", RIGHT, 150)
            note("02 right")
            return 0
        for k in range(1, 9):                         # seven entries: the eighth press is past the last, round to the first
            rig("press", RIGHT, 150)
            note("1%d right" % k, 0.8)
        rig("press", RIGHT, 150)
        note("19 on challenge", 1)
        rig("press", ACTION, 150)
        note("20 in the folder", 1)
        rig("press", LEFT, 150)
        note("21 left past the first", 1)
        rig("both", 1300)
        note("22 held back to the top", 1)
        for k in range(2):
            rig("press", RIGHT, 150)
            time.sleep(0.6)
        note("23 on flipper training", 0.5)
        rig("press", ACTION, 150)
        note("24 in flipper training", 1)
        rig("press", ACTION, 150)
        note("25 in flipper skills 1", 1)
        rig("press", START, 200)
        note("30 practice begins", 14)
        rig("plunge")
        note("31 ball in play", 8)
        rig("tilt")
        note("32 tilted", 3)
        rig("drain")
        note("33 after the ball", 15)
        rig("press", RIGHT, 150)
        note("34 menu steps again", 1)
        return 0
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main())
