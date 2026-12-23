r"""PAD-2347 proof shots: the picture of the card filling during a flash, a rewrite, the check and a card save.

    python scripts/shot_pad2347.py <app tree> <out_dir> <prefix> [--theme light] [--only flash,rewrite,save] [--reduce]
        [--gif]

Serves <app tree> on scratch settings and starts each run through the app's own flash / save code. The "card" is a plain
file in the scratch folder: no drive is opened. Only the speed (a pause at each progress step) and which blocks count as
in use (a test file has no filesystem) are made up. Writes <prefix>_<screen>.png for flash, check, rewrite, save_card and
card_done, and with --gif <prefix>_<screen>-motion.gif of the strip at real speed. Prints what moved: with --reduce
nothing may.
"""
import argparse
import atexit
import io
import json
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import json, os, random, sys, threading, time
sys.path.insert(0, %r)
SCRATCH = %r
from pinball_decryptor.core import elevated_flash as ef, pipeline_base, rawdevice as rd
from pinball_decryptor.plugins.stern import pipeline as stern
from pinball_decryptor.webui import host, open_image
# the tip's Turn on must never touch this computer's own file associations
open_image.install_dir = lambda: SCRATCH
open_image.register_association = lambda *a, **k: time.sleep(1.2) or True
open_image.unregister_association = lambda *a, **k: True
open_image.ask_windows = lambda *a, **k: True
open_image.raw_is_pads = lambda *a, **k: True
open_image.raw_chosen_elsewhere = lambda *a, **k: ""
def build(w, n=0):
    """A build's footer, as the Write tab's run drives it"""
    if n == 0:
        w.set_running(True, mode="write")
    if n < 90:
        w.set_progress(20 + n / 3, 100, "Writing video/attract_loop.mov (18 of 41)", mode="write")
        w.set_step(3, 6, "Build the card image", n, mode="write")
        app_after(100, lambda: build(w, n + 1))
    else:
        w.set_running(False)
CH, N = 64 * 1024, 240
USED = [(0, 9 * CH), (12 * CH, 128 * CH), (150 * CH, 38 * CH), (236 * CH, 4 * CH)]
rd._FLASH_CHUNK = rd._VERIFY_CHUNK = CH
rd._image_copy_ranges = lambda *a, **k: list(USED)
rd.copy_ranges = lambda *a, **k: list(USED)
rd._eject_device = lambda *a, **k: None
ef.is_admin = lambda: True
stern.is_device_path = lambda p: True
real_isdev = rd.is_device_path
rd.is_device_path = lambda p: sys._getframe(1).f_globals["__name__"].endswith("pipeline_base") or real_isdev(p)
real_init = pipeline_base.BasePipeline.__init__
def init(self, log_cb, phase_cb, progress_cb, done_cb, *a, **k):
    def slow(*x, **y):
        progress_cb(*x, **y)
        time.sleep(0.03)
    real_init(self, log_cb, phase_cb, slow, done_cb, *a, **k)
pipeline_base.BasePipeline.__init__ = init
img, card = os.path.join(SCRATCH, "godzilla_le-1_16_0.raw"), os.path.join(SCRATCH, "card.raw")
rnd = random.Random(1)
with open(img, "wb") as f:
    f.write(rnd.randbytes(CH * N))
with open(card, "wb") as f:
    f.write(b"\xA5" * (CH * N))
real_wire = host._wire_app
def wire(ctx, server, app):
    real_wire(ctx, server, app)
    app._strangers_ok = lambda *a, **k: True
    if os.environ.get("PAD_SHOT_NO_SHELTER"):
        app.window.note_card_written = lambda: None
    def watch():
        go = os.path.join(SCRATCH, "go")
        while True:
            time.sleep(0.05)
            if not os.path.exists(go):
                continue
            what = open(go).read()
            os.remove(go)
            if what == "rewrite":
                rd.flash_image_to_device(img, card)         # so the card holds this image, and PAD remembers it does
                with open(img, "r+b") as f:
                    for c in list(range(30, 44)) + list(range(96, 101)) + [160, 161, 180]:
                        f.seek(c * CH)
                        f.write(rnd.randbytes(CH))
            if what == "build":
                global app_after
                app_after = app.root.after
                app.root.after(0, lambda: build(app.window))
            elif what == "save":
                app.root.after(0, lambda: app._start_read_card(card, os.path.join(SCRATCH, "saved.raw")))
            else:
                app.root.after(0, lambda: app._start_flash_image(img, card))
    threading.Thread(target=watch, daemon=True).start()
