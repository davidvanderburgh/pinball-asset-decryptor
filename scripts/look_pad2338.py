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


def fresh(page):
    """The mode ended and started again, so its timer is counting."""
    if watch().get("on"):
        page.click("button:has-text('End mode')")
        print("ended:", brief(until(lambda w: not w.get("on"), 15)))
    start_mode()


def page_of(p, motion=False, size=(1440, 1560)):
    b = p.chromium.launch(channel="msedge")
    page = b.new_page(viewport={"width": size[0], "height": size[1]})
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
    page.add_init_script(SPY)
    page.goto(URL + ("&motion=1" if motion else ""))
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_selector(".bk-watch", timeout=30000)
    if page.locator("button:has-text('Got it')").count():
        page.locator("button:has-text('Got it')").first.click()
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
    fresh(page)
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


def do_motion(page):
    """What the page shows while two ramps are made and one step is taken: pictures as fast as they come, each with its time."""
    from PIL import Image
    out, frames, times = sys.argv[3], [], []
    fresh(page)
    page.wait_for_timeout(1500)
    box = page.locator(".bk-watch").bounding_box()
    clip = {"x": box["x"] - 8, "y": 250, "width": min(1000, 1440 - box["x"] + 8), "height": 1060}
    def tap(word):              # from inside the page: a mouse click would hold the recording up for half a second
        page.evaluate("(w) => [...document.querySelectorAll('.bk-watch button')].find((b) => b.textContent.includes(w)).click()", word)
    cues = [(.5, lambda: threading.Thread(target=ramp, args=(RIGHT,)).start()),
            (2.6, lambda: threading.Thread(target=ramp, args=(LEFT,)).start()),
            (4.6, lambda: tap("Step")),
            (5.0, lambda: threading.Thread(target=ramp, args=(RIGHT,)).start()),
            (6.8, lambda: tap("Step")),
            (8.0, lambda: tap("Step")),
            (9.2, lambda: tap("Resume"))]
    t0, said, over = time.time(), [], threading.Event()
    page.evaluate("""() => { window.__saw = []; let was = ''; setInterval(() => {
      const e = document.querySelector('[data-bk-held]'), s = document.querySelector('.bk-watch [role=status]').textContent.replace(/, .*/, '');
      const k = s + ' | ' + (e ? e.getAttribute('data-bk-path') : ''); if (k !== was) window.__saw.push([Date.now(), was = k]); }, 15); }""")

    def log():
        while not over.is_set():
            w = watch()
            now = (w.get("paused"), w.get("stepping"), w.get("held"), (w.get("vars") or {}).get("combo"))
            if not said or said[-1][1] != now:
                said.append((round(time.time() - t0, 2), now))
            time.sleep(.05)
    threading.Thread(target=log, daemon=True).start()
    while time.time() - t0 < 11:
        while cues and time.time() - t0 > cues[0][0]:
            cues.pop(0)[1]()
        times.append(time.time())
        frames.append(page.screenshot(clip=clip, type="jpeg", quality=88))
    over.set()
    print("\n".join(map(str, said)))
    print("slow pictures:", [(round(a - t0, 2), round(b - a, 2)) for a, b in zip(times, times[1:]) if b - a > .15])
    print("\n".join("page %.2f %s" % (a / 1000 - t0, k) for a, k in page.evaluate("window.__saw")))
    import io
    pics = [Image.open(io.BytesIO(f)).convert("RGB") for f in frames]
    pics = [q.resize((q.width * 4 // 5, q.height * 4 // 5), Image.LANCZOS) for q in pics]
    pal = pics[len(pics) // 2].quantize(128)
    quant = [q.quantize(palette=pal, dither=0) for q in pics]
    at = [round(100 * (x - times[0])) * 10 for x in times]            # a GIF counts in hundredths: rounded on the whole, not each
    waits = [max(10, b - a) for a, b in zip(at, at[1:])] + [900]
    path = os.path.join(out, "after_blocks-watch-motion.gif")
    quant[0].save(path, save_all=True, append_images=quant[1:], duration=waits, loop=0, optimize=False)
    print(len(pics), "pictures,", sum(waits) / 1000, "s,", os.path.getsize(path) // 1024, "KB")


def do_measure(page):
    """Each press is timed inside the rig: it went down after ``before`` and at least its 60 ms hold ahead of ``after``,
    so the true wait lies between the two figures. WSL's and Windows' clocks are compared first."""
    start_mode()
    skew = []
    for _ in range(5):
        a = time.time()
        g = float(subprocess.run(["wsl", "-d", "PAD-Runtime", "--", "date", "+%s.%N"], capture_output=True, text=True).stdout)
        skew.append((time.time() - a, g - (a + time.time()) / 2))
    skew = min(skew)[1]
    print("rig clock ahead by %.3f s" % skew)
    slot = "date +%s.%N; bash " + RUN["helper"] + " press " + str(RIGHT) + " 60 >/dev/null; date +%s.%N"
    lo, hi = [], []
    for i in range(12):
        start_mode()
        page.evaluate("window.__glow.length = 0")
        r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--", "bash", "-c", slot], capture_output=True, text=True)
        before, after = [float(x) - skew for x in r.stdout.split()]
        page.wait_for_function("window.__glow.some(([p]) => p.startsWith('scripts/3'))", timeout=15000)
        lit = page.evaluate("window.__glow.find(([p]) => p.startsWith('scripts/3'))[1]") / 1000
        lo.append(1000 * (lit - (after - .06)))
        hi.append(1000 * (lit - before))
        print("switch to light %.0f to %.0f ms" % (lo[-1], hi[-1]), "| lit", len({g[0] for g in page.evaluate("window.__glow")}),
              "blocks | vars", watch().get("vars"), "shown", page.inner_text(".bk-vt-row .bk-now"), flush=True)
        time.sleep(.6)
    print("worst: between %.0f and %.0f ms" % (max(lo), max(hi)))


def do_edges(page):
    """The ways out of a held block other than Step and Resume, and that the game is going again after each."""
    def hold():
        start_mode()
        page.click(".bk-watch button:has-text('Step')")
        time.sleep(.3)
        ramp(RIGHT)
        return until(lambda w: w.get("paused") and w.get("held"), 15)

    def going(name):
        w = until(lambda w: not w.get("paused") and not w.get("held"), 8)
        a = (w.get("secs"), (w.get("vars") or {}).get("combo"))
        ramp(RIGHT)
        time.sleep(1.5)
        print(name, "| after", brief(w), "| a ramp later", brief(watch()), "| from", a, flush=True)
    print("held", brief(hold()))
    rig("f9")
    going("F9 (the game window's own pause key)")
    print("held", brief(hold()))
    page.click("button:has-text('End mode')")
    time.sleep(1)
    print("End mode while held:", brief(watch()))
    page.click(".bk-watch button:has-text('Resume')")
    print("  and let go:", brief(until(lambda w: not w.get("paused") and not w.get("on"), 10)))
    start_mode()
    page.click(".bk-watch button:has-text('Pause')")
    until(lambda w: w.get("paused"))
    rig("f9")
    going("Pause, then F9")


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
        page.wait_for_timeout(400)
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
