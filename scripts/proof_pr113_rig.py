"""PR #113 (PAD-2444) emulator proof: on PAD's start menu Start begins the default version, and Action opens and chooses.

    python scripts/proof_pr113_rig.py <out> --slot N --do a|b|c|d|e [--card image.raw]

Godzilla LE 1.17 with co-op play, co-op characters and DEFAULT STYLE at Enhanced, through the app's Try it (Write's own
code) on rig slot N (hidden, muted). One scene a boot, from the menu opened in attract:

Action only chooses, as a new card has it:
    a  Start on the closed CO-OP PLAY: a co-op game in the default style, no card at ball 1
    b  Action opens CO-OP PLAY, a flipper steps, Action chooses, Start begins what was chosen
    c  Start on the closed TEAM PLAY: 2 VS 2 in the default style
    d  Start on the closed GAME MODES, whose Start list names a mode: that mode
Action set to "Also starts games":
    e  Action opens CO-OP PLAY and Action on the version shown begins it

Saved in <out>: steps.txt (what mode.log said after every press), mode.log and a frame a step.
"""
import json
import os
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2004_rig as Q  # noqa: E402
from proof_pr101_rig import ACTION, CARD, RIGHT, START  # noqa: E402

P, REPO, say = Q.P, Q.REPO, Q.say
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2444").replace("PAD-1668", "PAD-2444").replace("PAD-2253", "PAD-2444").replace(
    "    tilt) ",
    "    stop)    PAD_SLOT=%(slot)s PAD_LABEL=PAD-2444 bash killgame.sh 2>&1 | tail -3 ;;\n"
    "    tilt) ")
if "--card" in sys.argv:
    CARD = sys.argv[sys.argv.index("--card") + 1]
CHARS = [{"name": "ALPHA", "ability": "longer_save"}, {"name": "BRAVO", "ability": "none"}]


def main():
    out, slot = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--slot") + 1]
    do = sys.argv[sys.argv.index("--do") + 1]
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import (block_modes as BM, coop_play as CP, practice_menu as PM,
                                                 service_menu as SM, video_mode_build as VMB)
    rig = P.Rig(slot, out)
    say("clear:", rig("stop").strip()[-200:])
    scratch = P.rig_scratch.make("pr113rig-")
    project = os.path.join(scratch, "Godzilla LE 1.17 Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    CP.save(project, True)
    CP.save_characters(project, {"pick": True, "list": CHARS})
    SM.save(project, {"on": ["mode_select", "alt_style"], "values": {"alt_style": 3}})
    tree = PM.load(project)
    modes = next(n for n in tree if n["name"] == "GAME MODES")
    modes["start"] = "mode:" + modes["items"][3]["orig"]
    PM.save(project, tree, from_map=True)
    PM.save_options(project, action="start" if do == "e" else "pick")
    names = [n["name"] for n in PM.load(project)]
    say("map:", names, "- GAME MODES starts", modes["start"])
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
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2444", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0"})
    api, state = P.webui_shot.api, P.webui_shot.state
    steps = open(os.path.join(out, "steps.txt"), "w", encoding="utf-8")

    def note(what, wait=0.8):
        time.sleep(wait)
        steps.write("== %s\n" % what)
        new = [ln.strip()[-220:] for ln in rig.new_lines()]
        steps.writelines("   %s\n" % ln for ln in new)
        steps.flush()
        rig.shot(what.replace(" ", "_") + ".png")
        say("step:", what)
        return "\n".join(new)

    def menu(scene, name):
        """The menu open with its cursor on *name*."""
        rig("both", 1600)
        note("%s0 menu open" % scene, 1)
        for _ in range(names.index(name)):
            rig("press", RIGHT, 150)
            time.sleep(0.5)
        note("%s1 on %s" % (scene, name), 0.3)

    def play(scene, switch, what):
        rig("press", switch, 150)
        note("%s5 %s" % (scene, what), 2)
        for k in range(3):
            note("%s6 ball 1 %d" % (scene, k), 4)
    try:
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        t0, last, ts, asked = time.time(), None, {}, 0.0
        while time.time() - t0 < 1500:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%4ds tryit %s" % (time.time() - t0, now))
                last = now
            if now[0] in ("live", "ended", "failed"):
                break
            if now[0] in (None, "idle") and time.time() - asked > 15:
                asked = time.time()
                say("tryit asked:", api(url, "modes.tryit"))
            time.sleep(2)
        if ts.get("state") != "live":
            return 1
        P.wait_line(rig, r"armed", 180, [])
        time.sleep(8)
        for _ in range(3):
            rig("coin")
        note("00 attract")
        menu(do, {"c": "TEAM PLAY", "d": "GAME MODES"}.get(do, "CO-OP PLAY"))
        if do in "be":
            rig("press", ACTION, 150)
            note(do + "2 Action opened it")
            rig("press", RIGHT, 150)
            note(do + "3 stepped")
        if do == "b":
            rig("press", ACTION, 150)
            note("b4 Action chose it")
        if do == "e":
            play(do, ACTION, "Action on the version")
        else:
            play(do, START, "Start")
        say("done")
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
        except Exception as e:                            # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("stop:", rig("stop").strip()[-200:])           # Try it leaves its game up: this slot's alone
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main())
