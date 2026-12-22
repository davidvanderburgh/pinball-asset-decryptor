r"""PAD-2299 proof: rows sliding on a sort and a filter, groups opening and folding, on lists of 6,000 rows.

    python scripts/shot_pad2299.py <app tree> <out_dir> <prefix> [--theme light] [--zoom 1.25] [--only a,b] [--gif]
        [--frames N] [--reduce] [--project DIR]

Serves <app tree> on scratch settings with a made-up Stern project (6,000 short tones, 6,000 small pictures in groups).
list_sort and list_filter use the Audio tab, group_open and group_close the Images tab, all with real clicks and keys.
Writes <prefix>_<screen>.png a moment into the move; --gif also <prefix>_<screen>-motion.gif, the paused move stepped
20 ms at a time and played at that speed. --frames N does each move N times at real speed instead and prints the gaps
between the frames the page drew: the longest, and how many were over 1.5 screen refreshes.
"""
import argparse
import atexit
import io
import json
import os
import random
import site
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LONG_MS, STEP_MS, AT_MS = 200, 20, 40
N = 6000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
INIT = """
Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });
try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}
window.__m = { n: 0, freeze: false, held: [], at: %d };
const animate = Element.prototype.animate;
Element.prototype.animate = function (...a) {
  const x = animate.apply(this, a), m = window.__m;
  if (!this.closest || !this.closest('.tbl')) return x;
  m.n += 1;
  if (m.freeze && !m.queued) {
    m.queued = true;
    queueMicrotask(() => {       // all of the move's rows, and the arrow
      m.queued = false;
      m.held = document.getAnimations().filter((y) => y.effect.target && y.effect.target.closest('.tbl')
        && y.effect.getComputedTiming().iterations === 1);
      for (const y of m.held) { y.pause(); y.currentTime = m.at; }
    });
  }
  return x;
};
window.__gaps = async (ms) => {
  const t = [];
  const end = performance.now() + ms;
  while (performance.now() < end) t.push(await new Promise(requestAnimationFrame));
  return t;
};
""" % AT_MS
WORDS = ("Jackpot Ramp Orbit Multiball Skill Shot Bonus Spinner Kickback Lock Target Super Mystery Combo Loop "
         "Launch Drain Bumper Mission").split()


def tone(path, n):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", 2000 if i % 16 < 8 else -2000) for i in range(n)))


