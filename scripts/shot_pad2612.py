r"""PAD-2612 proof shots: the machine that fills beside the progress bar while a card is sent to it.

    python scripts/shot_pad2612.py <app tree> <out_dir> <prefix> [--theme light] [--only done,stopped,failed,same] [--reduce] [--gif]

Serves <app tree> on scratch settings and starts each Send through the app's own ``_start_send``: the real SendPipeline and
comparison, over the test suite's stand-in machine (tests/test_send_pieces.py PieceMachine), its transfers slowed to a
machine's Wi-Fi. No machine is contacted. Writes <prefix>_send-progress.png, _send-stopped.png and _send-done.png, or with
--gif <prefix>_send-progress-motion.gif and _send-stopped-motion.gif of the strip at real speed. Prints what moved: with
--reduce nothing may.
"""
import argparse
import atexit
import io
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import hashlib, os, random, sys, threading, time
sys.path.insert(0, %r)
SCRATCH = %r
RATE = 2.6e6
SAME, FAIL = [False], [False]
from pinball_decryptor.core import remote_send as R
from pinball_decryptor.webui import host
from tests.test_remote_send import FakeTarget, FakeReader, SSH_ROOT, NEW_ROOT, _Screen
from tests.test_send_pieces import PieceMachine
rnd = random.Random(1)
K = 64 * 1024
def mixed(old, spans):
    b = bytearray(old)
    for at, n in spans:
        b[at * K:(at + n) * K] = rnd.randbytes(n * K)
    return bytes(b)
game, image, scenes = rnd.randbytes(48 * K), rnd.randbytes(150 * K), rnd.randbytes(40 * K)
clip = rnd.randbytes(36 * K)
OLD = {"godzilla": ("dir",), "godzilla/image.bin": ("file", image), "godzilla/scenes.bin": ("file", scenes),
       "godzilla/video_attract.mov": ("file", clip)}
NEW = {"godzilla": ("dir",), "godzilla/image.bin": ("file", mixed(image, [(20, 14), (70, 8), (110, 20)])),
       "godzilla/scenes.bin": ("file", mixed(scenes, [(4, 30)])),
       "godzilla/video_attract.mov": ("file", clip),
       "godzilla/video_battle.mov": ("file", rnd.randbytes(34 * K)), "godzilla/video_win.mov": ("file", rnd.randbytes(22 * K)),
       "godzilla/theme.ogg": ("file", rnd.randbytes(12 * K))}
class Slow(_Screen, PieceMachine):
    def __init__(self, *a, **k):
        PieceMachine.__init__(self, *a, **k)
        self._screen_init()
    def close(self):
        pass
    def piece_hashes(self, paths):
        time.sleep(0.8)                         # the real 64 KB pieces: the tests' machine hashes in tiny ones
        return {p: (len(d), [hashlib.sha1(d[i:i + K]).hexdigest() for i in range(0, len(d), K)])
                for p in paths for d in [self.fs[p][1]]}
    def write_ranges(self, path, ranges):
        for off, b in ranges:
            time.sleep(len(b) / RATE)
        return super().write_ranges(path, ranges)
    def copy_pieces(self, copies):
        time.sleep(0.3)
        return super().copy_pieces(copies)
    def upload(self, path, fileobj, size, mode, uid, gid, callback=None):
        data = b""
        while True:
            b = fileobj.read(32 * 1024)
            if not b:
                break
            data += b
            time.sleep(len(b) / RATE)
            if callback:
                callback(len(data), size)
            if FAIL[0] and path.endswith("video_win.mov" + R.TMP_TAG) and len(data) > size / 2:
                raise R.SendError("The machine at 192.168.4.130 stopped answering.")
        self._w(path)
        self.fs[path] = ("file", data, mode)
import contextlib
R.DELTA_BATCH = 3
def connect(address, *a, **k):
    time.sleep(0.7)
    return Slow(games=NEW if SAME[0] else OLD, root=SSH_ROOT)
R.connect = connect
@contextlib.contextmanager
def open_target(image, log=None):
    yield FakeTarget(NEW, SSH_ROOT)
