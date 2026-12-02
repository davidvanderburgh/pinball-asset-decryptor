"""PAD-1801 emulator proof: while a video mode waits for the ball (PAD-1785) the player is shown where to shoot it - a
light pattern of its own on the scoop's inserts and the mode's HUD object (its title, SHOOT THE SCOOP), no banner
unless the mode asks for one, all of it gone the moment the play starts. On top of PAD-1785's proof (below), each wait
must log the cue (the pattern on the scoop inserts, the HUD object up, no banner) and the play's start must log it
ending; the rig shot of the wait is the picture.

PAD-1785's proof: a video mode started with the ball rolling waits for the ball before it takes the flippers -
Godzilla LE 1.16 on a rig slot of its own, hidden and muted, the project built and booted by Try it.

    python scripts/proof_pad1785_rig.py <out dir> --slot N

The project is PAD-1668's (scripts/pad1668_project.py) with its start shot moved from the right scoop to the Maser
target: the target is a shot the ball rolls off, as David's mystery award from the flashing maser shot was. For each
recording in turn the ball is plunged and the Maser target pressed, then:
  "scoop": the play must say it waits for the ball, and not take the screen (no screen game, no engine step) for 6 s
           with the ball in play; then the right scoop is made: the scoop holds the ball for it and the play starts
           there ("held in the scoop");
  "lane":  the play waits as above; then the ball drains: the video mode's ball save serves it to the shooter lane
           and the play starts there ("in the shooter lane").
Both plays must end as the native run of their recording does (steps, hash): the wait does not change the play.
Saved in <out>: rig shots, mode.log, result.json.
"""

import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad1668_rig as P  # noqa: E402

P.RIG_HELPER = P.RIG_HELPER.replace("PAD-1668", "PAD-1801").replace(
    '    modelog) cat',
    '    modelog) bash riglock.sh use %(slot)s PAD-1801 video-mode-wait proof >/dev/null 2>&1; cat')
REPO, VIDEO, say = P.REPO, P.VIDEO, P.say
_SEEN = set()


def wait_line(rig, pat, seconds, keep):
    """The first line not matched before that matches pat within seconds: (line, match) or (None, None). Every line
    read goes in keep first (two lines of one read both count, PAD-1668's reader stops at the first)."""
    t0 = time.time()
    while True:
        for ln in keep:
            m = re.search(pat, ln)
            if m and ln not in _SEEN:
                _SEEN.add(ln)
                return ln, m
        if time.time() - t0 >= seconds:
            return None, None
        new = rig.new_lines()
        keep += new
        if not new:
            time.sleep(2)
CARD, VER, LABEL = P.CARDS["godzilla"][:3]
SHOT, MASER, SCOOP, SCOOP_MS = "Maser target", 48, 53, 2500


def waits(rig, lines, got, replay):
    """The Maser target with the ball in play: the play begins and waits, the screen not taken for 6 s."""
    for f in (".replay", ".start", ".stop"):
        rig("rm", VIDEO + f)
    rig.put(replay, VIDEO + ".replay")               # read when the play begins: its steps from when it starts
    got["plunge"] = rig("plunge").strip()[-120:]
    time.sleep(4)
    rig("press", MASER, 150)
    ln, _m = wait_line(rig, r"vm %s: begins .*|vm %s: not started.*" % (VIDEO, VIDEO), 60, lines)
    got["begin"] = ln and ln[-240:]
    ln, _m = wait_line(rig, r"vm %s: waits for the ball .*|vm %s: the play starts .*" % (VIDEO, VIDEO), 20, lines)
    got["waits"] = ln and ln[-240:]
    say(got["run"], "begin:", got["begin"], "|", got["waits"])
    time.sleep(6)
    rig.shot("rig_%s_waiting.png" % got["run"])
    lines += rig.new_lines()
    after = lines[[i for i, x in enumerate(lines) if got["waits"] and got["waits"] in x][-1] + 1:] if got["waits"] else []
    got["took_the_screen_while_rolling"] = [x[-200:] for x in after if re.search(
        r"the other modes of ours paused \(bits|the play starts|END steps", x)]
    got["prompt"] = [x[-200:] for x in after if re.search(
        r"vm %s: (while it waits for the ball: [1-9]\d* scoop insert\(s\) run its light pattern: .*; its HUD object shows; "
        r"no banner|its HUD object is up while it waits)" % VIDEO, x)]
    return bool(got["waits"] and "waits for the ball" in got["waits"] and not got["took_the_screen_while_rolling"])


