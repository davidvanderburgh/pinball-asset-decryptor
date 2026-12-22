"""PAD-2303 proof shots: counts and sizes on their way from one number to the next.

    python scripts/shot_pad2303.py <out-dir> <prefix>

Uses a scratch settings file and a scratch project, and sample numbers sent through the page's own event stream, so
nothing of a real project shows.  Writes <out-dir>/<prefix>_<screen>.png for write, images and multiboot (the tab 230 ms
after its number changed), <prefix>_frames.png (the changing texts, a frame every 120 ms) and <prefix>_<screen>-motion.gif
(the roll at real speed, up to the new number and back, looping).
"""

import base64
import io
import json
import os
import shutil
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import shot_pad2273  # noqa: E402
import webui_shot  # noqa: E402

GB = [{"label": "Godzilla", "kind": "own", "pct": 38}, {"label": "Jaws", "kind": "shared", "pct": 22},
      {"label": "Free", "kind": "free", "pct": 40}]


def size(head, detail):
    return {"size": {"known": True, "state": "known", "measuring": False, "head": head, "detail": detail,
                     "why": "", "over": False, "bands": GB, "tip": ""}}


# screen, tab, namespace, before, after, what to cut out for the frame sheet
SHOTS = [
    ("write", "write", "write", {"count": 9}, {"count": 12}, [".pagehead .chip.acc", ".wr-files .ft"]),
    ("images", "images", "images", {"status": "1284 images, 98 changed", "changed": 98},
     {"status": "1284 images, 103 changed", "changed": 103}, [".pagehead .chip"]),
    ("multiboot", "multiboot", "multiboot", size("9.8 GB", "19.2 GB free on a 32 GB card"),
     size("12.4 GB", "16.6 GB free on a 32 GB card"), [".mb-size-head", ".mb-size-detail"]),
]
AT = 230
FRAMES = [0, 120, 240, 360, 480, 600, 900]

INIT = """
localStorage.setItem('%s', '1');
(() => {
  const Real = window.EventSource;
  window.EventSource = class extends Real { constructor(...a) { super(...a); window.__es = this; } };
  // the roll's own end timer waits, so a frame can be held still for its picture
  const st = window.setTimeout;
  const held = new Map();
  window.setTimeout = (f, ms, ...a) => {
    if (!(window.__hold && ms >= 500 && ms <= 2000)) return st(f, ms, ...a);
    const id = st(f, 600000, ...a); held.set(id, () => f(...a)); return id;
  };
  const ct = window.clearTimeout;
  window.clearTimeout = (id) => { held.delete(id); ct(id); };
  window.__land = () => { const fs = [...held]; held.clear(); for (const [id, f] of fs) { ct(id); f(); } };
  window.__send = (ns, patch) => window.__es.onmessage({ data: JSON.stringify({ t: "state", ns, patch }), lastEventId: "" });
  window.__at = (ms) => { for (const a of document.getAnimations())
    if (a.effect && a.effect.target && a.effect.target.closest(".roll-o")) { a.pause(); a.currentTime = ms; } };
  window.__end = () => Math.max(0, ...document.getAnimations()
    .filter((a) => a.effect && a.effect.target && a.effect.target.closest(".roll-o"))
    .map((a) => a.effect.getComputedTiming().endTime));
})();
""" % shot_pad2273.HINT

STEP = 40                                                   # ms a GIF frame, played back at the same 40 ms
REST = 1200                                                 # ms the plain number stands between rolls


def record(page, path, ns, before, after, cuts):
    """The roll from before to after and back again as a looping GIF, cut to the texts that change."""
    from PIL import Image
    page.locator(cuts[-1]).first.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
    time.sleep(0.3)
    boxes = [page.locator(c).first.bounding_box() for c in cuts]
    x, y = min(b["x"] for b in boxes) - 60, min(b["y"] for b in boxes) - 24
    clip = {"x": max(0, x), "y": max(0, y), "width": max(b["x"] + b["width"] for b in boxes) + 60 - max(0, x),
            "height": max(b["y"] + b["height"] for b in boxes) + 24 - max(0, y)}
    frames, waits = [], []

    def snap(ms):
        frames.append(Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB"))
        waits.append(ms)

    ends = []
    for patch in (after, before):
        snap(REST)
        page.evaluate("([n, p]) => { window.__hold = true; window.__send(n, p); }", [ns, patch])
        page.wait_for_function("window.__end() > 0", timeout=5000)
        ends.append(page.evaluate("window.__end()"))
        for t in range(0, int(ends[-1]), STEP):
            page.evaluate("(t) => window.__at(t)", t)
            snap(STEP)
        page.evaluate("window.__land()")
        page.wait_for_function("window.__end() === 0", timeout=5000)
    page.evaluate("window.__hold = false")
    pal = frames[len(frames) // 4].quantize(255)
    out = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    out[0].save(path, save_all=True, append_images=out[1:], duration=waits, loop=0)
    print("gif", os.path.basename(path), out[0].size, "%d frames" % len(out), "rolls", ends, "%d KB" %
          (os.path.getsize(path) // 1024), flush=True)


SHEET = """<body style="margin:0;background:#15181c;color:#cfd6dd;font:14px 'Segoe UI'"><table cellpadding=8>%s</table></body>"""


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2303-")
    proc, url = shot_pad2273.serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="no-preference")
            page.add_init_script(INIT)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page.goto(url + "&motion")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            cells = {t: "" for t in FRAMES}
            for name, tab, ns, before, after, cuts in SHOTS:
                webui_shot.api(url, "ui.select_tab", tab)
                page.wait_for_selector(".page", timeout=30000)
                time.sleep(2.5)                             # the tab's own reads are done
                page.evaluate("([n, p]) => { window.__hold = false; window.__send(n, p); }", [ns, before])
                time.sleep(1.5)
                page.evaluate("([n, p]) => { window.__hold = true; window.__send(n, p); }", [ns, after])
                time.sleep(0.3)
                page.evaluate("(t) => window.__at(t)", AT)
                page.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
                for t in FRAMES:                            # one row a moment, one column a text
                    page.evaluate("(t) => window.__at(t)", t)
                    for cut in cuts:
                        png = page.locator(cut).first.screenshot()
                        cells[t] += "<td><img src='data:image/png;base64,%s'></td>" % base64.b64encode(png).decode()
                print("shot", name, json.dumps([page.locator(c).first.inner_text() for c in cuts]), flush=True)
            rows = "".join("<tr><td>%d ms</td>%s</tr>" % (t, cells[t]) for t in FRAMES)
            sheet = browser.new_page(viewport={"width": 1500, "height": 600})
            sheet.set_content(SHEET % rows)
            sheet.locator("table").screenshot(path=os.path.join(out_dir, "%s_frames.png" % prefix))
            page.close()
            # sharper than the stills, and tall enough that every text that changes is in view
            page = browser.new_page(viewport={"width": 1440, "height": 1300}, device_scale_factor=2,
                                    reduced_motion="no-preference")
            page.add_init_script(INIT)
            page.goto(url + "&motion")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for name, tab, ns, before, after, cuts in SHOTS:
                webui_shot.api(url, "ui.select_tab", tab)
                page.wait_for_selector(".page", timeout=30000)
                time.sleep(2.5)
                page.evaluate("([n, p]) => window.__send(n, p)", [ns, before])
                time.sleep(1.5)
                for part, some in ([("", cuts[:1]), ("-total", cuts[1:])] if name == "write" else [("", cuts)]):
                    record(page, os.path.join(out_dir, "%s_%s%s-motion.gif" % (prefix, name, part)), ns, before, after,
                           some)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
