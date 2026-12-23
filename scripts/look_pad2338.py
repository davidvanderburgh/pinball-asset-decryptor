"""PAD-2338: look at and measure the live page of a run scripts/rig_pad2338.py keeps up.

    python scripts/look_pad2338.py <run dir> <what> [args]

shots <artifacts>    after_blocks-watch.png (blocks lit), after_blocks-paused.png (stopped before a block)
motion <artifacts>   the frames of after_blocks-watch-motion.gif, taken while ramps are made, at real speed
measure              switch press -> block lit on the page, over 8 presses; the variable's value beside the game's
steps                Pause, 30 s, Step x5 (which block each stops at), Resume; the mode's clock and the game's health
"""
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LEFT, RIGHT = 73, 81          # Godzilla's ramps (as proof_pad2078_rig.py)
RUN = json.load(open(os.path.join(sys.argv[1], "live.json"), encoding="utf-8"))
URL, SLUG = RUN["url"], RUN["slug"]

# every glow the page starts, with the time of it
SPY = """(() => { window.__glow = []; const was = Element.prototype.animate;
  Element.prototype.animate = function (k, o) { const p = this.getAttribute && this.getAttribute('data-bk-path');
    if (p && o && o.duration === 600) window.__glow.push([p, Date.now()]); return was.call(this, k, o); }; })()"""


def rig(*args):
    r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", RUN["helper"]] + [str(a) for a in args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    return (r.stdout or "") + (r.stderr or "")


def watch():
    return (webui_shot.state(URL).get("modes") or {}).get("watch") or {}


def brief(w):
    return {k: w.get(k) for k in ("paused", "stepping", "held", "on", "secs", "vars", "timers", "stale", "absent") if k in w}


def until(what, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        w = watch()
        if what(w):
            return w
        time.sleep(.05)
    return watch()


def ramp(sw, ms=60):
    return rig("press", sw, ms)


def start_mode():
    """RAMP RUSH running: the left ramp three times."""
    for _ in range(6):
        if watch().get("on"):
            return
        ramp(LEFT)
        time.sleep(1.2)
    print("on:", brief(until(lambda w: w.get("on"), 5)))


def page_of(p, motion=False, size=(1440, 900)):
    b = p.chromium.launch(channel="msedge")
    page = b.new_page(viewport={"width": size[0], "height": size[1]})
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
    page.add_init_script(SPY)
    page.goto(URL + ("&motion=1" if motion else ""))
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_selector(".bk-watch", timeout=30000)
    page.evaluate("document.querySelector('.bk-vars').scrollIntoView({block: 'start'})")
    page.wait_for_timeout(500)
    return b, page


def main():
    from playwright.sync_api import sync_playwright
    what = sys.argv[2]
    with sync_playwright() as p:
        b, page = page_of(p, motion=what == "motion")
        try:
            globals()["do_" + what](page)
            print("page errors:", page.errors)
        finally:
            b.close()


def do_shots(page):
    out = sys.argv[3]
    start_mode()
    t = threading.Thread(target=ramp, args=(RIGHT,))
    n = page.evaluate("window.__glow.length")
    t.start()
    page.wait_for_function("window.__glow.length > %d" % n, timeout=15000)
    page.screenshot(path=os.path.join(out, "after_blocks-watch.png"))
    t.join()
    page.click(".bk-watch button:has-text('Step')")
    time.sleep(.3)
    ramp(RIGHT)
    print(brief(until(lambda w: w.get("held"))))
    page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(out, "after_blocks-paused.png"))
    page.click(".bk-watch button:has-text('Resume')")
    print(brief(until(lambda w: not w.get("paused"))))


def do_measure(page):
    """The press is timed on the rig's own clock by swpoke's start; WSL's and Windows' clocks are compared first."""
    start_mode()
    skew = []
    for _ in range(3):
        a = time.time()
        g = float(subprocess.run(["wsl", "-d", "PAD-Runtime", "--", "date", "+%s.%N"], capture_output=True, text=True).stdout)
        skew.append((g - (a + time.time()) / 2, time.time() - a))
    print("clock difference, and its round trip:", ["%.3f %.3f" % s for s in skew])
    took = []
    for i in range(8):
        start_mode()
        page.evaluate("window.__glow.length = 0")
        t = threading.Thread(target=ramp, args=(RIGHT,))
        a = time.time()
        t.start()
        page.wait_for_function("window.__glow.some(([p]) => p.startsWith('scripts/3'))", timeout=15000)
        lit = page.evaluate("window.__glow.find(([p]) => p.startsWith('scripts/3'))[1]") / 1000
        t.join()
        took.append(lit - a)
        print("press command to light %.0f ms" % (1000 * took[-1]), "lit:", sorted({g[0] for g in page.evaluate("window.__glow")}),
              "vars", watch().get("vars"), "shown", page.inner_text(".bk-vt-row .bk-now"), flush=True)
        time.sleep(1)
    print("worst %.0f ms, best %.0f ms (with starting the press through wsl.exe)" % (1000 * max(took), 1000 * min(took)))


def do_steps(page):
    start_mode()
    print("before pause", brief(watch()))
    page.click(".bk-watch button:has-text('Pause')")
    print("paused", brief(until(lambda w: w.get("paused"))))
    time.sleep(float(sys.argv[3]) if len(sys.argv) > 3 else 30)
    print("still", brief(watch()))
    held = []
    page.click(".bk-watch button:has-text('Step')")
    time.sleep(.3)
    ramp(RIGHT)
    for _ in range(5):
        w = until(lambda w: w.get("paused") and w.get("held"), 40)
        held.append((w.get("held"), w.get("secs"), (w.get("vars") or {}).get("combo")))
        outlined = page.evaluate("[...document.querySelectorAll('[data-bk-held]')].map((e) => e.getAttribute('data-bk-path'))")
        print("held", held[-1], "outlined", outlined, "says", page.inner_text(".bk-watch [role=status]"), flush=True)
        was = w.get("held")
        page.click(".bk-watch button:has-text('Step')")
        until(lambda w: w.get("held") != was, 3)
    print("last", brief(until(lambda w: w.get("held"), 40)))
    page.click(".bk-watch button:has-text('Resume')")
    print("resumed", brief(until(lambda w: not w.get("paused"))))
    time.sleep(3)
    print("3 s on", brief(watch()))


if __name__ == "__main__":
    main()