def play(rig, run, r, how, out):
    got = {"run": run, "how": how}
    rig.put(r["inputs"], VIDEO + ".inputs")
    tmp = os.path.join(out, "tmp_" + run)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "replay"), "w", newline="\n") as f:
        f.write("seed 1 level 0 offset 0\n")
    lines = []
    rig.new_lines()
    got["waited_ok"] = waits(rig, lines, got, os.path.join(tmp, "replay"))
    if how == "scoop":
        rig("press", SCOOP, SCOOP_MS)
    else:
        got["drain"] = rig("drain").strip()[-120:]
    ln, m = wait_line(rig, r"vm %s: the play starts (\d+) ms after it began - screen game bits (0x\w+), the ball (.*)"
                      % VIDEO, 60, lines)
    got["starts"] = ln and ln[-240:]
    got["held"] = m and m.group(3)
    say(run, "starts:", got["starts"])
    time.sleep(6)
    rig.shot("rig_%s_playing.png" % run)
    ln, m = wait_line(rig, r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \((.*)\)", 600, lines)
    if m:
        got["end"] = {"steps": m.group(1), "hash": m.group(2), "outcome": m.group(3), "score": m.group(4), "why": m.group(5)}
    got["same_as_native"] = bool(m) and m.group(2) == r["end"]["hash"] and m.group(1) == r["end"]["steps"]
    say(run, "END", got.get("end"), "same as native:", got["same_as_native"])
    rig("rm", VIDEO + ".replay")
    ln, _m = wait_line(rig, r"video mode %s is over: played (-?\d+).*" % VIDEO, 30, lines)
    got["heard"] = ln and ln[-200:]
    time.sleep(2)
    for _ in range(6):                               # what the game serves for the multiball, launched
        rig("plunge")
        time.sleep(2)
    for _ in range(6):                               # drained one at a time until the multiball is over
        ln3, _m3 = wait_line(rig, r"multiball: ours is over|its multiball is over|END \((.*)\): \d+ scores", 3, lines)
        if ln3:
            break
        rig("drain")
        time.sleep(6)
    got["lines"] = [x[-220:] for x in lines if re.search(r"vm %s|scoop|screen game|ball save|VIDEO SCOOP" % VIDEO, x)][-40:]
    want = "held in the scoop" if how == "scoop" else "in the shooter lane"
    got["prompt_down"] = [x[-200:] for x in lines if re.search(r"vm %s: (the scoop cue ends|its HUD object comes down)" % VIDEO, x)]
    got["ok"] = bool(got["waited_ok"] and len(got["prompt"]) >= 2 and len(got["prompt_down"]) >= 2 and got["held"] == want and got["same_as_native"] and got["heard"]
                     and "played 1" in got["heard"])
    time.sleep(10)
    for _ in range(3):                               # the ball the multiball left home: the next ball lights the shot
        rig("drain")
        time.sleep(3)
    time.sleep(10)
    return got


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1801, not %r" % slot)
        return 2
    os.makedirs(out, exist_ok=True)
    result = {"card": LABEL, "start_shot": SHOT}
    rig = P.Rig(slot, out)
    scratch = P.rig_scratch.make("pad1801rig-")
    project = os.path.join(scratch, "%s Extract" % LABEL)
    os.makedirs(os.path.join(project, "modes"))
    P.PROJ.make(project, SHOT, media=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, video_mode_build as VMB
    BM.save(project, P.PROJ.BLOCKS, BM.load(project, P.PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VER}, f)
    runs = P.recordings(project, out)
    result["native"] = {k: {"end": v["end"], "pays": v["pays"]} for k, v in runs.items()}
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1801.py")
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
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1801",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = P.webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    rc = 1
    try:
        api, state = P.webui_shot.api, P.webui_shot.state
        api(url, "ui.pick_manufacturer", "stern")
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
        api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (state(url).get("modes", {}) or {}).get("tryit") or {}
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
        time.sleep(90)
        for _ in range(6):
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            time.sleep(25)
            if re.search(r"in_game 0 -> 1", rig("modelog")):
                break
            time.sleep(30)
        result["game_started"] = bool(re.search(r"in_game 0 -> 1", rig("modelog")))
        result["plays"] = {}
        for run, how in (("both", "scoop"), ("one", "lane")):
            result["plays"][run] = play(rig, run, runs[run], how, out)
            say(run, "ok:", result["plays"][run]["ok"])
        rc = 0 if all(p["ok"] for p in result["plays"].values()) else 1
        return rc
    finally:
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            api(url, "ui.select_tab", "emulate")
            st = state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")
        say("DONE rc=%s" % rc)


if __name__ == "__main__":
    sys.exit(main() or 0)
