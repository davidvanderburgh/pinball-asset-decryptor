"""PAD-2761: look at and measure every view of a mode on the live page of a run scripts/rig_pad2761.py keeps up.

    python scripts/look_pad2761.py <run dir> <what> [args]

shots <artifacts> <old rev>   before_/after_<view>.png of one moment of one run: the before page gets <old rev>'s files
motion <artifacts> <views>    after_<view>-motion.gif of each view (comma list), one browser each, over the same run
measure                       the Timeline's line beside the mode's seconds over a whole run, with a Pause in it; what lit, and
                              where the line stood then; nothing moving after it
switch                        every view in turn in the middle of one run, a ramp made on each
held                          stepped to a block on each view: what is outlined, and the strip's words
"""
import io
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

L = None                      # look_pad2338, which reads the run as it is loaded

JS = "pinball_decryptor/webui/static/"
VIEWS = {"timeline": "Timeline", "story": "Story", "graph": "Node graph", "cards": "Rule cards", "table": "Shot table", "playfield": "Playfield"}
# every light the page starts: what it is on, and where the line and the seconds were
SPY = """(() => { window.__lit = []; const was = Element.prototype.animate; window.__line = () => { const e = document.querySelector('.tl-now');
    return e ? parseFloat(e.style.left) : null; };
  Element.prototype.animate = function (k, o) {
    if (o && (o.duration === 600 || o.duration === 700)) { const e = this.classList.contains('ng-glow') ? this.parentNode : this;
      const n = [...e.attributes].filter((a) => /^data-(bk-path|watch)/.test(a.name)).map((a) => a.name.slice(5) + '=' + a.value).join(' ');
      window.__lit.push([Math.round(performance.now()), n, window.__line()]); }
    return was.call(this, k, o); }; })()"""


def open_page(b, view, motion=True, old=None, size=(1500, 1000), full=False):
    page = b.new_page(viewport={"width": size[0], "height": size[1]})
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.modes.blockspage', '\"%s\"'); } catch (e) {}" % view)
    page.add_init_script(SPY)
    if old:
        files = subprocess.run(["git", "diff", "--name-only", old, "--", JS], capture_output=True, text=True, cwd=os.path.dirname(HERE)).stdout.split()
        for f in files:
            if f.endswith((".js", ".css")):
                body = subprocess.run(["git", "show", "%s:%s" % (old, f)], capture_output=True, cwd=os.path.dirname(HERE)).stdout
                kind = "text/css" if f.endswith(".css") else "text/javascript"
                page.route("**/" + f.split("/static/")[1] + "*", lambda r, _q, body=body, kind=kind: r.fulfill(body=body, content_type=kind))
    page.goto(L.URL + ("&motion=1" if motion else ""))
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_selector("[role=tab]:has-text('Timeline')", timeout=30000)
    if page.locator("button:has-text('Got it')").count():
        page.locator("button:has-text('Got it')").first.click()
    show(page, view)
    if full:
        page.click("button:has-text('Full screen')")
    page.wait_for_timeout(600)
    page.mouse.move(3, 3)
    return page


def show(page, view):
    page.click(".bk-views [role=tab]:text-is('%s'), [role=tab]:text-is('%s')" % (VIEWS[view], VIEWS[view]))


def end_mode(wait=45):
    return L.brief(L.until(lambda w: not w.get("on"), wait))


def do_shots(b):
    out, old = sys.argv[3], sys.argv[4]
    views = (sys.argv[5] if len(sys.argv) > 5 else "timeline,story,graph,cards").split(",")
    for v in views:
        end_mode()
        # lights that stay while a picture is taken (?motion=0: lit for the whole of their time, nothing moving)
        was, now = open_page(b, v, False, old, (1400, 1000), True), open_page(b, v, False, None, (1400, 1000), True)
        L.start_mode()
        L.until(lambda w: (w.get("secs") or 99) <= 17, 30)
        n = now.evaluate("window.__lit.length")
        threading.Thread(target=L.ramp, args=(L.RIGHT,)).start()
        now.wait_for_function("window.__lit.length > %d" % n, timeout=15000)
        now.wait_for_timeout(60)
        now.screenshot(path=os.path.join(out, "after_%s.png" % v))
        was.screenshot(path=os.path.join(out, "before_%s.png" % v))
        print(v, L.brief(L.watch()), now.evaluate("window.__lit").__len__(), "lights; errors", was.errors, now.errors)
        was.close()
        now.close()


