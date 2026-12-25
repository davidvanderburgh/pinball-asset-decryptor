r"""PAD-2464: a Godzilla game from the first coin to game over, played by a controller and nothing else.

    python scripts/shot_pad2464.py <app tree> <out dir> <card> <xinput dll> <sampler.py> --rig N

The app runs as it does for anyone, on scratch settings and a hidden, muted rig.  No real controller is needed: the DLL
(scripts/shot_pad2464_xinput.c, named to the app by PAD_XINPUT_DLL) reads a pad's state from a file this script writes,
and logs every rumble the app asks for.  Writes pictures of the card and of the game, a GIF of the card, and proof.log:
what was pressed, every switch the game then saw, every rumble, on one clock.
"""
import argparse
import json
import os
import shutil
import site
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2348 import LAUNCHER, save_gif  # noqa: E402

BITS = {"up": 1, "down": 2, "left": 4, "right": 8, "start": 16, "back": 32, "lb": 0x100, "rb": 0x200,
        "a": 0x1000, "b": 0x2000, "x": 0x4000, "y": 0x8000}
ms = lambda: int(time.time() * 1000)            # noqa: E731


def wsl(path):
    path = os.path.abspath(path).replace("\\", "/")
    return "/mnt/%s%s" % (path[0].lower(), path[2:])


