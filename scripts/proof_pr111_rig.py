"""PR #111 (PAD-2417) emulator proof: CO-OP PLAY starts on one Action, and a start menu opened again at once is PAD's.

    python scripts/proof_pr111_rig.py <out> --slot N [--card image.raw] [--swap]

Godzilla LE 1.17 with co-op play and Practice Mode ticked and no layout saved, through the app's Try it (Write's own
code) on rig slot N (hidden, muted). In attract the menu is opened, closed with BACK at its top and opened again inside a
second (sooner each time until the log says so): PAD's menu must show every time. Then one Action on CO-OP PLAY must begin co-op's game. Run it from
a tree of main for the before. A tree whose port says `value challenge_menu_frame_entry 1` stands in for the builds where
PAD's entry shares STANDARD's index (Avengers 1.12, Foo Fighters 1.05).

--swap proves the go-back words instead: SWAP TEXT is on for the menu's first folder and off for its second. Each is
opened for about 7 s, four frames: only the first may say how to go back.

Saved in <out>: steps.txt (what mode.log said after every press), mode.log, layout.json, modeselect.cfg and a frame a step.
"""
import json
import os
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import proof_pad2004_rig as Q  # noqa: E402
from proof_pr101_rig import ACTION, CARD, LEFT, RIGHT  # noqa: E402

P, REPO, say = Q.P, Q.REPO, Q.say
P.RIG_HELPER = P.RIG_HELPER.replace("PAD-2004", "PAD-2417").replace("PAD-2253", "PAD-2417").replace(
    "    tilt) ",
    "    again)   python3 swpoke.py %d 1300 & python3 swpoke.py %d 1300; wait; sleep ${2:-0.1}; python3 swpoke.py %d 150 ;;\n"
    "    stop)    PAD_SLOT=%%(slot)s PAD_LABEL=PAD-2417 bash killgame.sh 2>&1 | tail -3 ;;\n"
    "    tilt) " % (RIGHT, LEFT, ACTION))
if "--card" in sys.argv:
    CARD = sys.argv[sys.argv.index("--card") + 1]


def main():
    out, slot = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--slot") + 1]
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, REPO)
    from pinball_decryptor.plugins.stern import (block_modes as BM, coop_play as CP, practice_menu as PM,
                                                 service_menu as SM, video_mode_build as VMB)
    rig = P.Rig(slot, out)
    say("clear:", rig("stop").strip()[-200:])
    scratch = P.rig_scratch.make("pr111rig-")
    project = os.path.join(scratch, "Godzilla LE 1.17 Extract")
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, "Right scoop", media=False)
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    SM.save(project, {"on": ["mode_select"], "values": {}})
    CP.save(project, True)
    folders = [n["name"] for n in PM.load(project) if n["kind"] == "folder"][:2]
    if "--swap" in sys.argv:
        tree = PM.load(project)
        next(n for n in tree if n["name"] == folders[0])["alt"] = True
        PM.save(project, tree, from_map=True)
        say("SWAP TEXT on:", folders[0], "- off:", folders[1])
    with open(os.path.join(out, "layout.json"), "w", encoding="utf-8") as f:
        json.dump({"map": [[n["name"], n["kind"], len(n.get("items") or [])] for n in PM.load(project)], "off": [n["name"] for n in PM.load_unused(project)]}, f, indent=1)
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
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2417", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0"})
    api, state = P.webui_shot.api, P.webui_shot.state
    steps = open(os.path.join(out, "steps.txt"), "w", encoding="utf-8")

    def note(what, wait=1.0):
        time.sleep(wait)
        steps.write("== %s\n" % what)
        new = [ln.strip()[-220:] for ln in rig.new_lines()]
        steps.writelines("   %s\n" % ln for ln in new)
        steps.flush()
        rig.shot(what.replace(" ", "_") + ".png")
        say("step:", what)
        return "\n".join(new)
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
        rig("both", 1600)
        note("01 menu open", 2)
        if "--swap" in sys.argv:
            names = [n["name"] for n in PM.load(project)]
            for name in folders:                          # a menu each: its own countdown closes it after about 8 s
                if name != folders[0]:
                    rig("both", 1600)
                    note("menu open for %s" % name, 1)
                for _ in range(names.index(name)):
                    rig("press", RIGHT, 150)
                    time.sleep(0.6)
                rig("press", ACTION, 150)
                for k in range(4):
                    note("%s open %d" % (name, k), 0.6)
                time.sleep(12)
                note("%s timed out" % name)
            return 0
        # BACK at the top closes it, Action opens it again: sooner each time, until it is soon enough to be taken for the
        # menu already arranged (under a second). Too soon and the closing menu takes the Action, a game begins: run again
        for k, gap in enumerate((0.6, 0.5, 0.4, 0.3, 0.2, 0.1), 1):
            rig("again", gap)
            seen = note("1%d closed and opened again" % k, 1.5)
            if "the start menu closes" not in seen:
                say("the menu did not close: a flipper hold cut short by a busy PC proves nothing, run it again")
                return 1
            if "opened again at once" in seen:
                break
        else:
            say("never opened again inside a second: the fix was not reached, which proves nothing (a tree without it ends here)")
            return 1
        first = [n["name"] for n in PM.load(project)].index("CO-OP PLAY")
        for _ in range(first):
            rig("press", RIGHT, 150)
            time.sleep(0.8)
        rig("press", RIGHT, 150)                          # TEAM PLAY, a folder: open and out again, the same menu
        time.sleep(0.8)
        rig("press", ACTION, 150)
        note("17 TEAM PLAY opened", 0.8)
        rig("both", 1300)
        note("18 out of it", 0.5)
        rig("press", LEFT, 150)
        note("19 on CO-OP PLAY", 0.5)
        rig("press", ACTION, 150)
        if "CO-OP PLAY" not in note("20 one Action on CO-OP PLAY", 2):
            say("Action did not land on CO-OP PLAY: run it again")
            return 1
        note("21 after it", 6)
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
