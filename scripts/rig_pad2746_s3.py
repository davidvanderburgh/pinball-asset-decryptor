"""PAD-2746 emulator proof on Stern Spike 3: a changed Blocks mode goes into the game Try it is running.

    python scripts/rig_pad2746_s3.py <out dir> <raw card> <version> --shot "<a shot of the card's port>" --switch "<its switch>"
                                     [--shots <folder for the page's pictures>] [--slot N]

The app from this tree on scratch settings, hidden and muted, on a rig slot of its own. Nothing of the runtime is asked
directly: what is checked is what the Modes tab shows (its Try it line and the blocks that light up)."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

os.environ.setdefault("PAD_WHO", "PAD-2746")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proof_pad2392 as PP  # noqa: E402
import rig_pad2392 as R  # noqa: E402

webui_shot, say, arg = R.webui_shot, R.say, R.arg
WHAT = "a changed Blocks mode into the running game"


def program(shot, big, points):
    """The watch proof's mode; its run ends by itself after 12 s, so a change that waits for it can go in."""
    p = dict(json.loads(json.dumps(PP.PROGRAM).replace("SHOT", shot)), name="WATCH PROOF")
    p["scripts"][1]["do"][0]["value"] = PP.num(big)
    p["scripts"][2]["do"][1]["then"][0]["points"] = PP.num(points)
    p["scripts"][2]["do"].append({"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "count"},
                                                      "b": PP.num(12)}, "then": [{"op": "end_mode"}], "else": []})
    return p