def main():
    ap = argparse.ArgumentParser()
    for n in ("tree", "out", "card", "dll", "sampler"):
        ap.add_argument(n)
    ap.add_argument("--rig", required=True)
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    scratch = os.path.join(out, "scratch")
    shutil.rmtree(scratch, ignore_errors=True)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg)
    launcher, settings = os.path.join(scratch, "launcher.py"), os.path.join(scratch, "settings.json")
    padfile, rumble = os.path.join(scratch, "pad.txt"), os.path.join(scratch, "rumble.txt")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % os.path.abspath(a.tree))
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": a.card}, f)
    with open(os.path.join(cfg, "audio_ctl.json"), "w") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    open(rumble, "w").close()
    held, events, on = set(), [], [1]

    def pad():
        b = sum(BITS[c] for c in held if c in BITS)
        with open(padfile, "r+" if os.path.exists(padfile) else "w") as f:      # in place: never missing or empty
            f.write("%d %5d %3d %3d " % (on[0], b, 255 * ("lt" in held), 255 * ("rt" in held)))
    pad()

    def note(*x):
        events.append((ms(), " ".join(map(str, x))))
        print("%8.2f %s" % ((events[-1][0] - t0) / 1000.0, events[-1][1]), flush=True)

    t0 = ms()
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_NO_RIG": "", "PAD_UI_CAPTURE": "", "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": a.rig, "PAD_TICKET": "",
           "PAD_LABEL": "PAD-2464", "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_XINPUT_DLL": os.path.abspath(a.dll),
           "PAD_FAKE_PAD": padfile, "PAD_FAKE_RUMBLE": rumble}
    _p, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *x: webui_shot.api(url, m, *x)                                   # noqa: E731
    state = lambda: webui_shot.state(url).get("emulate") or {}                       # noqa: E731
    rig = wsl(os.path.join(a.tree, "tools", "spike2_emu"))
    # as the app starts a run in its own Linux (the "wsl.exe -d PAD-Runtime" line in its log)
    run = ["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "env", "HOME=/home/pad", "PAD_PIVOT=1",
           "PAD_HOME=/mnt/wsl/paddata/spike2", "PAD_SLOT=" + a.rig, "PAD_LABEL=PAD-2464"]
    seen, pong, clock = [], threading.Event(), [0.0]
    side = None

    def listen():
        for raw in side.stdout:
            ln = raw.decode("utf-8", "replace").strip()
            if ln.startswith("PONG"):
                _w, sent, there = ln.split()
                clock[:] = [int(there) - (int(sent) + ms()) / 2.0]
                pong.set()
            else:
                seen.append(ln)

    def shot(name):
        r = subprocess.run(run + ["bash", rig + "/glshot.sh", wsl(os.path.join(out, "game_%s.png" % name))],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        if r.returncode:
            note("NO PICTURE", r.stdout.decode("utf-8", "replace").strip()[-200:])
        note("PICTURE", name)

    booted, started = threading.Event(), False

    def keep():
        """A slot nobody uses for five minutes goes back to the pool, and a card copy can take longer."""
        while not booted.wait(60):
            subprocess.run(run + ["bash", rig + "/riglock.sh", "note", a.rig, "controller proof (card copy)"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=50)

    from playwright.sync_api import sync_playwright
    frames = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            ctx = browser.new_context(viewport={"width": 1400, "height": 1150}, reduced_motion="no-preference")
            page = ctx.new_page()
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); }"
                                 " catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "emulate")
            page.wait_for_timeout(4000)
            end = time.time() + 90                 # a rig handed over a moment ago: its last run has to be gone,
            while state().get("up"):               # or the one Start / Stop button would mean Stop
                if time.time() > end:
                    raise SystemExit("rig %s never came clean" % a.rig)
                page.wait_for_timeout(1000)
            note("CARD", (state().get("pad") or {}).get("text"))
            started = True
            api("emulate.toggle")
            threading.Thread(target=keep, daemon=True).start()
            end = time.time() + 1500               # the card may have to be copied in first, behind other copies
            while time.time() < end:
                s = state()
                if (s.get("boot") or {}).get("done") and (s.get("pad") or {}).get("live"):
                    break
                if (s.get("boot") or {}).get("failed"):
                    raise SystemExit("the boot failed: %s" % s["boot"].get("words"))
                page.wait_for_timeout(500)
            else:
                raise SystemExit("never ready: boot %s pad %s" % (s.get("boot"), (s.get("pad") or {}).get("text")))
            booted.set()
            note("BOOTED", s["pad"]["name"], s["pad"]["text"])
            # only now: before the boot there are the last run's blocks to read, and it would sit on those
            side = subprocess.Popen(run + ["bash", "-c", '. "%s/padpath.sh"; exec python3 -u "%s" "%s"' % (rig, wsl(a.sampler), rig)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            threading.Thread(target=listen, daemon=True).start()
            page.wait_for_timeout(25000)                       # the attract show has to be up before Start
            box = page.locator(".gpad")
            box.get_by_text("Change buttons").click()
            # B does nothing at first: the card gives it Tilt, which is what ends a ball for sure
            row = box.locator(".gpad-row").filter(has_text="B (Circle)")
            page.wait_for_timeout(300)
            api("emulate.pad_bind", "b", "tilt")
            page.wait_for_timeout(400)
            note("B IS NOW", row.inner_text().split("\n")[-1][:40])

            def press(*c, for_ms=140, then=500):
                held.update(c)
                pad()
                note("PRESS", *c)
                page.wait_for_timeout(for_ms)
                held.difference_update(c)
                pad()
                page.wait_for_timeout(then)

            for _ in range(5):
                pong.clear()
                side.stdin.write(b"%d\n" % ms())
                side.stdin.flush()
                pong.wait(3)
            note("CLOCKS APART", clock[0], "ms")
            for _ in range(3):
                press("back", then=2500)
            press("start", then=9000)
            shot("1_started")
            box.scroll_into_view_if_needed()
            for ball in (1, 2, 3):
                note("BALL", ball)
                press("a", then=5000)
                shot("ball%d" % ball)
                if ball == 1:
                    cdp = ctx.new_cdp_session(page)

                    def frame(ev):
                        frames.append((ev["metadata"]["timestamp"], ev["data"]))
                        cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
                    cdp.on("Page.screencastFrame", frame)
                    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 85, "everyNthFrame": 1})
                for c in (("lt",), ("rt",), ("lt",), ("lt", "rt"), ("left",), ("right",), ("x",), ("up",)):
                    press(*c, for_ms=260, then=420)
                if ball == 1:
                    cdp.send("Page.stopScreencast")
                    held.update(("lt",))
                    pad()
                    page.wait_for_timeout(500)
                    page.screenshot(path=os.path.join(out, "after_emulate-controller.png"))
                    save_gif(frames, box.bounding_box(), os.path.join(out, "after_emulate-controller-motion.gif"), width=640)
                    note("UNPLUGGED holding lt")
                    on[0] = 0
                    pad()
                    page.wait_for_timeout(1000)
                    held.clear()
                    on[0] = 1
                    pad()
                    while not (state().get("pad") or {}).get("name"):
                        page.wait_for_timeout(20)
                    note("PLAYING AGAIN")
                    page.wait_for_timeout(300)
                    for _ in range(12):
                        press("lt", for_ms=90, then=110)
                for c in ("left", "right", "up", "left"):
                    press(c, then=700)
                for _ in range(3):
                    press("b", then=4500)
                page.wait_for_timeout(4000)
                press("down", then=15000)
                shot("after_ball%d" % ball)
            page.wait_for_timeout(12000)
            shot("over")
            note("CARD", state()["pad"]["text"])
            api("emulate.toggle")
            page.wait_for_timeout(9000)
            browser.close()
    finally:
        booted.set()
        if side is not None:
            side.stdin.close()
        if started:                                 # refused by the rig itself when the slot is no longer ours
            subprocess.run(run + ["bash", rig + "/killgame.sh"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=120)
        if side is not None:
            side.kill()
        with open(rumble) as f:
            lines = [(int(x.split()[0]), "  RUMBLE low %3d%% high %3d%%" % tuple(int(v) * 100 // 65535 for v in x.split()[1:]))
                     for x in f if x.strip()]
        other = []
        for ln in list(seen):
            q = ln.split(None, 2)
            if q and q[0] in ("SW", "SHAKER"):
                other.append((int(int(q[1]) - clock[0]), "    %s %s" % (q[0], q[2])))
            else:
                other.append((0, "    " + ln))
        with open(os.path.join(out, "proof.log"), "w", encoding="utf-8") as f:
            for t, x in sorted(events + lines + other, key=lambda e: e[0]):
                f.write("%9.3f %s\n" % (max(0, t - t0) / 1000.0, x))
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