def do_film(b):
    """One view's pictures over one run (started by do_motion), as fast as they come, each with its time."""
    from PIL import Image
    out, view, go, secs = sys.argv[3], sys.argv[4], float(sys.argv[5]), float(sys.argv[6])
    page = open_page(b, view, size=(1300, 1000), full=True)
    box = page.evaluate("""(() => { const top = document.querySelector('[data-watch-root]'), r = top.getBoundingClientRect();
      const list = top.classList.contains('rv-scroll') ? top : top.querySelector('.rv-scroll');
      const end = Math.max(...[...list.children].map((e) => e.getBoundingClientRect().bottom));
      return [r.x, r.y, r.width, Math.min(r.height, end + 14 - r.y)]; })()""")
    clip = {"x": box[0], "y": box[1], "width": min(box[2], 1300 - box[0]), "height": min(box[3], 1000 - box[1])}
    print(view, "ready", round(go - time.time(), 1), "s early")
    while time.time() < go:
        time.sleep(.01)
    frames, times = [], []
    while time.time() - go < secs:
        times.append(time.time())
        frames.append(page.screenshot(clip=clip, type="jpeg", quality=88))
        time.sleep(max(0, .07 - (time.time() - times[-1])))
    pics = [Image.open(io.BytesIO(f)).convert("RGB") for f in frames]
    w = 900
    pics = [q.resize((w, q.height * w // q.width), Image.LANCZOS) for q in pics]
    some = pics[::max(1, len(pics) // 12)][:12]              # one palette for all, out of frames across the run: the lights in it
    both = Image.new("RGB", (w, some[0].height * len(some) + 300), "#46d160")
    for i in range(10):                                      # and the green as it fades, or its few dots are lost in it
        both.paste(tuple(int(a + (c - a) * i / 10) for a, c in zip((70, 209, 96), (38, 41, 46))), (0, both.height - 30 * (i + 1), w, both.height - 30 * i))
    for i, q in enumerate(some):
        both.paste(q, (0, q.height * i))
    pal = both.quantize(128)
    quant = [q.quantize(palette=pal, dither=0) for q in pics]
    at = [round(100 * (x - times[0])) * 10 for x in times]
    waits = [max(20, y - x) for x, y in zip(at, at[1:])] + [900]
    path = os.path.join(out, "after_%s-motion.gif" % view)
    quant[0].save(path, save_all=True, append_images=quant[1:], duration=waits, loop=0, optimize=False)
    print(view, len(pics), "pictures,", sum(waits) / 1000, "s,", os.path.getsize(path) // 1024, "KB, slowest", max(waits[:-1]), "ms; lights",
          len(page.evaluate("window.__lit")), "errors", page.errors)


def do_motion(b):
    views, secs = sys.argv[4].split(","), 27
    end_mode()
    ctl = open_page(b, "playfield")                          # its End mode button
    go = time.time() + 14
    films = [subprocess.Popen([sys.executable, os.path.abspath(__file__), sys.argv[1], "film", sys.argv[3], v, str(go), str(secs)]) for v in views]
    time.sleep(max(0, go + .5 - time.time()))
    L.start_mode()                                           # the left ramp, as often as it still takes
    for at, sw in ((8, L.LEFT), (14, L.RIGHT), (18.3, L.LEFT), (21, None)):
        time.sleep(max(0, go + at - time.time()))
        L.ramp(sw) if sw else ctl.click("button:has-text('End mode')")
        print("%.1f" % (time.time() - go), L.brief(L.watch()))
    print([f.wait() for f in films])


SAMPLE = """async () => { const src = performance.getEntriesByType('resource').map((r) => r.name).find((n) => /core\\/store\\.js/.test(n));
  const { state } = await import(src); window.__s = []; const look = () => { const w = (state.modes || {}).watch || {};
    window.__s.push([Math.round(performance.now()), w.on ? 1 : 0, w.secs == null ? null : w.secs, w.paused ? 1 : 0, window.__line()]); requestAnimationFrame(look); }; look(); }"""


def do_measure(b):
    S = 30
    end_mode()
    page = open_page(b, "timeline")
    page.evaluate(SAMPLE)
    L.start_mode()
    L.until(lambda w: (w.get("secs") or 99) <= 22, 20)
    page.click(".bk-watch button:has-text('Pause')")
    time.sleep(5)
    page.click(".bk-watch button:has-text('Resume')")
    time.sleep(1)
    L.ramp(L.RIGHT)                                          # 5 s more
    print("ended", end_mode(60))
    time.sleep(3)
    rows = page.evaluate("window.__s")
    lit = page.evaluate("window.__lit")
    off, back, jumps, prev = [], 0, [], None
    still_ = []
    for t, on, secs, paused, left in rows:
        if on and secs is not None and left is not None:
            at = left * S / 100
            off.append(at - max(0, S - secs))                # 0..1 when the line is inside its second
            if paused:
                still_.append((t, left))
        if prev and prev[4] is not None and left is not None and left < prev[4] - .01:
            back += 1
            jumps.append((t, prev[2], secs, round(prev[4], 2), round(left, 2)))
        prev = (t, on, secs, paused, left)
    ok = [x for x in off if -0.02 <= x <= 1.02]
    print(len(rows), "looks; line inside its second in", len(ok), "of", len(off), "| worst", round(min(off), 3), round(max(off), 3))
    print("line moved back:", jumps)
    print("paused %.1f s, line moved %.4f%%" % ((still_[-1][0] - still_[0][0]) / 1000, max(x for _, x in still_[1:]) - min(x for _, x in still_[1:])))
    print("line with the mode not running:", sum(1 for r in rows if not r[1] and r[4] is not None))
    for t, n, left in lit:
        print(t, n, None if left is None else "line at %.1f s" % (left * S / 100))
    print("errors", page.errors)


def do_switch(b):
    page = open_page(b, "timeline")
    L.start_mode()
    time.sleep(1)
    for v in ("story", "graph", "cards", "table", "playfield", "blocks", "timeline"):
        if v == "blocks":
            page.click("[role=tab]:text-is('Blocks')")
        else:
            show(page, v)
        page.wait_for_timeout(700)
        n = page.evaluate("window.__lit.length")
        L.ramp(L.LEFT)
        page.wait_for_timeout(900)
        new = [x[1] for x in page.evaluate("window.__lit")[n:]]
        print(v, "|", page.inner_text(".bk-watch [role=status]"), "|", page.evaluate("(document.querySelector('[data-watch-lit] .st-title') || {}).textContent"),
              "| line", page.evaluate("window.__line()"), "|", new)
    print("errors", page.errors)


def do_held(b):
    """Stepped to a block on each view: what is outlined, and what the strip says of it."""
    page = open_page(b, "timeline", size=(1400, 1000), full=True)
    L.start_mode()
    for v in VIEWS:
        show(page, v)
        page.click(".bk-watch button:has-text('Step')")
        time.sleep(.3)
        L.ramp(L.RIGHT)
        w = L.until(lambda w: w.get("held"))
        page.wait_for_timeout(500)
        print(v, "|", w.get("held"), "|", page.inner_text(".bk-watch [role=status]"), "|", page.evaluate(
            "[...document.querySelectorAll('[data-bk-held]')].map((e) => e.getAttribute('class') + ' ' + (e.dataset.watchRule || e.dataset.watchAt || e.dataset.bkPath))"))
        if v in ("timeline", "graph"):
            page.screenshot(path=os.path.join(sys.argv[1], "held_%s.png" % v))
        page.click(".bk-watch button:has-text('Resume')")
        L.until(lambda w: not w.get("paused"))
    print("outlined after:", page.evaluate("document.querySelectorAll('[data-bk-held]').length"), "errors", page.errors)


def main():
    global L
    import look_pad2338 as L
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        try:
            globals()["do_" + sys.argv[2]](b)
        finally:
            b.close()


if __name__ == "__main__":
    main()
