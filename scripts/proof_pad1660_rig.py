"""PAD-1660 emulator proof: a video mode played inside a real game, start to finish, frame for frame with the app.

    python scripts/proof_pad1660_rig.py <out dir> --slot N --card godzilla|xmen [--minutes 10] [--skip-app]

The worked example, Night Harbour, with its original placeholder art, sounds and clips (scripts/pad1660_runs.py makes
it, its two recordings and their native ENDs in <out>/../runs). The app is served headless from this tree on rig slot
N (never David's own), hidden and muted, on a scratch project of the card's:

 1. the app's player (Edge, Playwright): each recording replayed, cut at each chosen step, its stage shot
    (app_<run>_<step>.png), and replayed whole (its hash must be the native's);
 2. Try it builds the card (the video mode is carried as the build makes every code mode) and boots it; a game is
    started and its ball left in the shooter lane;
 3. the win and the loss: the recording put in /dump (night_harbour.replay / .inputs / .holds), Start mode now; at each
    chosen step the runtime holds and the rig's frame is shot (rig_<run>_<step>.png); its END must be the native's;
 4. a live play on the cabinet's buttons (vmdrive.py play): the engine is handed what was pressed; it ends by itself;
 5. the pinball game played on for --minutes (vmdrive.py playon): flippers back, balls launched and drained; the game's
    log over those minutes against the minutes before the mode (no Tech Alert, no ball search gone wrong);
 6. ended from outside: a tilt, the coin door's service menu, and a slam (the game's end) while the mode plays.

Saved in <out>: the shots, pairs_<run>_<step>.png (app | machine), mode.log, game.log (the slice), result.json.
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import pad1660_runs as RUNS  # noqa: E402
from proof_pad1030_rig import LAUNCHER, win_to_wsl  # noqa: E402

SLUG = RUNS.SLUG
CARDS = {
    "godzilla": (r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16", "Godzilla LE 1.16"),
    "xmen": (r"D:\Pinball\images\Stern\spike2\uncanny_xmen_pro-0_98_0.Release.16G.sdcard.raw", "0.98", "Uncanny X-Men Pro 0.98"),
}
RIG_HELPER = """#!/bin/bash
export PAD_SLOT=%(slot)s PAD_LABEL=PAD-1660 PAD_HOME=/mnt/wsl/paddata/spike2 HOME=/home/david
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
ROOT=$PAD_HOME/padslots/%(slot)s/root
CFG=$ROOT/dump/buttons.cfg                       # Try it puts it in /dump; a written card beside mode.so
[ -f "$CFG" ] || CFG=$ROOT/usr/local/padmode/buttons.cfg
case "$1" in
    shot)    bash glshot.sh "$2" ;;
    coin)    python3 plunge.py coin 8 ;;
    game)    python3 plunge.py game ;;
    plunge)  python3 plunge.py plunge ;;
    drain)   python3 plunge.py drain ;;
    modelog) cat "$ROOT/dump/mode.log" 2>/dev/null ;;
    gamelog) cat "$PAD_LOGDIR/gzwatch.log" 2>/dev/null | wc -c; tail -c +$(( ${2:-0} + 1 )) "$PAD_LOGDIR/gzwatch.log" 2>/dev/null ;;
    gamelogsize) stat -c %%s "$PAD_LOGDIR/gzwatch.log" 2>/dev/null || echo 0 ;;
    put)     cp "$2" "$ROOT/dump/$3" && chmod 666 "$ROOT/dump/$3" ;;
    rm)      rm -f "$ROOT/dump/$2" ;;
    touch)   touch "$ROOT/dump/$2" ;;
    ls)      ls -la "$ROOT/dump/" "$ROOT/usr/local/padmode/" 2>/dev/null | grep -E "night_harbour|buttons|mode|:$" ;;
    rules)   python3 modes/newbuild/sgdrive.py rules "$ROOT/dump/padled" 2>&1 | tail -3 ;;
    drive)   shift; python3 modes/newbuild/vmdrive.py "$1" "$CFG" "${@:2}" ;;
    ps)      ps -eo pid,etime,args | grep -E 'qemu|padglhost|watch.sh' | grep "padslots/%(slot)s" | grep -v grep | cut -c1-160 ;;
