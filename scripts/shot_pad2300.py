"""PAD-2300 proof: what a tab shows while it loads, still and moving.

    python scripts/shot_pad2300.py <out-dir> <before|after> [tab,tab,...] [--gif] [--light] [--zoom 1.25] [--width 1440] [--height 900]

A tab waits twice, and both waits are held here so they can be seen: its code (the module request is kept waiting) and
its data (the state the tab gets while Python reads the card).  Stills: <prefix>_<tab>_loading.png (the code),
<prefix>_<tab>_reading.png (the data, for the tabs that read) and <prefix>_<tab>_loaded.png.  --gif records the whole
hand-over in one take at real speed as <prefix>_<tab>_loading-motion.gif.  PAD_SHOT_REPO names other code to shoot (the
code before the change).  Scratch project with made-up files; Text and Modes get made-up rows.
"""

import argparse
import base64
import io
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.environ.get("PAD_SHOT_REPO") or HERE
sys.path.insert(0, os.path.join(REPO, "scripts"))
import shot_pad2273  # noqa: E402
import webui_shot  # noqa: E402

HEAVY = "images,audio,video,text,modes"
CODE, DATA, REST = 900, 1700, 1600                    # ms each wait is held, and the finished page
WORDS = ("REPLAY AT", "KAIJU BATTLE", "SUPER JACKPOT", "BALL SAVED", "SHOOT AGAIN", "ENTER INITIALS", "EXTRA BALL IS LIT",
         "TANK ATTACK", "BRIDGE COLLAPSE", "MECHAGODZILLA MULTIBALL", "TILT", "PLAYER ONE", "DESTROY THE CITY", "GRAND CHAMPION")
SCANS = {"audio": "Scanning for audio files…", "images": "Scanning for images…", "video": "Scanning for video files…",
         "text": "Scanning for text…"}
READING = {ns: {"scanning": True, "rows": [], "view": [], "empty": t} for ns, t in SCANS.items()}
READING["images"]["empty"] = {"text": SCANS["images"], "busy": True}
READING["write"] = {"scanning": True, "scan_msg": "Scanning for modified files…   12 found"}
READING["card"] = {"info": {"state": "loading", "sections": [], "status": ""}}
READING["defaults"] = {"phase": "loading", "message": "Reading the game's settings…"}
READING["attract"] = {"reading": True, "pages": None}
READING["lights"] = {"reading": True, "lights": []}
READING["svcmenu"] = {"reading": True, "menu": None}
READING["scenes"] = {"alive": False}
READING["vpx"] = {"loaded": False, "tables": [], "patched": [], "downloads": []}
READING["modes"] = {"rows": [], "game_rows": [], "reading": {
    "state": "reading", "label": "Godzilla LE 1.16", "card": "godzilla_le-1_16_0", "pct": 42, "steps": []}}

SEND = """(async () => { const m = await import('/static/js/core/store.js'); window.__state = m.state;
  window.__send = (ns, patch) => window.__es.onmessage({ data: JSON.stringify({ t: 'state', ns, patch }), lastEventId: '' }); })()"""
WRAP = """(() => { const E = window.EventSource; window.EventSource = function (...a) { return (window.__es = new E(...a)); };
  window.EventSource.prototype = E.prototype; Object.assign(window.EventSource, { CONNECTING: 0, OPEN: 1, CLOSED: 2 });
  localStorage.setItem('%s', '1'); })()""" % shot_pad2273.HINT


def fill(project):
    """A few made-up sounds, pictures and clips, so the lists have rows."""
    from PIL import Image, ImageDraw
    random.seed(1)
    for d in ("audio", "images", "video"):
        os.makedirs(os.path.join(project, d), exist_ok=True)
    for i in range(40):
        with wave.open(os.path.join(project, "audio", "idx%04d_callout.wav" % i), "wb") as w:
            w.setparams((1, 2, 22050, 0, "NONE", ""))
            n, f = int(22050 * random.uniform(.3, 3)), random.randint(200, 900)
            w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(j * f / 3500) * math.exp(-j / n * 3))) for j in range(n)))
        im = Image.new("RGB", (random.choice([128, 256, 640]), random.choice([64, 128, 360])),
                       tuple(random.randint(30, 200) for _ in "rgb"))
        ImageDraw.Draw(im).ellipse([10, 10, im.width - 10, im.height - 10], outline="white", width=4)
        im.save(os.path.join(project, "images", "insert_%03d.png" % i))
    for i in range(6):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=2", "-pix_fmt", "yuv420p",
                        os.path.join(project, "video", "clip_%02d.mp4" % i)], check=False)


