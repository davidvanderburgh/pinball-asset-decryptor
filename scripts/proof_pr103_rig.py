"""PR #103 (PAD-2262) emulator proof: a card written with the start menu a project has by itself, Godzilla LE 1.17.

    python scripts/proof_pr103_rig.py <out> --slot N [--early]

Practice Mode ticked and no layout saved, through the app's Try it (Write's own code) on rig slot N (hidden, muted):
the menu must step STANDARD, COMPETITION, CHALLENGE, GAME MODES and round, and Start on CHALLENGE must begin a game.
--early: nothing switched on, with CO-OP PLAY, GAME MODES, the Split Flipper Battle and King of the Monsters Time Attack
put on the map from Not used: only the Time Attack may be listed beside the game's three, and Start on it must begin.

Saved in <out>: steps.txt (what mode.log said after every press), mode.log, layout.json and a frame per step.
"""
import json
import os
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2004_rig as Q  # noqa: E402
from proof_pr101_rig import ACTION, CARD, RIGHT, START  # noqa: E402,F401

P, REPO, say = Q.P, Q.REPO, Q.say
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2262").replace("PAD-2253", "PAD-2262")


def main():
    out, slot = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--slot") + 1]
    early = "--early" in sys.argv
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import (block_modes as BM, practice_menu as PM, service_menu as SM,
                                                 video_mode_build as VMB)
    rig = P.Rig(slot, out)
    scratch = P.rig_scratch.make("pr103rig-")
    project = os.path.join(scratch, "Godzilla LE 1.17 Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    SM.save(project, {"on": [] if early else ["mode_select"], "values": {}})
    if early:                                             # as the map saves it: boxes moved over from Not used
        dock = PM.load_unused(project)
        moved = [dict(n) for n in dock if n["name"] not in ("FLIPPER TECHNIQUES", "TEAM PLAY")]
        for n in moved:
            n.pop("auto", None)
        PM.save(project, PM.load(project) + moved, [n for n in dock if n.get("name") in ("FLIPPER TECHNIQUES", "TEAM PLAY")],
                from_map=True)
    with open(os.path.join(out, "layout.json"), "w", encoding="utf-8") as f:
        json.dump({"map": [n["name"] for n in PM.load(project)], "off": [n["name"] for n in PM.load_unused(project)]}, f, indent=1)
    say(open(os.path.join(out, "layout.json"), encoding="utf-8").read())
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
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2262", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0"})
    api, state = P.webui_shot.api, P.webui_shot.state
    steps = open(os.path.join(out, "steps.txt"), "w", encoding="utf-8")

    def note(what, wait=1.0):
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
        time.sleep(15)
        for _ in range(3):
            rig("coin")
        note("00 attract")
        rig("both", 1600)
        note("01 menu open", 2)
        for k in range(1, 6):                             # four entries: the fourth press is past the last
            rig("press", RIGHT, 150)
            note("1%d right" % k, 0.8)
        for _ in range(2 if early else 1):                # on to the Time Attack / CHALLENGE
            rig("press", RIGHT, 150)
            time.sleep(0.8)
        note("20 on the pick")
        rig("press", START, 200)
        note("21 started", 12)
        rig("plunge")
        note("22 in play", 8)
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
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main())
