r"""PAD-2345 proof: the clip that follows the pointer over a Video row.

    python scripts/shot_pad2345.py <app tree> <project copy> <out_dir> <prefix> [--gif] [--theme light] [--zoom 1.25]
    python scripts/shot_pad2345.py <app tree> <project copy> <out_dir> <prefix> --measure [--rows A:B] [--reduce]
    python scripts/shot_pad2345.py <app tree> <project copy> <out_dir> <prefix> --wheel

Serves <app tree> on scratch settings and an empty picture cache.  Give it a COPY of a project.  The first form writes
<prefix>_video-row-scrub.png and, where a row has a replacement (this gives one a clip), <prefix>_video-row-scrub-
replaced.png; --gif a real-speed recording.  --measure hovers the rows one by one and prints the time from the pointer
reaching a row to its picture on screen; --reduce asks for less motion, where there must be no picture and no request.
--wheel prints the gaps between frames while the wheel turns over the list.
"""
import argparse
import atexit
import io
import json
import os
import shutil
import site
import statistics
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2299 import LAUNCHER  # noqa: E402

INIT = """
Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });
try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}
window.__hits = []; window.__clip = 0;
const fetch_ = window.fetch;
window.fetch = (u, o) => { if (String(u).includes('/clip?') || String((o || {}).body || '').includes('video.hover')) window.__clip += 1;
  return fetch_(u, o); };
// from the pointer reaching a row to the first frame drawn with its picture in it
window.addEventListener('pointermove', (e) => {
  const r = e.target.closest && e.target.closest('.vid-tbl .tr[data-rk]');
  if (!r || r.dataset.rk === window.__rk) return;
  const rk = window.__rk = r.dataset.rk, t0 = performance.now();
  const look = () => {
    if (window.__rk !== rk) return;
    const on = document.querySelector('.clip-scrub figure.on img');
    if (on && on.complete && on.naturalWidth) requestAnimationFrame(() => window.__hits.push([rk, performance.now() - t0]));
    else if (performance.now() - t0 > 2000) window.__hits.push([rk, null]);
    else requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
}, true);
window.__gaps = async (ms) => {
  const t = []; const end = performance.now() + ms;
  while (performance.now() < end) t.push(await new Promise(requestAnimationFrame));
  return t;
};
"""
REPLACED, MINE = "video/destruction_jackpot_collect.mov", "video/tail_whipnew1.mp4"
ARROW = ("<svg xmlns='http://www.w3.org/2000/svg' width='20' height='28'><path d='M1 1v20l5-5 4 9 4-2-4-8h7z' "
         "fill='white' stroke='black' stroke-width='1.4'/></svg>")


