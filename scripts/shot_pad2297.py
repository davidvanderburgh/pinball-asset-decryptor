"""PAD-2297 proof shots: a file dragged onto a row of the Audio, Video and Images tabs.

    python scripts/shot_pad2297.py <repo to run> <out dir> --prefix before|after [--light] [--only audio,video,images]
                                   [--reduced] [--zoom 1.25] [--window 1400x900] [--check] [--pane] [--gif]

Serves <repo> on scratch settings (Stern, Spike 2) with a scratch project of made-up files, drags a file in with the
browser's own (trusted) drag events and shoots <prefix>_<tab>.png: three strips of the same list, top to bottom: the
file held over the window, the file just dropped, the replacement just set.  --check also prints what the page did;
--pane does only that, for the pane's Choose button before any row has been clicked; --gif
records the drag as it plays (<prefix>_<tab>-motion.gif) instead of the strips.
Runs one browser per tab, side by side.
"""
import base64
import io
import json
import os
import site
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2302 import song  # noqa: E402

# a browser never hands a dropped file's path in (pywebview does): look it up by name in the scratch folder instead
LAUNCHER = r'''
import os, sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import sound_modes as SMo
SMo.offer = lambda project, rels, probe=True: ("", {rel: "" for rel in rels})
from pinball_decryptor.webui import drops
drops.DropBox.take = lambda self, names, wait=0: [os.path.join(%r, n) for n in names]
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
INIT = """(() => { try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}
  // hold an animation still at a share of its run, so a shot can show it
  window.__hold = null;
  const tick = () => { if (window.__hold) for (const a of document.getAnimations()) {
      const el = a.effect && a.effect.target, h = window.__hold;
      if (el && el.matches && el.matches(h.sel) && (a.animationName || a.constructor.name === 'Animation') && a.playState !== 'paused') {
        a.pause(); a.currentTime = a.effect.getComputedTiming().activeDuration * h.at; window.__held = (window.__held || 0) + 1; } }
    requestAnimationFrame(tick); }; requestAnimationFrame(tick); })()"""
FREE = """() => { window.__hold = null; window.__held = 0; document.getAnimations().forEach((a) => a.playState === 'paused' && a.play()); }"""
TABS = {
    "audio": (".aud-tbl", "idx0004", "Main theme (remix).wav"),
    "video": (".vid-tbl", "clip_04", "Skyline flyover.mp4"),
    "images": (".img-tbl", "picture_04", "New title card.png"),
}


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def picture(path, k, size=(320, 180)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im = Image.new("RGB", size, (20 + 25 * k % 200, 60, 150 - 15 * k % 120))
    ImageDraw.Draw(im).ellipse((40 + 12 * k, 30, 160 + 12 * k, 150), fill=(230, 180, 60))
    im.save(path)


def clip(path, k):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=size=320x180:rate=15:duration=%d" % (1 + k), "-pix_fmt", "yuv420p", path], check=True)


def build(repo, scratch, tab):
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project, mine = os.path.join(scratch, "proj"), os.path.join(scratch, "mine")
    yours = os.path.join(mine, TABS[tab][2])
    for k in range(1, 9):
        if tab == "audio":
            song(os.path.join(project, "audio", "idx%04d.wav" % k), 1 + k % 3, -8, 98 + 20 * k, seed=k)
        elif tab == "video":
            clip(os.path.join(project, "video", "clip_%02d.mp4" % k), k % 3)
        else:
            picture(os.path.join(project, "images", "picture_%02d.png" % k), k)
    if tab == "audio":
        song(yours, 2, -3, 130, seed=20)
    elif tab == "video":
        clip(yours, 3)          # as long as the longest: a shorter one brings up the "loop it?" question
    else:
        picture(yours, 9)
    checksums.generate_checksums(project)
    return project, mine


def run_tab(tab, url, out, prefix, mine, opts, said):
    from playwright.sync_api import sync_playwright
    sel, row_text, name = TABS[tab]
    path = os.path.join(mine, name)
    scale = float(opts["zoom"] or 1)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
        pg = b.new_page(viewport=opts["window"] or {"width": int(1400 * scale), "height": int(1150 * scale)}, reduced_motion="reduce" if opts["reduced"] else "no-preference")
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.add_init_script(INIT)
        pg.goto(url)
        pg.wait_for_function("window.__padReady === true", timeout=60000)
        webui_shot.api(url, "ui.select_tab", tab)
        row = pg.locator("%s .tr:not(.th)" % sel, has_text=row_text).first
        row.wait_for(timeout=60000)
        tour = pg.get_by_role("button", name="Got it")
        if tour.count():
            tour.first.click()
        if opts["zoom"]:
            pg.evaluate("(z) => { document.documentElement.style.zoom = z; }", opts["zoom"])
        time.sleep(1.5)
        cdp = pg.context.new_cdp_session(pg)
        data = {"items": [], "files": [path], "dragOperationsMask": 1}

        def drag(kind, x, y):
            cdp.send("Input.dispatchDragEvent", {"type": kind, "x": x, "y": y, "data": data})
        table = pg.locator(sel).first.bounding_box()
        r = row.bounding_box()
        x, y = r["x"] + r["width"] * 0.16, r["y"] + r["height"] / 2
        if opts["pane"]:         # the pane's Choose… before any row has been clicked
            said[tab] = dict(checks(pg, tab, sel, drag, x, y), **{"page errors": errors})
            b.close()
            return
        if opts["gif"]:
            film(pg, cdp, drag, table, r, x, y, os.path.join(out, "%s_%s-motion.gif" % (prefix, tab)))
            said[tab] = {"page errors": errors}
            b.close()
            return
        strips = []

        def strip(n):
            f = os.path.join(out, "_%s_%s_%d.png" % (prefix, tab, n))
            h = min(table["height"], r["height"] * 10)
            pg.screenshot(path=f, clip={"x": table["x"], "y": max(0, table["y"] - 8), "width": table["width"], "height": h + 8})
            strips.append(f)
        drag("dragEnter", 700, 60)
        drag("dragOver", 700, 60)
        time.sleep(0.3)
        info = {"over the window": pg.evaluate("document.documentElement.dataset.files || ''")}
        drag("dragOver", x, y)
        time.sleep(0.3)
        drag("dragOver", x, y)
        strip(1)
        pg.evaluate("window.__hold = {sel: '.drop-ghost', at: 0.45}")
        drag("drop", x, y)
        time.sleep(0.5)
        info["ghost"] = pg.evaluate("(() => { const g = document.querySelector('.drop-ghost'); return g && g.textContent; })()")
        strip(2)
        pg.evaluate(FREE)
        pg.evaluate("window.__hold = {sel: '.tr', at: 0.5}")
        time.sleep(0.7)
        info["sweep"] = pg.evaluate("[...document.querySelectorAll('.tr.row-set')].map((e) => e.textContent)")
        strip(3)
        pg.evaluate(FREE)
        time.sleep(1.5)
        info["after"] = pg.evaluate("[document.documentElement.dataset.files || '', document.querySelectorAll('.drop-ghost,.row-set').length]")
        info["row"] = row.text_content()
        if opts["check"]:
            info.update(checks(pg, tab, sel, drag, x, y))
        info["page errors"] = errors
        said[tab] = info
        b.close()
    ims = [Image.open(f).convert("RGB") for f in strips]
    gap = 14
    sheet = Image.new("RGB", (ims[0].width, sum(i.height for i in ims) + gap * 2), (232, 163, 61))
    top = 0
    for i in ims:
        sheet.paste(i, (0, top))
        top += i.height + gap
    sheet.save(os.path.join(out, "%s_%s.png" % (prefix, tab)))
    for f in strips:
        os.remove(f)


def film(pg, cdp, drag, table, r, x, y, path):
    """The whole drag as it plays, at its own speed: in over the window, onto the row, let go, set."""
    frames = []

    def got(e):
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
        frames.append((e["metadata"]["timestamp"], e["data"]))
    cdp.on("Page.screencastFrame", got)
    cdp.send("Page.startScreencast", {"format": "png", "everyNthFrame": 2})
    pg.wait_for_timeout(500)
    drag("dragEnter", x, 60)
    for k in range(17):
        drag("dragOver", x, 60 + (y - 60) * k / 16)
        pg.wait_for_timeout(45)
    pg.wait_for_timeout(500)
    drag("dragOver", x, y)
    drag("drop", x, y)
    pg.wait_for_timeout(2400)
    cdp.send("Page.stopScreencast")
    box = (table["x"], max(0, table["y"] - 8), table["x"] + table["width"], table["y"] + min(table["height"], r["height"] * 10))
    ims = []
    for _t, d in frames:
        im = Image.open(io.BytesIO(base64.b64decode(d))).convert("RGB")
        k = im.width / pg.viewport_size["width"]
        im = im.crop([int(v * k) for v in box])
        ims.append(im.resize((900, im.height * 900 // im.width)).quantize(128))
    gaps = [max(20, int((b[0] - a[0]) * 1000)) for a, b in zip(frames, frames[1:])] + [900]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=gaps, loop=0)
    print(os.path.basename(path), len(ims), "frames", sum(gaps), "ms", flush=True)


def checks(pg, tab, sel, drag, x, y):
    """Leaving the window puts everything down; a file held still stays lifted; the pane's Choose button flies to the row."""
    got = {}
    lifted = "!!document.documentElement.dataset.files"
    drag("dragEnter", x, y)
    drag("dragOver", x, y)
    time.sleep(0.2)
    got["lifted"] = pg.evaluate(lifted)
    drag("dragCancel", x, y)
    time.sleep(1.0)
    got["lifted after leaving"] = pg.evaluate(lifted)
    btn = pg.locator("button[data-drop]", has_text="Choose…").last
    if btn.count():
        q = btn.bounding_box()
        bx, by = q["x"] + q["width"] / 2, q["y"] + q["height"] / 2
        pg.evaluate("""() => { window.__path = []; const t0 = performance.now(); const f = () => { const g = document.querySelector('.drop-ghost');
          if (g) { const r = g.getBoundingClientRect(); window.__path.push([Math.round(r.left), Math.round(r.top)]); }
          if (document.querySelector('.row-set')) window.__swept = document.querySelector('.row-set').textContent;
          if (performance.now() - t0 < 2500) requestAnimationFrame(f); }; f(); }""")
        got["under it"] = pg.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return e.tagName + '.' + e.className; }", [bx, by])
        drag("dragEnter", bx, by)
        drag("dragOver", bx, by)
        drag("drop", bx, by)
        time.sleep(2.6)
        path = pg.evaluate("window.__path")
        got["dialog"] = pg.evaluate("(document.querySelector('.scrim') || {}).textContent || null")
        got["button at"] = [round(bx), round(by)]
        got["flew"] = [path[0], path[-1]] if path else None
        got["swept"] = pg.evaluate("window.__swept")
    return got


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, only = _arg("--prefix", "after"), _arg("--only", "audio,video,images").split(",")
    opts = {"reduced": "--reduced" in sys.argv, "zoom": _arg("--zoom", ""), "check": "--check" in sys.argv, "pane": "--pane" in sys.argv, "window": None, "gif": "--gif" in sys.argv}
    if "--window" in sys.argv:       # e.g. 1400x900
        opts["window"] = dict(zip(("width", "height"), map(int, _arg("--window", "").split("x"))))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2297-")
    said, servers = {}, []

    def one(tab):
        # a server of its own for each tab: the app has one window, so one selected tab
        home = os.path.join(scratch, tab)
        os.makedirs(home)
        project, mine = build(repo, home, tab)
        launcher = os.path.join(home, "launch.py")
        with open(launcher, "w", encoding="utf-8") as f:
            f.write(LAUNCHER % (repo, mine))
        settings = os.path.join(home, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                       "theme": "light" if "--light" in sys.argv else "dark",
                       "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
        proc, url = webui_shot.start_server(settings, home, app_cmd=[sys.executable, launcher], extra_env={
            "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_TITLE_CACHE": os.path.join(home, "titles")})
        servers.append(proc)
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        time.sleep(1)
        webui_shot.api(url, "ui.set_era", "spike2")
        time.sleep(1)
        run_tab(tab, url, out, prefix, mine, opts, said)
    try:
        threads = [threading.Thread(target=one, args=(t,)) for t in only]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        for proc in servers:
            proc.terminate()
    for tab in only:
        print(tab, json.dumps(said.get(tab, "FAILED"), ensure_ascii=True, indent=1), flush=True)
    return 0 if len(said) == len(only) else 1


if __name__ == "__main__":
    sys.exit(main())
