r"""PAD-2282 proof: the Images list's small pictures, on a real extract.

    python scripts/shot_pad2282.py <app tree> <project> [--scroll] [--replace] [--shot FILE] [--engine webkit]
        [--thumbs DIR] [--zoom 1.25]

Serves <app tree> on scratch settings with the project <project> (a scratch copy: --replace writes to its pictures).
--scroll scrolls the whole list down and up twice, a step per screen refresh, and prints the frame gaps, the requests
and the bytes. --replace changes picture files in four ways and reads the cells' pixels. --thumbs keeps the small
pictures' folder for a next run (without it: empty at the start).
"""
import argparse
import atexit
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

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
performance.setResourceTimingBufferSize(200000);
"""
CELLS = ("[...document.querySelectorAll('.tbl .img-mini img')].filter((i) => { const r = i.getBoundingClientRect(), "
         "b = document.querySelector('.tbl .scroller').getBoundingClientRect(); "
         "return r.bottom > b.top && r.top < b.bottom; })")
FILLED = "() => { const l = %s; return l.length > 5 && l.every((i) => i.complete && i.naturalWidth); }" % CELLS
SCROLL = """async ([dir, step, from, to]) => {
  const el = document.querySelector('.tbl .scroller'), gaps = [];
  if (from) { el.scrollTop = from; await new Promise((r) => setTimeout(r, 1500)); }
  const end = dir > 0 ? to || el.scrollHeight : to || 0;
  performance.clearResourceTimings();
  let last = await new Promise(requestAnimationFrame), blank = 0, seen = 0;
  while (dir > 0 ? el.scrollTop + el.clientHeight < end - 2 : el.scrollTop > end) {
    el.scrollTop += dir * step;
    const now = await new Promise(requestAnimationFrame);
    gaps.push(now - last); last = now;
    const box = el.getBoundingClientRect();
    for (const i of document.querySelectorAll('.tbl .img-mini img')) {
      const r = i.getBoundingClientRect();
      if (r.bottom < box.top || r.top > box.bottom) continue;
      seen++; if (!i.complete || !i.naturalWidth) blank++;
    }
  }
  const t0 = performance.now();
  while (![...document.querySelectorAll('.tbl .img-mini img')].every((i) => i.complete) && performance.now() - t0 < 9000)
    await new Promise(requestAnimationFrame);
  const settle = performance.now() - t0;
  const res = performance.getEntriesByType('resource').filter((e) => /[/](media|thumb)[?]/.test(e.name));
  gaps.sort((a, b) => a - b);
  return { frames: gaps.length, p50: gaps[gaps.length >> 1], p95: gaps[Math.floor(gaps.length * .95)],
    worst: gaps[gaps.length - 1], over50: gaps.filter((g) => g > 50).length, blank: 100 * blank / Math.max(1, seen),
    settle, requests: res.length, mb: res.reduce((n, e) => n + (e.transferSize || 0), 0) / 1e6 };
}"""
PIXEL = """async (name) => {
  const row = [...document.querySelectorAll('.tbl .tr')].find((r) => r.innerText.includes(name));
  const i = row && row.querySelector('.img-mini img');
  if (!i || !i.complete || !i.naturalWidth) return null;
  const c = document.createElement('canvas'); c.width = c.height = 1;
  const x = c.getContext('2d'); x.drawImage(i, 0, 0, 1, 1);
  return [...x.getImageData(0, 0, 1, 1).data].slice(0, 3);
}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("project")
    ap.add_argument("--scroll", action="store_true")
    ap.add_argument("--replace", action="store_true")
    ap.add_argument("--shot", default="")
    ap.add_argument("--engine", default="msedge")
    ap.add_argument("--thumbs", default="")
    ap.add_argument("--zoom", default="")
    ap.add_argument("--slow-only", action="store_true")
    ap.add_argument("--step", type=int, default=600)
    a = ap.parse_args()
    tree, project = os.path.abspath(a.tree), os.path.abspath(a.project)
    scratch = tempfile.mkdtemp(prefix="pad2282-")
    atexit.register(shutil.rmtree, scratch, True)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_THUMB_CACHE": os.path.abspath(a.thumbs) if a.thumbs else os.path.join(scratch, "thumbs"),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    atexit.register(webui_shot.stop_all)
    api = lambda m, *args: webui_shot.api(url, m, *args)            # noqa: E731
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.webkit.launch() if a.engine == "webkit" else p.chromium.launch(channel=a.engine)
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.add_init_script(INIT)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", "stern")
        time.sleep(1.5)
        start = page.locator(".sx-gs-close")
        if start.count():
            start.click()
        if a.zoom:
            page.evaluate("(z) => { document.documentElement.style.zoom = z; }", a.zoom)
        api("ui.select_tab", "images")
        end, last = time.time() + 90, None
        while time.time() < end:            # the list is in, and its sizes are read
            st = webui_shot.state(url)["images"]
            now = (len(st.get("view") or []), json.dumps(st.get("rows_0"))[-300:], st.get("scanning"))
            if now[0] and now == last and not now[2]:
                break
            last = now
            time.sleep(1)
        page.wait_for_function(FILLED, timeout=20000)
        print("%s, %d rows" % (a.engine, now[0]), flush=True)
        if a.shot:
            page.mouse.move(5, 5)
            page.screenshot(path=a.shot)
        if a.scroll:
            for what, way in (("down", 1), ("up", -1), ("down again", 1), ("up again", -1),
                              ("slow down", 1), ("slow up", -1)):
                if a.slow_only and not what.startswith("slow"):
                    continue
                # slow: 4,800 pixels a second over a stretch, a brisk hand on the wheel
                slow = [80, 90000, 106000] if way > 0 else [80, 106000, 90000]
                r = page.evaluate(SCROLL, [way] + (slow if what.startswith("slow") else [a.step, 0, 0]))
                print("%-10s %4d frames  p50 %5.1f  p95 %5.1f  worst %6.1f ms  over 50 ms: %3d  blank cells %4.1f%%  "
                      "filled after %5.0f ms  %5d requests  %6.1f MB" % (
                          what, r["frames"], r["p50"], r["p95"], r["worst"], r["over50"], r["blank"], r["settle"],
                          r["requests"], r["mb"]), flush=True)
        if a.replace:
            replace(page, api, url, project)
            if a.shot:                          # the first picture is green now, the second red
                page.screenshot(path=a.shot.replace(".png", "-replaced.png"))
        for e in errors:
            print("PAGE ERROR", e[:300], flush=True)
        browser.close()
        return 1 if errors else 0


