"""PAD-1835 emulator proof: a video mode that opens with a clip, started from Godzilla's right scoop, while the game
plays its own scoop award clip on the one video surface - then the play's total on its last frame at its end.

    python scripts/proof_pad1835_rig.py <out dir> --slot N

The project is PAD-1668's (scripts/pad1668_project.py: SCOOP RAID from the right scoop) with the opening clip kept:
intro clip -> the chase (survive 20 s) -> the charge (lost: nothing is pressed) -> the end. On a real card, hidden and
muted, a game is started, the ball plunged and the scoop switch pressed. Saved in <out>: mode.log (the play's lines),
rig shots (rig_clip_*.png while the opening clip plays, taken by the game's
clip 65 ms in by the rig instrument clipsteal_test_mode.c and played again, rig_total_*.png on the total) and result.json.
"""
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402
import pad1668_project as PROJ  # noqa: E402
import proof_pad1668_rig as P  # noqa: E402

VIDEO = PROJ.VIDEO
CARD, VER, LABEL, SHOT, SW, PRESS_MS = P.CARDS["godzilla"]
say = P.say
STEAL = ("intro6", 65)            # the game's start film, 65 ms into ours (David's machine: Advance_Tanks4 at 65 ms)


class Rig(P.Rig):
    def __init__(self, slot, out):
        super().__init__(slot, out)
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write((P.RIG_HELPER % {"slot": slot, "rig": P.win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
                    .replace("PAD_LABEL=PAD-1668", "PAD_LABEL=PAD-1835"))


def make_project(project):
    PROJ.make(project, SHOT, media=True)
    path = os.path.join(project, "modes", VIDEO, "video_mode.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    doc["assets"]["clips"] = [{"id": "intro", "file": "clips/intro.mp4"}]
    doc["flow"]["start"] = "c_intro"
    doc["flow"]["cards"].insert(0, {"id": "c_intro", "card": "clip", "clip": "intro", "then": "c_chase"})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    from pinball_decryptor.plugins.stern import block_modes as BM, video_mode_build as VMB
    # the rig instrument: the game's own clip takes our opening clip STEAL_MS in (clipsteal.arm)
    cs = os.path.join(project, "modes", "clipsteal")
    os.makedirs(cs)
    shutil.copy(os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "clipsteal_test_mode.c"),
                os.path.join(cs, "clipsteal.c"))
    BM.save(project, PROJ.BLOCKS, BM.load(project, PROJ.BLOCKS))
    VMB.refresh(project, log=say)


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1835, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    result = {"card": LABEL}
    rig = Rig(slot, out)
    scratch = rig_scratch.make("pad1835rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    os.makedirs(os.path.join(project, "modes"))
    make_project(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VER}, f)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1835.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(P.LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": CARD, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1835",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if (ts.get("state") or "") != "live":
            return 2
        result["card_files"] = rig("ls")
        time.sleep(90)
        for _ in range(4):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            time.sleep(25)
            if re.search(r"in_game 0 -> 1", rig("modelog")):
                break
            time.sleep(30)
        result["game_started"] = bool(re.search(r"in_game 0 -> 1", rig("modelog")))
        for f in (".replay", ".inputs", ".start", ".stop"):
            rig("rm", VIDEO + f)
        arm = os.path.join(out, "clipsteal.arm")
        with open(arm, "w", newline="\n") as f:
            f.write("%s %d\n" % STEAL)
        rig.put(arm, "clipsteal.arm")
        rig.new_lines()
        rig("plunge")
        time.sleep(4)
        rig("press", SW, PRESS_MS)
        lines = []
        ln, m = P.wait_line(rig, r"vm %s: begins .*|vm %s: not started.*" % (VIDEO, VIDEO), 60, lines)
        result["begin"] = ln
        say("begin:", ln)
        if ln and "not started" not in ln:
            for k in range(4):                        # the opening clip (2 s long): it should be on the glass, not black
                rig.shot("rig_clip_%d.png" % k)
            ln, m = P.wait_line(rig, r"vm %s: the play is over .*|vm %s: no total on the glass.*" % (VIDEO, VIDEO),
                                240, lines)
            result["over"] = ln
            say("over:", ln)
            for k in range(3):
                rig.shot("rig_total_%d.png" % k)
            P.wait_line(rig, r"vm %s: paid .*" % VIDEO, 30, lines)
            time.sleep(3)
            rig.shot("rig_after_total.png")
        full = rig("modelog")
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(full)
        result["lines"] = [x[-260:] for x in full.splitlines()
                           if re.search(r"vm %s|clip|VIDEO SCOOP|SCREENGAME|screen|clipsteal" % VIDEO, x, re.I)][-120:]
        return 0
    finally:
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main() or 0)