def make_project(root):
    from PIL import Image
    from pinball_decryptor.core import checksums
    rnd = random.Random(2299)
    audio = os.path.join(root, "audio")
    tex = os.path.join(root, "images", "scene_textures")
    os.makedirs(audio)
    os.makedirs(tex)
    for i in range(1, N + 1):
        tone(os.path.join(audio, "idx%04d - %s %s.wav" % (i, rnd.choice(WORDS), rnd.choice(WORDS))),
             rnd.randrange(400, 6000))
    rows, i, group = [], 0, 0
    while i < N:
        group += 1
        for _ in range(min(N - i, 9 if group % 3 == 1 else 60)):
            i += 1
            w, h = rnd.randrange(8, 64), rnd.randrange(8, 40)
            name = "radimg_%s_%s_%04d_%dx%d_%08x.png" % (rnd.choice(WORDS), rnd.choice(WORDS), i, w, h,
                                                        rnd.getrandbits(32))
            Image.new("RGB", (w, h), tuple(rnd.randrange(40, 250) for _ in range(3))).save(os.path.join(tex, name))
            rows.append("scene_textures/%s\t/game/scenes/scene_%03d.rad\t%d\t10\t0\t0\tpng\n" % (name, group, i * 100))
    with open(os.path.join(tex, "radium_images.txt"), "w", encoding="utf-8") as f:
        f.writelines(rows)
    checksums.generate_checksums(root)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--zoom", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--gif", action="store_true")
    ap.add_argument("--reduce", action="store_true")
    ap.add_argument("--project", default="", help="where the made-up project is kept for the next run")
    ap.add_argument("--frames", type=int, default=0)
    a = ap.parse_args()
    tree, out = os.path.abspath(a.tree), os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    only = [x for x in a.only.split(",") if x]
    sys.path.insert(0, tree)
    scratch = tempfile.mkdtemp(prefix="pad2299-")
    project = os.path.abspath(a.project) if a.project else os.path.join(scratch, "Six thousand")
    if not os.path.isdir(project):
        make_project(project)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": a.theme,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    atexit.register(webui_shot.stop_all)
    api = lambda m, *args: webui_shot.api(url, m, *args)            # noqa: E731
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        # real frames need the real GPU and compositor, which the headless shell lacks
        browser = p.chromium.launch(channel="msedge", headless=not a.frames)
        page = browser.new_page(viewport={"width": 1500, "height": 950},
                                reduced_motion="reduce" if a.reduce else "no-preference")
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.add_init_script(INIT)
        if a.zoom:
            page.add_init_script("try { localStorage.setItem('pad.zoom', '%s'); } catch (e) {}" % a.zoom)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", "stern")
        time.sleep(2)
        start = page.locator(".sx-gs-close")
        if start.count():
            start.click()
        if a.zoom:
            page.evaluate("(z) => { document.documentElement.style.zoom = z; }", a.zoom)

        def rows(ns):
            return len(webui_shot.state(url)[ns].get("rows" if ns == "audio" else "view") or [])

        def ready(ns, n):
            end = time.time() + 180
            while rows(ns) < n:
                assert time.time() < end, "%s has %d rows" % (ns, rows(ns))
                time.sleep(0.5)
            try:
                page.wait_for_selector(".tbl .tr:not(.th)")
            except Exception:
                page.screenshot(path=os.path.join(scratch, "failed.png"))
                print("see", os.path.join(scratch, "failed.png"), errors[:3], flush=True)
                raise
            time.sleep(1.5)
            page.mouse.move(5, 5)

        def shoot(name, act):
            if only and name not in only:
                return
            page.evaluate("window.__m.n = 0; window.__m.held = []; window.__m.freeze = true;")
            first = page.screenshot()
            was = page.evaluate("document.querySelector('.tbl .scroller').innerText")
            act()
            page.wait_for_function("(w) => document.querySelector('.tbl .scroller').innerText !== w", arg=was)
            time.sleep(0.3)
            mid = page.screenshot()
            with open(os.path.join(out, "%s_%s.png" % (a.prefix, name)), "wb") as f:
                f.write(mid)
            held = page.evaluate("window.__m.held.length")
            if a.gif and held:
                from PIL import Image
                shots = [(first, 1000)]
                for ms in range(0, LONG_MS + 1, STEP_MS):
                    page.evaluate("(ms) => { for (const x of window.__m.held) x.currentTime = "
                                  "Math.min(ms, x.effect.getComputedTiming().endTime - .01); }", ms)
                    shots.append((page.screenshot(), 1400 if ms == LONG_MS else STEP_MS))
                pics = [Image.open(io.BytesIO(b)).convert("RGB").resize((1200, 760), Image.LANCZOS) for b, _ in shots]
                both = Image.new("RGB", (1200, 1520))
                both.paste(pics[0], (0, 0))
                both.paste(pics[-1], (0, 760))
                pal = both.quantize(256)
                pics = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in pics]
                pics[0].save(os.path.join(out, "%s_%s-motion.gif" % (a.prefix, name)), save_all=True,
                             append_images=pics[1:], duration=[ms for _, ms in shots], loop=0, disposal=1)
            page.evaluate("window.__m.freeze = false; for (const x of window.__m.held) x.finish();")
            time.sleep(0.4)
            left = page.evaluate("document.querySelectorAll('.row-ghosts, .tbl [style*=background], "
                                 ".tbl [style*=z-index]').length")
            print("%-12s %3d animations, %3d held, %d left behind" % (name, page.evaluate("window.__m.n"), held, left),
                  flush=True)
            assert not left

        def clock(name, *acts):
            """Each move at real speed, undone by the next."""
            if only and name not in only:
                return
            for act in acts:                                        # once unmeasured: fonts, first pictures
                act()
                time.sleep(1.2)
            idle = page.evaluate("window.__gaps(3000)")
            step = sorted(b - c for b, c in zip(idle[1:], idle))[len(idle) // 2]
            still = sum(b - c > 1.5 * step for b, c in zip(idle[1:], idle))
            worst, over, late, frames, runs = 0.0, 0, 0, 0, 0
            for i in range(a.frames):
                act = acts[i % len(acts)]
                # the frames of the move itself: from its first animation (or, with none, the change) for 300 ms
                page.evaluate("""() => { window.__got = new Promise((done) => {
                  const box = document.querySelector('.tbl .scroller');
                  const o = new MutationObserver(async () => { o.disconnect(); done(await window.__gaps(300)); });
                  o.observe(box, { childList: true, subtree: true, characterData: true, attributes: true,
                                   attributeFilter: ['style'] }); }); }""")
                act()
                t = page.evaluate("window.__got")
                gaps = [b - c for b, c in zip(t[1:], t)]
                worst = max(worst, max(gaps))
                over += sum(g > 1.5 * step for g in gaps)
                late += sum(g > 1.5 * step for g in gaps[3:])
                frames += len(gaps)
                runs += 1
                time.sleep(0.7)
            print("%-12s refresh %.1f ms, %d moves, %d frames, longest gap %.1f ms, %d dropped (%d of them after "
                  "the move's first 3), %d dropped in %d frames at rest"
                  % (name, step, runs, frames, worst, over, late, still, len(idle)), flush=True)

        api("ui.select_tab", "audio")
        ready("audio", N)
        head = lambda text: page.locator(".tbl .th button", has_text=text).first.click()        # noqa: E731
        search = page.locator(".search input").first

        def find(text):
            search.click()
            search.fill(text)

        if a.frames:
            clock("list_sort", lambda: head("Length"), lambda: head("Original Track"))
            clock("list_filter", lambda: find("ramp"), lambda: find(""))
        else:
            shoot("list_sort", lambda: head("Length"))
            head("Original Track")
            time.sleep(1)
            shoot("list_filter", lambda: find("jackpot"))
        find("")
        api("ui.select_tab", "images")
        ready("images", 1)
        api("images.set_grouped", True)
        time.sleep(2)
        chev = page.locator(".img-chev").nth(3)
        page.wait_for_selector(".img-chev")
        if a.frames:
            clock("group_open", chev.click, chev.click)
        else:
            shoot("group_open", chev.click)
            time.sleep(0.5)
            if only and "group_open" not in only:
                chev.click()
                time.sleep(1)
            shoot("group_close", chev.click)
        browser.close()
    assert not errors, errors


if __name__ == "__main__":
    main()