def replace(page, api, url, project):
    from PIL import Image
    names = page.evaluate("[...document.querySelectorAll('.tbl .tr .img-base, .tbl .tr .img-name')]"
                          ".map((e) => e.innerText.trim()).filter((t) => t.endsWith('.png'))")
    names = list(dict.fromkeys(names))
    files = {}
    for folder, _d, fs in os.walk(os.path.join(project, "images")):
        for f in fs:
            files[f] = os.path.join(folder, f)
    names = [n for n in names if n in files][1:6]

    def paint(name, rgb, size=(400, 300)):
        Image.new("RGB", size, rgb).save(files[name], compress_level=0)
        return os.path.getsize(files[name])

    def check(what, name, rgb):
        end, got = time.time() + 6, None
        t0 = time.time()
        while time.time() < end:
            got = page.evaluate(PIXEL, name)
            if got and all(abs(x - y) < 12 for x, y in zip(got, rgb)):
                print("OK    %-58s %4.0f ms" % (what, 1000 * (time.time() - t0)), flush=True)
                return
            time.sleep(0.05)
        print("STALE %-58s cell shows %s, file is %s" % (what, got, rgb), flush=True)

    red, green, blue = (220, 20, 20), (20, 200, 20), (20, 20, 220)
    refresh = lambda: api("images.scan")            # noqa: E731
    s1 = paint(names[0], red)
    refresh()
    check("replaced, then the list read again", names[0], red)
    assert paint(names[0], green) == s1
    refresh()
    check("replaced again, same number of bytes", names[0], green)
    time.sleep(4)               # that reading is over
    paint(names[1], blue)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    check("replaced by another program, window come back to", names[1], blue)
    sc = "document.querySelector('.tbl .scroller')"
    top = page.evaluate(sc + ".scrollTop")
    page.evaluate(sc + ".scrollTop = 60000")
    time.sleep(1)
    paint(names[1], red)
    refresh()
    time.sleep(2)
    page.evaluate(sc + ".scrollTop = %d" % top)
    check("replaced while scrolled away, then scrolled back", names[1], red)


if __name__ == "__main__":
    sys.exit(main())