host._wire_app = wire
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

INIT = """
Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });
try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}
window.__moved = { at: 0, flash: 0, anim: 0 };
setInterval(() => {
  const el = document.querySelector('.cardpic');
  if (!el) return;
  if (el.querySelector('i.at')) window.__moved.at += 1;
  if (el.classList.contains('flash')) window.__moved.flash += 1;
  if (el.getAnimations({ subtree: true }).some((a) => a.effect.getTiming().duration > 1)) window.__moved.anim += 1;
}, 30);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--only", default="flash,rewrite,save")
    ap.add_argument("--reduce", action="store_true")
    ap.add_argument("--gif", action="store_true")
    a = ap.parse_args()
    tree, out = os.path.abspath(a.tree), os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2347-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": a.theme, "auto_backup": False}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (tree, scratch))
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    if a.gif or not a.only.startswith("flash"):
        env["PAD_SHOT_NO_SHELTER"] = "1"        # it opens once, over the first card written
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        atexit.register(webui_shot.stop_all)
        page = browser.new_page(viewport={"width": 1300, "height": 800}, device_scale_factor=2 if a.gif else 1.5,
                                reduced_motion="reduce" if a.reduce else "no-preference")
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(INIT)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=120000)
        time.sleep(2)
        webui_shot.api(url, "ui.set_theme", a.theme)
        if page.locator(".sx-gs-close").count():
            page.locator(".sx-gs-close").click()
            time.sleep(0.6)
        page.locator(".mfrcard", has_text="Stern").first.click()
        time.sleep(3)
        page.mouse.move(640, 300)
        got = page.get_by_role("button", name="Got it")
        if got.count() and got.first.is_visible():
            got.first.click()
            time.sleep(0.4)

        def shot(name):
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, name)))

        def footer():
            return webui_shot.state(url).get("shell", {}).get("footer") or {}

        def dialogs():
            return page.locator(".scrim").count()

        def close_dialogs():
            """Every dialog a finished run leaves, top one first. The flash must not have played under any of them."""
            for _ in range(5):
                if not dialogs():
                    return
                early = page.evaluate("window.__moved.flash")
                if early:
                    print("WRONG: the card flashed under a dialog", early)
                page.locator(".scrim").last.locator("button").last.click()
                time.sleep(0.6)

        def go(what):
            with open(os.path.join(scratch, "go.tmp"), "w") as f:
                f.write(what)
            os.replace(os.path.join(scratch, "go.tmp"), os.path.join(scratch, "go"))

        def tip_scene(what):
            """The tip about card images: offered, turned on part way, and gone with the run."""
            go(what)
            frames, start, clicked, tops = [], time.time(), None, set()
            name = "tip" if what == "flash" else "tip_build"
            while time.time() - start < 40:
                t = time.time() - start
                if a.gif:
                    frames.append((time.time(), page.screenshot(clip={"x": 215, "y": 678, "width": 900, "height": 122})))
                else:
                    time.sleep(0.1)
                if page.locator(".cardtip").count():
                    tops.add(round(page.locator(".loghead").bounding_box()["y"]))
                if t > 5 and clicked is None:
                    shot(name) if not a.gif else None
                    page.locator(".cardtip-on").click()
                    clicked = t
                    page.mouse.move(640, 300)
                if clicked and t > clicked + 3:
                    if not a.gif:
                        shot(name + "_on")
                    print("tip words:", page.locator(".cardtip-words").inner_text(), "| strip top while shown:", sorted(tops))
                    break
            return frames

        def save_gif(frames, name):
            from PIL import Image
            pics = [Image.open(io.BytesIO(b)).convert("RGB") for _, b in frames]
            pics = [im.resize((1200, round(im.height * 1200 / im.width)), Image.LANCZOS) for im in pics]
            pal = Image.new("RGB", (1200, pics[0].height * 8))
            for i in range(8):
                pal.paste(pics[i * (len(pics) - 1) // 7], (0, pics[0].height * i))
            pal = pal.quantize(256)
            pics = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in pics]
            ms = [max(20, round((b[0] - c[0]) * 100) * 10) for c, b in zip(frames, frames[1:])] + [1500]
            path = os.path.join(out, "%s_%s-motion.gif" % (a.prefix, name))
            pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0, disposal=1)
            print("   gif %d frames %.1f s %.1f MB" % (len(pics), sum(ms) / 1000, os.path.getsize(path) / 1e6), flush=True)

        if a.only in ("tip", "tip_build"):
            got = tip_scene("flash" if a.only == "tip" else "build")
            if a.gif:
                save_gif(got, a.only)
        for what in [] if a.only.startswith("tip") else a.only.split(","):
            page.evaluate("window.__moved = { at: 0, flash: 0, anim: 0 }")
            box = page.locator(".logbar").bounding_box()
            clip = {"x": box["x"], "y": 800 - 122, "width": min(box["width"], 900), "height": 122}    # it grows upwards
            go(what)
            frames, taken, start, closed = [], set(), time.time(), None
            still = {"flash": [("flash", .45, "write"), ("check", .5, "check")], "rewrite": [("rewrite", .7, "write")],
                     "save": [("save_card", .5, "write")]}[what]
            while time.time() - start < 60:
                if a.gif:
                    frames.append((time.time(), page.screenshot(clip=clip)))
                else:
                    time.sleep(0.05)
                txt, foot = page.locator(".logbar").inner_text(), footer()
                m = re.search(r"(\d+)\s*%", txt)
                pct = int(m[1]) / 100 if m else 0
                step = str(foot.get("status") or foot)
                phase = "check" if re.search(r"verifying|checking", step, re.I) else "write"
                for name, at, ph in still:
                    if name not in taken and phase == ph and at <= pct < at + .3:
                        taken.add(name)
                        if not a.gif:
                            shot(name)
                if closed is None and time.time() - start > 1 and dialogs():
                    if not a.gif and what == "flash":
                        shot("dialog_scratch")
                    if a.gif:
                        for _ in range(6):
                            frames.append((time.time(), page.screenshot(clip=clip)))
                            time.sleep(0.1)
                    close_dialogs() if not a.gif else page.locator(".scrim").last.locator("button").last.click()
                    page.mouse.move(640, 300)
                    closed = time.time()
                if closed and time.time() - closed > 1.8:
                    break
            if what == "flash" and not a.gif:
                shot("card_done")
            print("%-8s taken=%s dialog closed=%s moved=%s phase=%s" % (
                what, sorted(taken), closed is not None, page.evaluate("window.__moved"),
                (footer().get("card") or {}).get("phase")), flush=True)
            if a.gif:
                from PIL import Image
                pics = [Image.open(io.BytesIO(b)).convert("RGB") for _, b in frames]
                w = 1200
                h = round(pics[0].height * w / pics[0].width)
                pics = [im.resize((w, h), Image.LANCZOS) for im in pics]
                mix = Image.new("RGB", (w, h * 8))      # one palette for all frames, or still parts flicker
                for i in range(8):
                    mix.paste(pics[i * (len(pics) - 1) // 7], (0, h * i))
                pal = mix.quantize(256)
                pics = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in pics]
                ms = [max(20, round((b[0] - c[0]) * 100) * 10) for c, b in zip(frames, frames[1:])] + [1500]
                name = {"save": "save_card"}.get(what, what)
                path = os.path.join(out, "%s_%s-motion.gif" % (a.prefix, name))
                pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0, disposal=1)
                print("   gif %d frames %.1f s %.1f MB" % (len(pics), sum(ms) / 1000, os.path.getsize(path) / 1e6), flush=True)
        browser.close()
    webui_shot.stop_all()
    print("page errors:", errors or "none")


if __name__ == "__main__":
    main()