def made_up(ns):
    if ns == "text":
        rows = [{"i": i, "o": WORDS[i % len(WORDS)], "n": "", "og": "On screen", "mx": 24, "sc": "scene_%02d" % (i // 3), "nm": ""}
                for i in range(28)]
        return {"rows": rows, "view": list(range(28)), "total": 28, "empty": "", "status": "28 strings", "scanning": False}
    if ns == "modes":
        names = ("City Smash", "Tokyo Tower Hurry-up", "Oxygen Destroyer", "Mothra's Song", "Night Raid")
        return {"rows": [{"slug": n.lower().replace(" ", "_"), "kind": "form", "name": n, "chip": "ready"} for n in names],
                "game_rows": [], "reading": None}
    return {}


class Take:
    """The page's frames as Chrome paints them, each with the time it stayed up."""
    def __init__(self, page):
        self.frames, self.cdp = [], page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._got)

    def _got(self, e):
        self.frames.append((e["metadata"]["timestamp"], e["data"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def start(self):
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 1000, "maxHeight": 700})

    def save(self, path, end):
        from PIL import Image
        self.cdp.send("Page.stopScreencast")
        keep = []
        for t, data in self.frames:                   # a GIF frame lasts 20 ms at least; 25 a second is plenty
            if not keep or t - keep[-1][0] >= 0.039:
                keep.append((t, data))
            else:
                keep[-1] = (keep[-1][0], data)
        ims = [Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB") for _, d in keep]
        ends = [t for t, _ in keep[1:]] + [end]
        waits, at, t0 = [], 0, keep[0][0]
        for e in ends:                                # round against the clock, so the loop runs at real speed
            ms = max(20, round((e - t0) * 100 - at / 10) * 10)
            waits.append(ms)
            at += ms
        last = ims[-1].quantize(128)
        out = [im.quantize(128, dither=Image.Dither.NONE) for im in ims[:-1]] + [last]
        out[0].save(path, save_all=True, append_images=out[1:], duration=waits, loop=0, optimize=False)
        print("%s: %d frames, %.1f s, %.1f MB" % (os.path.basename(path), len(out), sum(waits) / 1000, os.path.getsize(path) / 1e6))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("prefix"), ap.add_argument("tabs", nargs="?", default=HEAVY)
    ap.add_argument("--gif", action="store_true"), ap.add_argument("--light", action="store_true")
    ap.add_argument("--zoom", type=float, default=1), ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2300-")
    fill(os.path.join(scratch, "Godzilla"))
    proc, url = shot_pad2273.serve(scratch)
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            if a.light:
                webui_shot.api(url, "ui.set_theme", "light")
            if a.zoom != 1:
                webui_shot.api(url, "shell.zoom", a.zoom)
            for ns in a.tabs.split(","):
                other = "color" if ns != "color" else "network"
                webui_shot.api(url, "ui.select_tab", ns)       # its own first read, out of the way
                time.sleep(2.5)
                webui_shot.api(url, "ui.select_tab", other)
                page = b.new_page(viewport={"width": a.width, "height": a.height})
                page.add_init_script(WRAP)
                held = []
                page.route("**/js/tabs/%s.js*" % ns, lambda r: held.append(r))  # noqa: B023,PLW0108
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.evaluate(SEND)
                page.wait_for_timeout(900)
                take = Take(page) if a.gif else None
                if take:
                    take.start()
                    page.wait_for_timeout(500)
                webui_shot.api(url, "ui.select_tab", ns)
                name = lambda what: os.path.join(a.out, "%s_%s_%s.png" % (a.prefix, ns, what))  # noqa: E731
                page.wait_for_timeout(CODE)
                if not take:
                    page.screenshot(path=name("loading"))
                patch = READING.get(ns)
                real = page.evaluate("([ns, p]) => Object.fromEntries(Object.keys(p).map((k) => [k, (window.__state[ns] || {})[k] ?? null]))",
                                     [ns, patch or {}])
                if patch:
                    page.evaluate("([n, p]) => window.__send(n, p)", [ns, patch])
                for r in held:
                    r.continue_()
                page.unroute("**/js/tabs/%s.js*" % ns)
                if patch:
                    page.wait_for_timeout(DATA)
                    if not take:                  # again: the app's own pushes may have filled it in meanwhile
                        page.evaluate("([n, p]) => window.__send(n, p)", [ns, patch])
                        page.wait_for_timeout(120)
                        page.screenshot(path=name("reading"))
                    page.evaluate("([n, p]) => window.__send(n, p)", [ns, {**real, **made_up(ns)}])
                page.wait_for_timeout(REST)
                if take:
                    take.save(os.path.join(a.out, "%s_%s_loading-motion.gif" % (a.prefix, ns)), time.time())
                else:
                    page.screenshot(path=name("loaded"))
                    print("ok", ns, flush=True)
                page.close()
            b.close()
    finally:
        proc.kill()
        proc.wait(10)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
