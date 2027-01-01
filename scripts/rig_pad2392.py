"""PAD-2392 emulator proof: a Blocks mode watched in the app on another maker's emulator.

    python scripts/rig_pad2392.py <game> <out dir> [--slot N] [--frozen 60] [--shots <artifacts dir>]

Serves the app from this tree on scratch settings, presses Try it on the watched mode of proof_pad2392.py, plays the
game until the mode runs, and checks the Modes tab's strip: blocks, values, Pause for a minute, Resume, Step. Then it
closes the app and lets proof_pad2392.drive() ask the emulator's helper directly, on the game the app left running.
Hidden and muted, on a rig slot of this ticket's own.

With --live the strip is left alone and the mode is changed while the game runs (PAD-2746): during a run, between runs,
ten times in a row, and in a way only a fresh start can take.
"""
import glob
import importlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, REPO]
import proof_pad2392 as PP  # noqa: E402
import rig_scratch  # noqa: E402
import webui_shot  # noqa: E402
from proof_pad1030_rig import LAUNCHER  # noqa: E402

IMAGES = os.environ.get("PAD_IMAGES") or r"C:\Users\david\Documents\development\pinball-asset-decryptor\images"
# maker, port, stock file, coin, start, the switches a ball needs to get going, the shot, its switch
GAMES = {
    "dune": ("bof", "dune-2026.11.10", r"BoF\dune.fun"),
    "winchester": ("bof", "winchester-2026.04.29", r"BoF\winchester.fun"),
    "alien": ("pb", "alien-4.1.2", r"Pinball Brothers\pbap412.upd"),
    "predator": ("pb", "predator-1.0.1", r"Pinball Brothers\pbpp_predator_game_1_0_1.upd"),
    "beetlejuice": ("spooky", "beetlejuice-2026.09.15.11", r"Spooky\v2026.09.15.11.beetlejuice"),
    "halloween": ("spooky", "halloween_78-1.18.1", r"Spooky\code_H78.pkg"),
    "looney": ("spooky", "legends_of_tera-2025.10.08", r"Spooky\2025.10.08.looney"),
    "wonka": ("jjp", "Wonka-v03.03", r"JJP\Wonka-v03.03.iso"),     # needs its own purple USB key
    "gnr": ("jjp", "GunsNRoses-v03.03", r"JJP\GunsNRoses-v03.03.iso"),       # the same: its own key
    "rick": ("spooky", "rick_and_morty-2022.09.02", r"Spooky\rm-gamecode-20220902.pkg"),
    "houdini": ("ap", "houdini-21.10.25", r"AP\houdini-gamecode_21.10.25.pkg"),                   # PAD-2427
    "tbl": ("dp", "big_lebowski-1.15", r"Dutch Pinball\TBL-v1.15.zip"),      # and --image <a machine's disk image>
}
HELPER = {"rick": "proc/blkwatch.sh"}       # a game of the maker's older kind has a helper of its own
MAKER = {   # state/rpc prefix, plugin's mode module, emulator core, modes folder env, page state
    "bof": ("bof", "bof.custom_modes", "emulate_bof_core", "PAD_BOF_MODES_DIR"),
    "pb": ("pb", "pb.custom_modes", "emulate_pb_core", "PAD_PB_MODES_DIR"),
    "spooky": ("spk", "spooky.custom_modes", "emulate_spooky_core", "PAD_SPOOKY_MODES_DIR"),
    "jjp": ("jjp", "jjp.custom_modes", "emulate_jjp_core", "PAD_JJP_MODES_DIR"),
    "ap": ("apm", "ap", "emulate_ap_core", "PAD_AP_MODES_DIR"),
    "dp": ("dpm", "dp", "emulate_dp_core", "PAD_DP_MODES_DIR"),
}
# The JJP rig's own driver plays the ball (it stays, so the ball does too) and presses the shot.
JJP_STEPS = """autodrain 0
wait installed: 400
wait game state 2 -> 4 300
sleep 30
press dswitch_coin_1
press dswitch_coin_1
sleep 1
press dswitch_start
wait game state \\d+ -> 5 90
sleep 3
plunge
sleep 4
press SHOT
sleep 3
press SHOT
sleep 900
"""
T0 = time.time()