esac
"""
#: what in the game's own log would be a fault our holding of the game made
FAULT_RE = re.compile(r"tech.?alert|ball.?search|missing|stuck|not.?seen|flipper.*(fault|eos)|coil.*(fault|short)", re.I)


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Rig:
    def __init__(self, slot, out):
        self.slot, self.out = slot, out
        self.win = os.path.join(out, "pad1660_rig.sh")
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write(RIG_HELPER % {"slot": slot, "rig": win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
        self.sh = win_to_wsl(self.win)
        self.seen = 0

    def __call__(self, *args, timeout=180, tries=4):
        for _ in range(tries):
            try:
                r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", self.sh] + [str(a) for a in args],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                   env=dict(os.environ, MSYS_NO_PATHCONV="1"))
            except subprocess.TimeoutExpired:
                r = None
            if r is not None and "Wsl/Service" not in (r.stdout or "") + (r.stderr or "").replace(chr(0), ""):
                return (r.stdout or "") + (r.stderr or "")
            time.sleep(10)
        return "(WSL did not answer)"

    def put(self, path, name):
        return self("put", win_to_wsl(path), name)

    def shot(self, name):
        dst = os.path.join(self.out, name)
        self("shot", win_to_wsl(dst))
        return dst if os.path.isfile(dst) else None

    def log(self):
        return self("modelog")

    def new_lines(self):
        txt = self.log()
        lines = txt.splitlines()
        new = lines[self.seen:]
        self.seen = len(lines)
        return new


def app_frames(url, out, runs, rundir):
    """The app's player: each recording cut at each chosen step, its stage shot; then each whole (the verdict)."""
    from playwright.sync_api import sync_playwright
    res = {}
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        pg = b.new_page(viewport={"width": 1700, "height": 1100})
        pg.goto(url)
        pg.wait_for_function("window.__padReady === true", timeout=90000)
        webui_shot.api(url, "ui.select_tab", "vmodes")
        t0 = time.time()
        while time.time() - t0 < 60 and not (webui_shot.state(url).get("vmodes") or {}).get("modes"):
            time.sleep(0.5)
        webui_shot.api(url, "vmodes.select", SLUG)
        time.sleep(3)
        pg.click(".vm-page .pagehead button:has-text('Play')")
        pg.wait_for_selector(".vmp-stage canvas", timeout=30000)
        pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
        time.sleep(2)
        for run, r in runs.items():
            with open(os.path.join(rundir, r["inputs"]), "rb") as f:
                data = f.read()
            res[run] = {"steps": {}}
            for n in r["steps_chosen"] + [len(data)]:
                rec = {"data": base64.b64encode(data[:n]).decode("ascii"), "seed": 1, "level": 0, "card": -1,
                       "audio_offset": 0, "steps": n}
                if n == len(data):
                    rec["hash"] = r["end"]["hash"]
                pg.evaluate("r => { window.__vmPlayer.run.speed = 8; window.__vmPlayer.replay(r); }", rec)
                pg.wait_for_function("window.__vmPlayer.verdict()", timeout=600000)
                v = pg.evaluate("window.__vmPlayer.verdict()")
                time.sleep(0.5)
                if n == len(data):
                    res[run]["whole"] = {"verdict": v, "hash": pg.evaluate("window.__vmPlayer.hash()")}
                    continue
                path = os.path.join(out, "app_%s_%05d.png" % (run, n))
                pg.locator(".vmp-stage canvas").first.screenshot(path=path)
                res[run]["steps"][str(n)] = {"verdict": v, "hash": pg.evaluate("window.__vmPlayer.hash()")}
                say("app", run, n, v)
        b.close()
    return res


def wait_line(rig, pat, seconds, on_line=None):
    t0 = time.time()
    while time.time() - t0 < seconds:
        for ln in rig.new_lines():
            if on_line:
                on_line(ln)
            m = re.search(pat, ln)
            if m:
                return ln, m
        time.sleep(2)
    return None, None


def start_mode(rig, tries=4):
    """Start mode now (its own trigger, as tryit.sh start-code); a game first when the runtime says there is none."""
    ln = None
    for _ in range(tries):
        rig.new_lines()
        rig("touch", "night_harbour.start")
        ln, _m = wait_line(rig, r"vm night_harbour: (begins|not started)", 60)
        if ln and "begins" in ln:
            return ln
        say("start refused:", ln and ln[-90:], "- coin and Start:", rig("coin").strip()[-40:], rig("game").strip()[-90:])
        time.sleep(30)
    return ln