def main():
    out, card, ver = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    if os.path.realpath(card).upper().startswith("D:"):
        sys.exit("refused: %s is on D:, which is failing" % card)
    os.makedirs(out, exist_ok=True)
    shot, switch = arg("--shot"), arg("--switch")
    slot = arg("--slot")
    m = re.search(r"slot=([1-5])", R.riglock("take", *(["--slot", slot] if slot else ["--any"]), R.WHO, WHAT))
    if not m:
        print("refused: no rig slot")
        return 2
    slot = m.group(1)
    say("slot", slot)
    done = threading.Event()

    def keep():
        while not done.wait(60):
            R.riglock("use", slot, R.WHO, WHAT)
    threading.Thread(target=keep, daemon=True).start()
    os.environ.update(PAD_SLOT=slot, PAD_LABEL=R.WHO, PAD_TICKET="", PAD_HIDDEN="1", PAD_AUDIO="0")
    scratch = R.rig_scratch.make("PAD-2746-s3-")
    project = os.path.join(scratch, "Live Extract")
    os.makedirs(project)
    from pinball_decryptor.plugins.stern import block_modes as BM
    from pinball_decryptor.webui import emulate_core as EC
    slug = BM.new_blocks_mode(project, "WATCH PROOF", program=BM.normalize(program(shot, -7, 1000)))[0]
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(R.LAUNCHER % R.REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "emulate_card": card,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(out, "tmp")
    os.makedirs(tmp, exist_ok=True)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "", "PAD_SLOT": slot,
        "PAD_TICKET": "", "PAD_LABEL": R.WHO, "PAD_HIDDEN": "1", "PAD_AUDIO": "0"})
    bad = ["it did not get to the end"]
    tool = R.runtime(EC.spike3_watch_cmd(int(slot)))       # the app's rigs are in PAD-Runtime
    tool = tool[:tool.index("--watch")]                     # ... s3launch.sh, as the app calls it
    folder = tool[-1].rsplit("/", 1)[0]

    def rig(*args, wait=120):
        try:
            return subprocess.run(tool[:-2] + list(args), capture_output=True, text=True, timeout=wait,
                                  stdin=subprocess.DEVNULL, errors="replace").stdout
        except subprocess.TimeoutExpired:
            return ""

    def press(name):
        rig("python3", folder + "/s3press.py", "sw", slot, name, "200")

    def pid():
        return rig("python3", "-c", "import sys; sys.path.insert(0, %r); import s3keys; print(*s3keys.game_pids(%s))"
                   % (folder, slot)).strip()

    def modes():
        return webui_shot.state(url).get("modes") or {}

    def line():
        return str(modes().get("tryit_line"))

    def watch():
        return modes().get("watch") or {}

    def brief(w):
        return {k: w.get(k) for k in ("on", "state", "vars")}

    def until(fn, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if fn():
                return True
            time.sleep(0.05)
        return False

    def told(words, seconds):
        return until(lambda: words in line(), seconds)

    def check(what, ok, seen=""):
        if not ok:
            bad.append(what)
        print("%s  spike 3: %s  %s" % ("PASS" if ok else "FAIL", what, seen), flush=True)
        return ok

    def save(big, points, **more):
        webui_shot.api(url, "modes.blocks_save", slug, BM.normalize(dict(program(shot, big, points), **more)))
        return time.time()

    def again():
        until(lambda: not watch().get("on"), 30)
        for _ in range(8):
            press(switch)
            if until(lambda: watch().get("on") and (watch().get("vars") or {}).get("count", 0) >= 1, 5):
                break
        return watch()

    def picture(more=""):
        art = arg("--shots")
        if not art:
            return
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1440, "height": 1100})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); "
                                 "localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(3000)
            page.screenshot(path=os.path.join(art, "after_game_change_spike3%s.png" % more))
            b.close()

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        webui_shot.api(url, "modes.select", slug, "code")
        say("try it:", webui_shot.api(url, "modes.tryit"))
        last, end = None, time.time() + 2700
        early = False
        while time.time() < end:
            now = ((modes().get("tryit") or {}).get("state"), line()[:200])
            if now != last:
                say(*now)
                last = now
            if now[0] == "starting" and not early:          # saved while it boots: it goes in once the game is up
                early = True
                save(-8, 1000)
                say("changed while the game starts")
            if now[0] in ("live", "failed", "ended"):
                break
            time.sleep(1)
        if not check("the game is up with the mode", last[0] == "live", last):
            return 1
        check("changed while it was starting: it goes in by itself", told("are in the running game", 400), line())
        # every boot of a card opens Guided Setup, which takes the coins and Start until it is left
        say("setup:", rig("python3", folder + "/s3press.py", "guided", slot, wait=90).strip()[-60:])
        said = rig("bash", "-c", "set -a; ATTRACT_WAIT=40; . %s/proofs/titles/%s.env; PROOF=game HOLD=1; bash %s/proofs/play.sh %s 2>&1"
                   % (folder, arg("--title", "fallout_le"), folder, slot), wait=420)
        say("play:", "\n".join(said.strip().splitlines()[-8:])[:900])
        was = pid()
        w = again()
        check("the mode starts, with the rules changed during the boot", w.get("on") and w["vars"].get("big") == -8, brief(w))
        t = save(42, 5000)
        check("changed during a run: it waits for the end of it", told("as soon as its run is over", 30),
              "%.1f s, %s" % (time.time() - t, line()))
        picture()
        t2 = time.time()
        check("it goes in when the run is over", told("are in the running game", 30), "%.1f s more" % (time.time() - t2))
        w = again()
        check("the next run has the new rules", (w.get("vars") or {}).get("big") == 42, brief(w))
        until(lambda: not watch().get("on"), 30)
        time.sleep(2)
        t = save(43, 6000)
        until(lambda: "are in the running game" not in line(), 3)
        check("changed between runs: it goes in at once", told("are in the running game", 30), "%.1f s" % (time.time() - t))
        for n in range(10):
            t = save(100 + n, 7000 + 10 * n)
            time.sleep(0.25)
        check("ten changes in a row", until(lambda: "are in the running game" in line() and watch().get("state") != "stale", 60),
              "%.1f s after the last" % (time.time() - t))
        time.sleep(3)
        w = again()
        check("the game has the last of them", (w.get("vars") or {}).get("big") == 109, brief(w))
        webui_shot.api(url, "modes.blocks_save", slug, BM.normalize(dict(program(shot, 109, 7090), seconds=45)))
        said = told("start again, because", 20)
        say("the mode's seconds changed:", said, line())
        check("it is the same game all along", was and pid() == was, "pid %s, %s" % (was, pid()))
        bad.pop(0)
    finally:
        done.set()
        try:
            shutil.copy(os.path.join(cfg, "logs", "session.log"), os.path.join(out, "session.log"))
            with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
                f.write(rig("cat", "/var/tmp/pad-s3/slot%s/connectivity.up/dump/mode.log" % slot))
        except OSError:
            pass
        subprocess.run(R.runtime(EC.spike3_stop_cmd(int(slot))), capture_output=True, stdin=subprocess.DEVNULL)
        proc.terminate()
        time.sleep(2)
        shutil.rmtree(tmp, ignore_errors=True)
        say(R.riglock("release", slot, R.WHO).strip()[-120:])
        print("spike3: %s" % ("ALL GOOD" if not bad else "FAILED: %s" % bad), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