def say(*a):
    print("%5.0fs " % (time.time() - T0), *a, flush=True)


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


LOCK = "spike2_emu/riglock.sh"
WHO = os.environ.get("PAD_WHO") or "PAD-2392"          # the ticket the rig slot is taken for


def linux(path):
    return "/mnt/" + path[0].lower() + path[2:].replace("\\", "/")


DISTRO = "PAD-Runtime"             # where the app runs its rigs, a Jersey Jack one apart


def riglock(*args):
    d = linux(REPO) + "/tools/" + LOCK
    return subprocess.run(["wsl", "-d", DISTRO, "-u", "root", "--", "bash", d] + list(args),
                          capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout


def runtime(cmd):
    """The app runs its rigs in PAD-Runtime (it says so to every wsl.exe it starts); a script has to ask for it."""
    return [cmd[0], "-d", DISTRO] + cmd[1:] if "-d" not in cmd[:3] else cmd


def pick(ids, *names):
    """The first switch of the port one of these patterns names -> (name, number)."""
    for n in names:
        for k, v in ids.items():
            if re.fullmatch(n, k, re.I):
                return k, v
    return None, None


def main():
    game, out = sys.argv[1], os.path.abspath(sys.argv[2])
    maker, label, stock = GAMES[game]
    ns, plugin, core, env_name = MAKER[maker]
    if maker == "jjp":
        global LOCK, DISTRO
        LOCK, DISTRO = "jjp_emu/jjplock.sh", "Ubuntu"
    stock = os.path.join(IMAGES, stock)
    os.makedirs(out, exist_ok=True)
    slot = arg("--slot")
    if not slot:
        m = re.search(r"slot=(\d+)", riglock("take", "--any", WHO, "watch a Blocks mode"))
        slot = m.group(1) if m else ""
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: no rig slot for", WHO)
        return 2
    say(game, "slot", slot)
    done = threading.Event()

    def keep():
        while not done.wait(60):
            if maker != "jjp":              # a JJP rig is held for as long as its game runs
                riglock("use", slot, WHO, "watch a Blocks mode")
    threading.Thread(target=keep, daemon=True).start()

    scratch = rig_scratch.make("pad2392rig-")
    modes_dir = os.path.join(scratch, "modes")
    own = {env_name: modes_dir, "PAD_SLOT": slot, "PAD_LABEL": WHO, "PAD_TICKET": "", "PAD_HIDDEN": "1",
           "PAD_AUDIO": "0"}
    os.environ.update(own)
    if maker in ("ap", "dp"):
        from pinball_decryptor.plugins import proc_modes
        M = proc_modes.maker(plugin)
    else:
        M = importlib.import_module("pinball_decryptor.plugins." + plugin)
    C = importlib.import_module("pinball_decryptor.webui." + core)
    port = json.load(open(glob.glob(os.path.join(REPO, "tools", "*", "**", "ports", label + ".json"), recursive=True)[0],
                          encoding="utf-8"))
    ids = port.get("switch_ids") or {k: -1 for k in port["switches"]}
    coin, start = pick(ids, r"coin_?1", r"coin_?2", r"coin(_drop|left)?", r"credit1")[1], pick(ids, r"start(_?button)?")[1]
    launch = pick(ids, r"launch(_?ball)?(_?button)?")[1]
    shot, shot_sw = pick(ids, arg("--shot", "-"), r"left_?inlane", r"left_?orbit(_made)?", r"left_ramp.*", r"pit_wall.*")
    if maker == "jjp":
        shot = arg("--shot", "switch_target_tv")
    if shot is None:                                   # no plain switch named: a shot of the port's own list
        shot, shot_sw = arg("--shot"), int(arg("--shot-switch", "-1"))
    say("coin", coin, "start", start, "launch", launch, "shot", shot, shot_sw)
    if "--live" in sys.argv:                # a run ends by itself, so a change that waits for it can go in
        PP.PROGRAM["scripts"][2]["do"].append({"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {
            "k": "var", "name": "count"}, "b": PP.num(12)}, "then": [{"op": "end_mode"}], "else": []})
    if maker == "jjp":                      # saved as its editor does: the C++ its blocks make goes beside it
        folder = M.title_dir(label)
        for f in glob.glob(os.path.join(folder, "*.mode")):
            os.remove(f)
        PP.write_mode(folder, shot, PP.MODE.replace("seconds = 0", "seconds = 600") + "code = watch_proof\n")
        M.save_blocks(label, "watch_proof.mode", json.load(open(os.path.join(folder, "watch_proof.blocks.json"))))
        say("check:", M.check(label)[1] or "no problems")
    else:
        PP.write_mode(M.title_dir(label, seed=False), arg("--shot") or shot)

    settings, launcher = os.path.join(scratch, "settings.json"), os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=dict(
        own, PYTHONPATH=site.getusersitepackages(), PAD_UI_NO_RIG=""))
    kind = {"kind": C.kind_of(stock)} if maker == "pb" else {}
    flags = subprocess.CREATE_NO_WINDOW

    def rig(*args, seconds=60):
        cmd = runtime(C.rig_cmd_root(*[str(a) for a in args], **kind))
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds,
                           stdin=subprocess.DEVNULL, creationflags=flags)
        return ((r.stdout or "") + (r.stderr or "")).strip()

    def tap(sw, ms):
        """A switch by its number, as the port has it; the Dutch Pinball rig's own numbers are others, so by name."""
        if maker != "dp":
            return rig("ctl.sh", "tap", sw, ms)
        name = next(k for k, v in ids.items() if v == sw)
        cmd = ["wsl", "-d", DISTRO, "-u", "root", "--", "env", "PAD_SLOT=" + slot, "python3",
               linux(REPO) + "/tools/dp_emu/sw.py", name, "tap", str(ms)]
        return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=flags).stdout

    def tab(name):
        return webui_shot.state(url).get(name, {}) or {}

    def watch():
        return tab("modes").get("watch") or {}

    def until(what, seconds):
        t = time.time()
        while time.time() - t < seconds:
            w = watch()
            if what(w):
                return w
            time.sleep(0.05)
        return None

    bad, feeder = [], []

    def check(what, ok, seen=""):
        print("%s  app: %s  %s" % ("PASS" if ok else "FAIL", what, seen), flush=True)
        if not ok:
            bad.append(what)
        return ok

    def brief(w):
        return {k: (w or {}).get(k) for k in ("on", "paused", "held", "vars", "timers")}

    def play():
        """A coin, Start, a ball in play, and the shot until the mode runs."""
        if maker == "jjp":
            steps = os.path.join(out, "steps.txt")
            with open(steps, "w", encoding="utf-8", newline="\n") as f:
                steps_text = JJP_STEPS
                if "--live" in sys.argv:            # one more run of the mode every 20 s
                    steps_text = JJP_STEPS[:JJP_STEPS.index("press SHOT")] + "press SHOT\nsleep 20\n" * 60
                f.write(steps_text.replace("SHOT", shot))
            with open(os.path.join(out, "drive.log"), "w") as f:
                feeder.append(subprocess.Popen(
                    ["wsl", "-d", DISTRO, "-u", "root", "--", "env", "PAD_SLOT=" + slot, "PAD_LABEL=" + WHO,
                     "python3", linux(REPO) + "/tools/jjp_emu/jjpdrive.py", linux(steps)],
                    stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags))
            return bool(until(lambda w: w.get("on"), 420))
        end = time.time() + 240
        n = 0
        while time.time() < end:
            if n % 8 == 0:
                board = re.sub(r"\s+", " ", rig("ctl.sh", "state"))
                say("board", board[:160])
                if "not running" in board:
                    return False
                for _ in range(4):
                    if coin is not None:
                        tap(coin, 150)
                        time.sleep(0.4)
                tap(start, 200)
                time.sleep(8)
            if maker != "dp":
                say("plunge", rig("ctl.sh", "plunge")[:80])
            if launch is not None:
                tap(launch, 200)
            if maker == "dp":                           # its ball leaves by the lane's own switch
                time.sleep(1)
                tap(ids["shooterLaneExit"], 150)
            time.sleep(4)
            for _ in range(3):
                tap(shot_sw, 100 if maker == "dp" else 60)
                if until(lambda w: w.get("on"), 1.5):
                    return True
            n += 1
        return False

    try:
        api = webui_shot.api
        api(url, "ui.pick_manufacturer", maker)
        api(url, "ui.set", "extract", "input", stock)
        if maker == "dp":
            api(url, "ui.set", "emulate_dp", "img", arg("--image"))
        if maker == "jjp":
            api(url, "ui.select_tab", "modes")
            time.sleep(2)
            api(url, "modes.jjp_set_iso", stock)
        api(url, "ui.select_tab", "modes")
        time.sleep(3)
        api(url, "modes.%s_open" % ns, "watch_proof.mode")
        if maker == "jjp":
            try:
                api(url, "modes.jjp_build_code")
            except Exception as e:                              # noqa: BLE001
                say("build:", e)
            t = time.time()
            while M.code_stale(label) and time.time() - t < 300:
                time.sleep(1)
            time.sleep(2)
            say("built" if not M.code_stale(label) else "NOT BUILT")
        if arg("--before"):                 # the same mode in an app without the strip (a copy of these scripts there)
            shots(url, arg("--before"), game, api, "before_%s-watch.png")
            return 0
        api(url, "modes.%s_try" % ns)
        up = time.time() + 1500
        last = None
        while time.time() < up and not watch().get("heard"):
            e = tab("emulate_" + maker)
            now = [str(e.get(k))[:110] for k in ("up", "busy", "label", "hint", "note", "status") if e.get(k)]
            if now != last:
                say("emulate", now)
                last = now
            if watch() and not watch().get("absent") and e.get("up"):
                break
            time.sleep(2)
        say("watch", brief(watch()), "log:", (tab("modes").get("log") or "")[-200:])
        api(url, "ui.select_tab", "modes")
        run_id = open(glob.glob(os.path.join(scratch, "**", "watch.id"), recursive=True, include_hidden=True)[0]).read().strip()
        if not check("the mode starts and is seen running", play(), brief(watch())):
            say(rig("status.sh")[:600])
            return 1
        if "--live" in sys.argv:
            live(types.SimpleNamespace(**dict(locals(), game=game, say=say, arg_shot=arg("--shot") or shot)))
            say("ALL GOOD" if not bad else "FAILED: %s" % bad)
            return 1 if bad else 0
        time.sleep(3)
        w0 = watch()
        w1 = until(lambda w: (w.get("vars") or {}).get("count", 0) > w0["vars"]["count"], 5)
        check("blocks light and the variable changes", w1 and len(w1["ran"]) >= 4 and w1["vars"]["big"] == -7,
              (w1 or w0).get("ran"))
        shots(url, arg("--shots"), game, api)
        api(url, "modes.watch_pause")
        held = until(lambda w: w.get("paused"), 5)
        time.sleep(0.5)
        w0 = watch()
        say("paused", brief(w0))
        time.sleep(float(arg("--frozen", "60")))
        w1 = watch()
        check("Pause: nothing moved for %s s" % arg("--frozen", "60"), held and w1["vars"] == w0["vars"]
              and w1["timers"] == w0["timers"] and w1["ran"] == w0["ran"], brief(w1))
        t = time.time()
        api(url, "modes.watch_resume")
        w2 = until(lambda w: w["vars"]["count"] >= w1["vars"]["count"] + 2, 10)
        check("Resume: it goes on, the timer where it was", w2 and
              w1["timers"]["fuse"] - w2["timers"]["fuse"] <= time.time() - t + 2, brief(w2))
        held = []
        for _ in range(4):
            was = watch().get("held")
            api(url, "modes.watch_step", )
            w = until(lambda w: w.get("held") and w["held"] != was, 6)
            held.append((w or {}).get("held"))
            time.sleep(0.3)
        check("Step stops before each next block", None not in held and len(set(held)) == 4, held)
        shots(url, arg("--shots"), game, api, "after_%s-stopped.png")
        api(url, "modes.watch_resume")
        w = watch()
        check("Resume after Step", until(lambda x: x["vars"]["count"] >= w["vars"]["count"] + 2, 8))
        if maker == "ap":                       # its playfield window has a Pause of its own (PAD-2427)
            rig("ctl.sh", "pause", "1")
            w = until(lambda x: x.get("paused"), 5)
            time.sleep(5)
            x = watch()
            check("the window's Pause shows in the app", w and x["vars"] == w["vars"] and x["timers"] == w["timers"], brief(x))
            api(url, "modes.watch_resume")
            check("and the app's Resume lets it go on",
                  until(lambda y: not y.get("paused") and y["vars"]["count"] >= x["vars"]["count"] + 2, 8), brief(watch()))
        api(url, "modes.watch_pause")
        until(lambda w: w.get("paused"), 5)
        say("closing the app while the game is paused")
        proc.terminate()
        proc.wait(20)
        time.sleep(3)
        for what, ok, seen in PP.drive(runtime(C.rig_cmd_root(HELPER.get(game, "blkwatch.sh"), run_id, **kind)), "watch_proof", 10, 60):
            if not ok:
                bad.append(what)
        say("ALL GOOD" if not bad else "FAILED: %s" % bad)
        return 1 if bad else 0
    finally:
        done.set()
        for f in feeder:
            f.kill()
        if proc.poll() is None:
            proc.terminate()
        if "--keep" not in sys.argv:
            say("stop", rig("stop.sh", seconds=120)[-160:])
            riglock("release", slot, WHO)