def play_replay(rig, url, run, r, rundir, out):
    for f in ("night_harbour.go", "night_harbour.start", "night_harbour.stop"):
        rig("rm", f)
    rig.put(os.path.join(rundir, r["inputs"]), "night_harbour.inputs")
    tmp = os.path.join(out, "tmp_%s" % run)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "replay"), "w", newline="\n") as f:
        f.write("seed 1 level 0 offset 0\n")
    with open(os.path.join(tmp, "holds"), "w", newline="\n") as f:
        f.write(" ".join(str(s) for s in r["steps_chosen"]) + "\n")
    rig.put(os.path.join(tmp, "replay"), "night_harbour.replay")
    rig.put(os.path.join(tmp, "holds"), "night_harbour.holds")
    got = {"held": [], "end": None, "begin": None}
    ln = start_mode(rig)
    got["begin"] = ln
    say(run, ln)
    if not ln or "not started" in ln:
        return got
    rig("rm", "night_harbour.replay")                 # the next play (a live one) must not replay it
    t0 = time.time()
    while time.time() - t0 < 900:
        ln, m = wait_line(rig, r"held at step (\d+)|END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \((.*)\)", 300)
        if not ln:
            break
        if m.group(1):
            n = int(m.group(1))
            time.sleep(1.5)                            # two of the machine's frames at least
            p = rig.shot("rig_%s_%05d.png" % (run, n))
            got["held"].append([n, bool(p)])
            say(run, "held at", n, "shot", bool(p))
            rig("rm", "night_harbour.go")
            rig("touch", "night_harbour.go")
        else:
            got["end"] = {"steps": m.group(2), "hash": m.group(3), "outcome": m.group(4), "score": m.group(5),
                          "why": m.group(6)}
            say(run, "END", got["end"])
            break
    for f in ("night_harbour.inputs", "night_harbour.holds", "night_harbour.go"):
        rig("rm", f)
    time.sleep(3)
    rig.shot("rig_%s_after.png" % run)
    return got


def door_probe(rig):
    """What the game does with the coin door's Service Select in a game: without the mode, then with it."""
    got = {}
    rig.shot("door_0_game.png")
    got["press_no_mode"] = rig("drive", "door", "select").strip()
    time.sleep(4)
    rig.shot("door_1_select_no_mode.png")
    rig.new_lines()
    rig("touch", "night_harbour.start")
    ln, _m = wait_line(rig, r"vm night_harbour: (begins|not started)", 60)
    got["mode_after_select"] = ln
    say("after Service Select, no mode:", ln)
    time.sleep(6)
    rig.shot("door_2_mode.png")
    for _ in range(8):
        rig("drive", "door", "back")
        time.sleep(1.5)
    rig.shot("door_3_backed_out.png")
    got["log"] = [x[-200:] for x in rig.new_lines() if "night_harbour" in x or "menu" in x.lower()][-20:]
    say(json.dumps(got)[:1500])
    return got


