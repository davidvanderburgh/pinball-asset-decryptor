"""PAD-2764 proof: the Multi-boot tab's preview moving as the machine's boot menu does.

    python scripts/shot_pad2764.py <out-dir> <picture folder> [games]

Opens the tab with that many games (default 7), lets the preview draw the menu with the real
menu program, then presses the flippers and START on the page and films it: <out-dir>/web/NNNN.jpg
with times.json (seconds, one per picture) and rest.png.  The picture folder holds art0.png ...
and, for some, animN.gif; artN-full.png is a picture that fills its tile.  The games are empty
stand-ins, so nothing here can build a card.  The server runs from THIS tree against a scratch
settings folder.  PAD2764_PLATFORM picks the maker's menu (default stern, a Spike 2 card).
"""

import base64
import json
import os
import shutil
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import json, sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import multiboot_panel as mp
from pinball_decryptor.webui.tabs import multiboot as mbtab
from pinball_decryptor.webui import host
SPEC = json.load(open(%(spec)r))
mbtab.multiboot_platform = lambda mfr: SPEC["platform"]
_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    if not getattr(self, "_pad2764_done", False):
        self._pad2764_done = True
        self.set_platform(SPEC["platform"])
        for s in SPEC["rows"]:
            self.add_image(s["path"])
            row = self._rows[-1]
            row.title, row.subtitle, row.art, row.anim = s["title"], s["sub"], s["art"], s["anim"]
            if s["full"]:
                row.full = True
        self._out_var.set(SPEC["out"])
        self._settings_var.set(False)
        self._refresh_tree(select=0)
        self._hl_var.set("0")
    return _orig(self, *a, **k)
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''

LOOK = """() => { const s = document.querySelector('.mb-screen'), i = s && s.querySelector('.mb-frame > img');
  return { frame: !!(i && i.complete && i.naturalWidth), move: !!(s && s.querySelector('.mb-move')),
           text: document.querySelector('.mb-screen')?.parentElement?.innerText.slice(0, 300) }; }"""

# what the page drew while it moved: one line a picture, off the layer itself
PROBE = """() => { const t = []; window.__t = t; const el = () => document.querySelector('.mb-move');
  const f = (now) => { const e = el(); t.push([now, e ? e.style.visibility === 'visible' : false,
    !!document.querySelector('.mb-black')]); requestAnimationFrame(f); }; requestAnimationFrame(f); }"""


def shoot(out_dir, pics, games):
    scratch = tempfile.mkdtemp(prefix="pad2764-", dir=os.environ.get("PAD2764_TMP") or None)
    platform = os.environ.get("PAD2764_PLATFORM", "stern")
    rows = []
    for i in range(games):
        path = os.path.join(scratch, "godzilla_le-1_1%d_0.Release.8G.sdcard.raw" % i)
        with open(path, "wb") as f:
            f.write(b"\0" * 4096)
        full = os.path.join(pics, "art%d-full.png" % i)
        anim = os.path.join(pics, "anim%d.gif" % i)
        rows.append({"path": path, "title": "GAME %d" % (i + 1), "sub": "1.%d.0" % i,
                     "art": full if os.path.isfile(full) else os.path.join(pics, "art%d.png" % i),
                     "anim": anim if os.path.isfile(anim) else "none", "full": os.path.isfile(full)})
    spec = os.path.join(scratch, "spec.json")
    os.makedirs(os.path.join(scratch, "out"))
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "out": os.path.join(scratch, "out", "godzilla_multi.raw"), "platform": platform}, f)
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "spec": spec})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, host], extra_env=env)
    film = os.path.join(out_dir, "web")
    shutil.rmtree(film, ignore_errors=True)
    os.makedirs(film)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "multiboot")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(2)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
            # the drawing starts once something was pressed or edited
            for step in (1, -1):
                webui_shot.api(url, "multiboot.flip", step)
            end = time.time() + float(os.environ.get("PAD2764_DRAW", "90"))
            while time.time() < end:
                look = page.evaluate(LOOK)
                if look["frame"] and look["move"]:
                    break
                time.sleep(1)
            print("ready", json.dumps(look), flush=True)
            time.sleep(6)                       # the cards drawn ahead
            page.screenshot(path=os.path.join(out_dir, "rest.png"))
            box = page.locator(".mb-screen").first.bounding_box()
            print("screen", json.dumps(box), flush=True)
            page.locator(".mb-screen").first.focus()
            page.evaluate(PROBE)
            shots, cdp = [], page.context.new_cdp_session(page)

            def got_frame(ev):
                shots.append((ev["metadata"]["timestamp"], ev["data"]))
                cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
            cdp.on("Page.screencastFrame", got_frame)
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "everyNthFrame": 1})
            for key, wait in (("ArrowRight", 900), ("ArrowRight", 900), ("ArrowLeft", 900)):
                page.keyboard.press(key)
                page.wait_for_timeout(wait)
            for _ in range(10):                 # ten fast ones
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(70)
            page.wait_for_timeout(900)
            hl = page.evaluate("document.querySelectorAll('.mb-move .mb-clip').length")
            page.screenshot(path=os.path.join(out_dir, "after_ten.png"))
            start = page.get_by_role("button", name="Select", exact=True)
            print("start buttons", start.count(), "clips", hl, flush=True)
            start.first.click()
            page.wait_for_timeout(1800)
            cdp.send("Page.stopScreencast")
            with open(os.path.join(out_dir, "raf.json"), "w") as f:
                json.dump(page.evaluate("window.__t"), f)
            browser.close()
        t0 = shots[0][0]
        for n, (_t, data) in enumerate(shots):
            with open(os.path.join(film, "%04d.jpg" % n), "wb") as f:
                f.write(base64.b64decode(data))
        with open(os.path.join(film, "times.json"), "w") as f:
            json.dump([round(t - t0, 4) for t, _d in shots], f)
        print("filmed", len(shots), "pictures in %.1f s" % (shots[-1][0] - t0), flush=True)
    finally:
        webui_shot.stop_server(proc) if hasattr(webui_shot, "stop_server") else proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    shoot(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 7)