def live(r):
    """The mode is changed while its game runs, as the block editor's save does it. *r*: main()'s own names."""
    def program(big, points, **more):
        p = json.loads(json.dumps(PP.PROGRAM).replace("SHOT", r.arg_shot))
        p["scripts"][1]["do"][0]["value"] = PP.num(big)
        p["scripts"][2]["do"][1]["then"][0]["points"] = PP.num(points)
        return dict(p, **more)

    def save(*a, **k):
        r.api(r.url, "modes.%s_blocks_save" % r.ns, "watch_proof.mode", program(*a, **k))
        return time.time()

    def note():
        return ((r.tab("modes").get("live_change") or {}).get("text")) or ""

    def told(words, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if words in note():
                return True
            time.sleep(0.05)
        return False

    class Since(float):
        """When a game started; the same one within a few seconds (ps counts whole ones)."""
        def __eq__(self, other):
            return isinstance(other, float) and abs(self - other) < 4

        def __ne__(self, other):
            return not self == other

    def pid():
        if r.maker == "jjp":                    # its status.sh names no pid, but how long the game has been up
            m = re.search(r"\bgame_uptime_s=([1-9]\d*)", r.rig("status.sh"))
            return Since(time.time() - int(m.group(1))) if m else ""
        m = re.search(r"\bpid=(\d+)", r.rig("status.sh"))
        return m.group(1) if m else ""

    def again():
        """One more run of the mode -> what the page knows of it a moment later."""
        r.until(lambda w: not w.get("on"), 30)
        if r.maker == "jjp":                    # its driver presses the shot by itself
            return r.until(lambda w: w.get("on") and (w.get("vars") or {}).get("count", 0) >= 1, 45) or {}
        for _ in range(3):
            r.tap(r.shot_sw, 100 if r.maker == "dp" else 60)
            if r.until(lambda w: w.get("on"), 1.5):
                break
        if not r.watch().get("on"):
            r.play()
        return r.until(lambda w: w.get("on") and (w.get("vars") or {}).get("count", 0) >= 1, 20) or {}

    was = pid()
    r.say("game pid", was, "board", re.sub(r"\s+", " ", r.rig("ctl.sh", "state"))[:300] if r.maker != "jjp" else "")
    if "--control" in sys.argv:                 # the same plays with nothing changed: is a fault the change's or the game's?
        for n in range(6):
            w = again()
            r.check("run %d with nothing changed" % (n + 2), w.get("on") and pid() == was, r.brief(w))
        return
    t = save(42, 5000)
    r.check("changed during a run: it waits for the end of it", told("as soon as its run is over", 20),
            "%s (%.1f s)" % (note(), time.time() - t))
    end = time.time()
    r.check("it goes in when the run is over", told("are in the running game", 20), "%.1f s, %s" % (time.time() - t, note()))
    r.check("the run was not cut short", time.time() - end > 3, "%.1f s more" % (time.time() - end))
    live_shot(r)
    w = again()
    r.check("the next run has the new rules", (w.get("vars") or {}).get("big") == 42, r.brief(w))
    r.until(lambda w: not w.get("on"), 30)
    t = save(43, 6000)
    told("on their way", 1)
    r.check("changed between runs: it goes in at once", told("are in the running game", 20), "%.1f s" % (time.time() - t))
    for n in range(10):
        t = save(100 + n, 7000 + 10 * n)
        time.sleep(0.25)
    time.sleep(1)
    r.check("ten changes in a row", told("are in the running game", 30), "%.1f s after the last" % (time.time() - t))
    time.sleep(3)
    w = again()
    r.check("the game has the last of them", (w.get("vars") or {}).get("big") == 109, r.brief(w))
    r.api(r.url, "modes.%s_set" % r.ns, "seconds", "45")
    r.check("what only a fresh start can take says so", told("start again, because", 20), note())
    live_shot(r, "-restart")
    now = pid()
    if now != was:
        r.say("status", re.sub(r"\s+", " ", r.rig("status.sh"))[:900])
    r.check("it is the same game all along", was and now == was, "pid %s, %s" % (was, now))


def live_shot(r, more=""):
    """The Modes tab with the line that says what became of the change."""
    art = arg("--shots")
    if not art:
        return
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        page = b.new_page(viewport={"width": 1440, "height": 1100})
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); "
                             "localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(r.url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.wait_for_selector(".live-change", timeout=30000)
        page.evaluate("document.querySelector('.live-change').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(1000)
        page.screenshot(path=os.path.join(art, "after_game_change_%s%s.png" % (r.game, more)))
        b.close()


def shots(url, art, game, api, name="after_%s-watch.png"):
    """The Modes tab while the mode runs (a still and the frames of a GIF at real speed), or stopped before a block."""
    if not art:
        return
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        page = b.new_page(viewport={"width": 1440, "height": 1500})
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); "
                             "localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(url + "&motion=1")
        page.wait_for_function("window.__padReady === true", timeout=60000)
        first = "[data-bk-path]" if name.startswith("before") else ".bk-watch"
        page.wait_for_selector(first, timeout=30000)
        page.evaluate("document.querySelector('.bk-vars').scrollIntoView({block: 'start'})")   # the live values
        page.wait_for_timeout(1300)
        page.screenshot(path=os.path.join(art, name % game))
        if name == "after_%s-watch.png":
            d = os.path.join(art, "frames_" + game)
            os.makedirs(d, exist_ok=True)
            t0, times = time.time(), []
            while time.time() - t0 < 6:
                times.append(time.time() - t0)
                page.screenshot(path=os.path.join(d, "%03d.png" % len(times)))
            json.dump(times, open(os.path.join(d, "times.json"), "w"))
        b.close()


if __name__ == "__main__":
    sys.exit(main())