def pair(out, run, n):
    """app | machine, side by side, and how far apart they are (mean absolute difference over RGB at 680x384)."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    a = os.path.join(out, "app_%s_%05d.png" % (run, n))
    b = os.path.join(out, "rig_%s_%05d.png" % (run, n))
    if not (os.path.isfile(a) and os.path.isfile(b)):
        return None
    A = Image.open(a).convert("RGB").resize((680, 384), Image.LANCZOS)
    B = Image.open(b).convert("RGB")
    B = B.resize((680, 384), Image.LANCZOS)
    diff = ImageStat.Stat(ImageChops.difference(A, B)).mean
    W = Image.new("RGB", (680 * 2 + 12, 384 + 28), (20, 22, 26))
    W.paste(A, (0, 28))
    W.paste(B, (692, 28))
    d = ImageDraw.Draw(W)
    d.text((8, 7), "app's player, step %d" % n, fill=(230, 230, 230))
    d.text((700, 7), "machine (emulator), step %d" % n, fill=(230, 230, 230))
    W.save(os.path.join(out, "pair_%s_%05d.png" % (run, n)))
    return round(sum(diff) / 3.0, 2)


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    card_key = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else "godzilla"
    minutes = float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 10.0
    if slot not in ("1", "2", "3", "4", "5"):        # never the base rig (an empty or 0 slot is David's own)
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1660, not %r" % slot)
        return 2
    card, ver, label = CARDS[card_key]
    os.makedirs(out, exist_ok=True)
    rundir = os.path.join(os.path.dirname(out), "runs")
    if not os.path.isfile(os.path.join(rundir, "runs.json")):
        sys.argv = [sys.argv[0], rundir]
        RUNS.main()
    with open(os.path.join(rundir, "runs.json"), encoding="utf-8") as f:
        runs = json.load(f)
    result = {"card": label, "runs": {k: {"native": v["end"], "steps_chosen": v["steps_chosen"]} for k, v in runs.items()}}
    rig = Rig(slot, out)
    scratch = rig_scratch.make("pad1660rig-")
    project = os.path.join(scratch, "%s Extract" % label)
    os.makedirs(os.path.join(project, "modes"))
    shutil.copytree(os.path.join(rundir, "proj", "modes", SLUG), os.path.join(project, "modes", SLUG),
                    ignore=shutil.ignore_patterns("machine", "assets.json", SLUG + ".c"))
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    VMB.refresh(project, log=say)        # built here so the Modes tab lists it (Try it builds it again where it changed)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1660.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": card, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")      # a rig run is always muted
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1660",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        if "--skip-app" not in sys.argv:
            result["app"] = app_frames(url, out, runs, rundir)
            say("app frames:", json.dumps({k: v.get("whole") for k, v in result["app"].items()}))
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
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
        say("card files:", " ".join(x.split()[-1] for x in result["card_files"].splitlines() if "night_harbour" in x))
        time.sleep(90)
        result["ids"] = rig("drive", "ids").strip()
        say("switches:", result["ids"])
        result["rules_before"] = rig("rules").strip()
        log0 = int((rig("gamelogsize").strip() or "0").split()[-1])
        say("coin", rig("coin").strip()[-120:])
        say("game", rig("game").strip()[-200:])
        time.sleep(20)
        rig.shot("rig_game_before.png")
        log1 = int((rig("gamelogsize").strip() or "0").split()[-1])
        if "--door-probe" in sys.argv:
            result["door_probe"] = door_probe(rig)
            return 0
        result["plays"] = {}
        for run in (() if "--outside-only" in sys.argv else ("win", "loss")):
            result["plays"][run] = play_replay(rig, url, run, runs[run], rundir, out)
            e = result["plays"][run].get("end") or {}
            result["plays"][run]["same_as_native"] = bool(e) and e.get("hash") == runs[run]["end"]["hash"] \
                and e.get("steps") == runs[run]["end"]["steps"]
            result["plays"][run]["rules_after"] = rig("rules").strip()
        if "--outside-only" not in sys.argv:
            # the live play on the cabinet's buttons
            ln = start_mode(rig)
            say("live", ln)
            drive = rig("drive", "play", 40, timeout=400)
            live_lines = []
            ln, m = wait_line(rig, r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \((.*)\)", 600,
                              on_line=live_lines.append)
            result["live"] = {"begin": ln and ln[:200], "presses": len(drive.splitlines()),
                              "buttons_seen": [x.split("vm night_harbour: ")[-1] for x in live_lines if " buttons " in x][:40],
                              "clips": [x.split("vm night_harbour: ")[-1] for x in live_lines if " clip " in x],
                              "end": m and m.group(0)}
            say("live END", m and m.group(0))
            rig.shot("rig_live_after.png")
            result["rules_after_live"] = rig("rules").strip()
            # the pinball game plays on
            log2 = int((rig("gamelogsize").strip() or "0").split()[-1])
            say("playing on for %.0f minutes" % minutes)
            po = rig("drive", "playon", int(minutes * 60), timeout=int(minutes * 60) + 300)
            result["playon"] = po.splitlines()[-12:]
            rig.shot("rig_playon_after.png")
            log3 = int((rig("gamelogsize").strip() or "0").split()[-1])
            full = rig("gamelog", 0)
            body = full.split("\n", 1)[1] if "\n" in full else full
            with open(os.path.join(out, "game.log"), "w", encoding="utf-8") as f:
                f.write(body)
            raw = body.encode("utf-8", "replace")
            def faults(a, b):
                return [x for x in raw[a:b].decode("utf-8", "replace").splitlines() if FAULT_RE.search(x)]
            result["game_log"] = {"before_mode": faults(log0, log1)[-20:], "during_modes": faults(log1, log2)[-20:],
                                  "after_10_min": faults(log2, log3)[-30:], "bytes": [log0, log1, log2, log3]}
            say("faults after:", len(result["game_log"]["after_10_min"]), "during:", len(result["game_log"]["during_modes"]))
        # ended from outside
        result["outside"] = {}
        for how in ("tilt", "door", "slam"):
            ln = start_mode(rig)
            time.sleep(8)
            if how == "tilt":
                d = rig("drive", "tilt")
            elif how == "door":
                d = rig("drive", "door", "select")
            else:
                d = rig("drive", "slam")
            ln2, m = wait_line(rig, r"vm night_harbour: ended - (.*)", 60)
            time.sleep(4)
            rig.shot("rig_outside_%s.png" % how)
            result["outside"][how] = {"begin": ln and ln[-120:], "pressed": d.strip()[-200:], "ended": ln2 and ln2[-220:]}
            say("outside", how, ln2)
            if how == "door":
                for _ in range(6):
                    rig("drive", "door", "back")
                    time.sleep(1)
            if how == "tilt":
                time.sleep(5)
                rig("drain")
                time.sleep(15)
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig.log())
        result["pairs"] = {}
        for run in runs:
            for n in runs[run]["steps_chosen"]:
                result["pairs"]["%s_%d" % (run, n)] = pair(out, run, n)
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        say("pairs:", json.dumps(result["pairs"]))
        say("plays:", json.dumps({k: (v.get("end"), v.get("same_as_native")) for k, v in result["plays"].items()}))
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