def main():
    ap = argparse.ArgumentParser()
    for x in ("tree", "project", "out", "prefix"):
        ap.add_argument(x)
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--zoom", default="")
    ap.add_argument("--rows", default="0:100000")
    for x in ("--gif", "--measure", "--wheel", "--reduce"):
        ap.add_argument(x, action="store_true")
    a = ap.parse_args()
    tree, out, project = (os.path.abspath(x) for x in (a.tree, a.out, a.project))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2345-")
    if not (a.measure or a.wheel):                      # one row with a replacement, a clip of the project itself
        mine = os.path.join(scratch, "my own clip.mp4")
        shutil.copy2(os.path.join(project, *MINE.split("/")), mine)
        with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
            json.dump({"video": {REPLACED: mine}}, f)
    elif os.path.exists(os.path.join(project, ".staged_changes.json")):
        os.remove(os.path.join(project, ".staged_changes.json"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": a.theme,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_CLIP_CACHE": os.path.join(scratch, "clips"),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    atexit.register(webui_shot.stop_all)
    api = lambda m, *args: webui_shot.api(url, m, *args)            # noqa: E731
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 950},
                                reduced_motion="reduce" if a.reduce else "no-preference")
        errors, images = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: images.append(r.url) if "/clip?" in r.url else None)
        page.add_init_script(INIT)
        if a.zoom:
            page.add_init_script("try { localStorage.setItem('pad.zoom', '%s'); } catch (e) {}" % a.zoom)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", "stern")
        time.sleep(2)
        if page.locator(".sx-gs-close").count():
            page.locator(".sx-gs-close").click()
        if a.zoom:
            page.evaluate("(z) => { document.documentElement.style.zoom = z; }", a.zoom)
        api("ui.select_tab", "video")
        n, since, end = 0, time.time(), time.time() + 180
        while time.time() < end and (not n or time.time() - since < 5):     # the list, and then 5 s without news
            now = len(webui_shot.state(url)["video"].get("view") or [])
            if now != n:
                n, since = now, time.time()
            time.sleep(0.5)
        page.wait_for_selector(".vid-tbl .tr[data-rk]")
        z = float(a.zoom or 1)
        box = page.locator(".vid-tbl .scroller").bounding_box()
        print("rows", n, "list", {k: round(v) for k, v in box.items()}, flush=True)

        def seen():
            return page.evaluate("""() => { const s = document.querySelector('.vid-tbl .scroller').getBoundingClientRect();
              const h = document.querySelector('.vid-tbl .th').getBoundingClientRect().bottom;
              return [...document.querySelectorAll('.vid-tbl .tr[data-rk]')].map((e) => [e.dataset.rk, e.getBoundingClientRect()])
                .filter(([k, b]) => b.top >= Math.max(s.top, h) - 1 && b.bottom <= s.bottom + 1).map(([k, b]) => [k, b.top + b.height / 2]); }""")

        def scroll(px):
            page.evaluate("(y) => { document.querySelector('.vid-tbl .scroller').scrollTop = y; }", px)

        if a.wheel:
            for turn in range(3):
                scroll(0)
                page.mouse.move(box["x"] + 200, box["y"] + 150)
                time.sleep(0.8)
                page.evaluate("() => { window.__t = window.__gaps(4000); }")
                for i in range(60):
                    page.mouse.wheel(0, 240)
                    time.sleep(0.05)
                t = page.evaluate("() => window.__t")
                d = sorted(y - x for x, y in zip(t, t[1:]))
                tick = statistics.median(d)
                print("wheel %d: %d frames, tick %.1f ms, longest %.1f, over 1.5 ticks %d" % (
                    turn, len(d), tick, d[-1], sum(x > 1.5 * tick for x in d)), flush=True)
        elif a.measure:
            lo, hi = (int(x) for x in a.rows.split(":"))
            row_h = 34 * z
            top, done, hits = lo * row_h, set(), {}
            while True:
                scroll(top / z)
                time.sleep(0.15)
                new = [r for r in seen() if r[0] not in done]
                if not new or lo + len(done) >= min(hi, n):
                    break
                for rk, y in new:
                    done.add(rk)
                    page.mouse.move(box["x"] + 150 + len(done) % 400, y)
                    if a.reduce:
                        page.wait_for_timeout(20)
                        continue
                    page.wait_for_function("(rk) => window.__hits.some((h) => h[0] === rk)", arg=rk, timeout=5000)
                hits.update((k, v) for k, v in page.evaluate("() => window.__hits.splice(0)"))
                top += len(new) * row_h
            if a.reduce:
                page.wait_for_timeout(500)
                print("rows passed", len(done), "| pictures", page.locator(".clip-scrub").count(), "| questions",
                      page.evaluate("() => window.__clip"), "| picture requests", len(images))
            else:
                ms = sorted(v for v in hits.values() if v is not None)
                print("rows %d, no picture %s, median %.0f, 95%% %.0f, longest %.0f, over 150 ms: %d" % (
                    len(hits), [k for k, v in hits.items() if v is None][:5], statistics.median(ms),
                    ms[int(len(ms) * .95)], ms[-1], sum(v > 150 for v in ms)))
                print("slowest", sorted(((round(v or 0), k) for k, v in hits.items()), reverse=True)[:6])
        else:
            scroll(34 * 90)
            time.sleep(0.5)
            rows = seen()
            at = [k for k, _y in rows].index(REPLACED)
            y, y2 = rows[at - 1][1], rows[at][1]

            def shoot(name, y, at=0.55):
                page.mouse.move(box["x"] + box["width"] * at, y + 3)
                page.mouse.move(box["x"] + box["width"] * at, y)
                page.wait_for_timeout(1500)
                page.evaluate("""([svg, x, y, z]) => { const d = document.createElement('div'); d.id = 'arrow'; d.innerHTML = svg;
                  d.style.cssText = `position:fixed;z-index:999;pointer-events:none;left:${x / z}px;top:${y / z}px`;
                  document.body.appendChild(d); }""", [ARROW, box["x"] + box["width"] * at, y, z])
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, name)))
                page.evaluate("() => document.getElementById('arrow').remove()")

            shoot("video-row-scrub", y)
            shoot("video-row-scrub-replaced", y2)
            if a.gif:
                from PIL import Image
                frames, marks = [], []
                page.evaluate("""(svg) => { const d = document.createElement('div'); d.id = 'arrow'; d.innerHTML = svg;
                  d.style.cssText = 'position:fixed;z-index:999;pointer-events:none'; document.body.appendChild(d); }""", ARROW)
                area = {"x": box["x"], "y": max(0, y - 230), "width": box["width"], "height": 320}
                path = [(i / 45, y) for i in range(46)] + [(1 - i / 45, y2) for i in range(46)]
                for i, (f, yy) in enumerate(path):
                    x = box["x"] + 12 + f * (box["width"] - 40)
                    page.mouse.move(x, yy)
                    page.evaluate("([x, y]) => { const d = document.getElementById('arrow'); d.style.left = x + 'px'; "
                                  "d.style.top = y + 'px'; }", [x / z, yy / z])
                    page.wait_for_timeout(400 if i in (0, 46) else 40)
                    frames.append(Image.open(io.BytesIO(page.screenshot(clip=area))).convert("RGB"))
                    marks.append(60)
                frames = [f.resize((960, round(f.height * 960 / f.width)), Image.LANCZOS) for f in frames]
                pal = [f.quantize(160, dither=Image.Dither.NONE) for f in frames]
                dst = os.path.join(out, a.prefix + "_video-row-scrub-motion.gif")
                pal[0].save(dst, save_all=True, append_images=pal[1:], duration=marks, loop=0, optimize=False)
                print(dst, os.path.getsize(dst) // 1024, "KB")
        print("page errors", errors[:3])
        browser.close()


if __name__ == "__main__":
    main()