R.open_target = open_target
R.SendPipeline._settings_note = lambda self, machine: []
real_wire = host._wire_app
def wire(ctx, server, app):
    real_wire(ctx, server, app)
    app._strangers_ok = lambda *a, **k: True
    def watch():
        go = os.path.join(SCRATCH, "go")
        while True:
            time.sleep(0.05)
            if not os.path.exists(go):
                continue
            what = open(go).read()
            os.remove(go)
            if what == "cancel":
                app.root.after(0, app._cancel)
            else:
                SAME[:], FAIL[:] = [what == "same"], [what == "failed"]
                app._settings["machine_backup_auto"] = False
                from pinball_decryptor.core import machine_backups
                machine_backups.auto_on = lambda s: False
                app.root.after(0, lambda: app._start_send(os.path.join(SCRATCH, "godzilla_le-1_16_0.raw"), "192.168.4.130"))
    threading.Thread(target=watch, daemon=True).start()
host._wire_app = wire
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

INIT = """
Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });
try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}
window.__moved = { flash: 0, anim: 0 };
setInterval(() => {
  const el = document.querySelector('.sendpic');
  if (!el) return;
  if (el.classList.contains('flash')) window.__moved.flash += 1;
  if (el.getAnimations({ subtree: true }).some((a) => a.effect.getTiming().duration > 1)) window.__moved.anim += 1;
}, 30);
"""


def save_gif(frames, path):
    from PIL import Image
    pics = [Image.open(io.BytesIO(b)).convert("RGB") for _, b in frames]
    pics = [im.resize((1200, round(im.height * 1200 / im.width)), Image.LANCZOS) for im in pics]
    h = pics[0].height
    mix = Image.new("RGB", (1200, h * 8))               # one palette for all frames, or still parts flicker
    for i in range(8):
        mix.paste(pics[i * (len(pics) - 1) // 7], (0, h * i))
    pal = mix.quantize(256)
    pics = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in pics]
    ms = [max(20, round((b[0] - c[0]) * 100) * 10) for c, b in zip(frames, frames[1:])] + [1500]
    pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0, disposal=1)
    print("   gif %d frames %.1f s %.1f MB" % (len(pics), sum(ms) / 1000, os.path.getsize(path) / 1e6), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--only", default="done,stopped")
    ap.add_argument("--reduce", action="store_true")
    ap.add_argument("--gif", action="store_true")
    a = ap.parse_args()
    tree, out = os.path.abspath(a.tree), os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2612-")
    open(os.path.join(scratch, "godzilla_le-1_16_0.raw"), "wb").close()
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": a.theme, "auto_backup": False}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (tree, scratch))
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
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

        def shell():
            return webui_shot.state(url).get("shell", {})

        def go(what):
            with open(os.path.join(scratch, "go.tmp"), "w") as f:
                f.write(what)
            os.replace(os.path.join(scratch, "go.tmp"), os.path.join(scratch, "go"))

        for what in a.only.split(","):
            page.evaluate("window.__moved = { flash: 0, anim: 0 }")
            box = page.locator(".logbar").bounding_box()
            clip = {"x": box["x"], "y": 800 - 128, "width": min(box["width"], 900), "height": 128}
            n = (shell().get("last_run") or {}).get("n", 0)
            go(what)
            frames, start, half, ended = [], time.time(), False, None
            while time.time() - start < 90:
                if a.gif:
                    frames.append((time.time(), page.screenshot(clip=clip)))
                else:
                    time.sleep(0.05)
                sh = shell()
                pct = (sh.get("footer") or {}).get("pct") or 0
                if not half and pct >= (66 if what == "stopped" else 55) and "Sending" in str((sh.get("footer") or {}).get("status")):
                    half = True
                    if what == "stopped":
                        go("cancel")
                    elif what == "done" and not a.gif:
                        shot("send-progress")
                if ended is None and (sh.get("last_run") or {}).get("n", 0) > n:
                    ended = time.time()
                if ended and page.locator(".scrim").count():
                    page.locator(".scrim").last.locator("button").last.click()
                    page.mouse.move(640, 300)
                    ended = time.time()
                if ended and time.time() - ended > 2:
                    break
            if not a.gif:
                shot("send-" + what)
            card = (shell().get("footer") or {}).get("card") or {}
            print("%-8s half=%s ended=%s moved=%s card=%s" % (what, half, ended is not None, page.evaluate("window.__moved"),
                                                            {k: v for k, v in card.items()}), flush=True)
            if a.gif:
                save_gif(frames, os.path.join(out, "%s_send-%s-motion.gif" % (a.prefix, {"done": "progress"}.get(what, what))))
        browser.close()
    webui_shot.stop_all()
    print("page errors:", errors or "none")


if __name__ == "__main__":
    main()
