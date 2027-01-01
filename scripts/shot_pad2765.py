"""PAD-2765 proof shots: a closed window's job in the dock.

    python scripts/shot_pad2765.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project of drawn pictures.  The window, its go and the dock are the
app's own; only the painter is a stand-in (gradients, a few seconds each), so no model and no graphics card is used.
Before: Make a picture closed while it paints.  After: the same, <out>/after_make-a-picture-motion.gif (closing it, the
ring filling, the tick, opening it again), several chips beside a build, and where everything stands at other sizes.
"""
import base64
import io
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
from shot_pad2463 import WIDE, draw  # noqa: E402

WORDS = "a haunted castle on a cliff at night, full moon"
LAUNCHER = '''import sys, time, os
sys.path.insert(0, %r)
from PIL import Image
from pinball_decryptor.core import picture_maker as maker

def make(description, size, folder, files, seed, count=None, outline=None, on_picture=None, progress=None, cancel=None, on_step=None):
    for n in range(4):
        for k in range(18):
            if cancel():
                raise maker.Cancelled()
            time.sleep(.07)
            progress((n + (k + 1) / 18) / 4, None)
        im = Image.linear_gradient("L").resize((320, 180)).rotate(90 * n, expand=False)
        sky = Image.merge("RGB", (im.point(lambda v: v // (n + 1)), im.point(lambda v: v // 3), im))
        path = os.path.join(folder, "p%%d.png" %% n)
        sky.save(path)
        on_picture(n, path, None)

maker.make, maker.problem, maker.download_size = make, lambda *a: "", lambda *a: 0
maker.engine = lambda *a: maker.CARD
maker.ensure = lambda *a, **k: maker.Files("p", "w", "m", "d", ("Vulkan0", "A card"))
try:
    from pinball_decryptor.webui import job_dock
    from pinball_decryptor.webui.rpc import rpc

    @rpc
    def proof(self, build=True):
        w = self.window
        if build:
            w.set_running(True, mode="write")
            w.set_write_phases(("Scan", "Extract", "Repack", "Write"))
            w.set_phase(2, mode="write")
            w.set_progress(41, 100, "Repacking image.bin", mode="write")
            w.set_status("Repacking image.bin: 412 of 1,003 files")
        self.run("split", "Split vocals and music", "music", name="Main theme.wav", pct=64, text="Splitting the song")
        self.run("film", "Draft from a movie", "video", name="Movie.mp4", pct=22, text="Looking at the movie")
        self.run("bot:x", "A bot plays Castle Siege", "robot", text="Waiting for the game to be ready...")
        self.run("cutout", "Cut out the subject", "scissors", name="dragon.mp4", pct=99)
        self.end("cutout")
        self.run("mkclip", "Make a clip", "video", name="intro", pct=50)
        self.end("mkclip", failed=True)
    job_dock.JobDock.proof = proof
except ImportError:
    pass
from pinball_decryptor.webui import host
sys.argv = ['host'] + sys.argv[1:]
sys.exit(host.main())
'''


def gif(path, shots, width=900):
    """Every frame the page drew while something moved, each held its real time."""
    from PIL import Image
    keep, last = [], -1.0
    for t, im in shots:
        if t - last >= 0.039:
            keep.append((t, im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)))
            last = t
    ims = [im.convert("P", palette=Image.ADAPTIVE, colors=240) for _t, im in keep]
    held = [max(20, int(round((b[0] - a[0]) * 100)) * 10) for a, b in zip(keep, keep[1:])] + [1500]
    ims[0].save(path, save_all=True, append_images=ims[1:], duration=held, loop=0, optimize=True)
    print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), sum(held) / 1000, os.path.getsize(path) / 1e6))


PLACES = """() => {
  const r = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom].map(Math.round); };
  const all = (q) => [...document.querySelectorAll(q)];
  const own = { dock: all('.dock-chip'), other: [...all('.statusbar > :not(.bar-end), .bar-end > :not(.dock)'), ...all('.lprog')] };
  const hits = own.dock.flatMap((c) => own.other.filter((o) => { const a = r(c), b = r(o);
    return b[2] > b[0] && a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]; }).map((o) => o.className));
  const bar = r(document.querySelector('.statusbar'));
  const cancel = all('.statusbar button').find((b) => b.textContent.trim() === 'Cancel');
  return { chips: own.dock.length, hits, out: own.dock.some((c) => r(c)[2] > bar[2] || r(c)[3] > bar[3]), bar, cancel: cancel && r(cancel),
    phases: all('.phases').map(r) };
}"""


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2765-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    draw(project)
    checksums.generate_checksums(project)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"), "PAD_PAYLOAD_DIR": os.path.join(scratch, "cache"),
                   "PAD_NO_TOOL_DOWNLOAD": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 800})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")

            def go(query=""):
                page.goto(url + query)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                page.wait_for_timeout(1200)

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def paint():
                page.locator(".tbl, table, .img-tbl").first.get_by_text(WIDE).first.click()
                page.wait_for_timeout(700)
                page.get_by_role("button", name="Make a picture…").click()
                page.locator(".mkpic textarea").fill(WORDS)
                page.wait_for_timeout(400)
                page.get_by_role("button", name="Make 4").click()
            go()
            api("ui.pick_manufacturer", "stern")
            page.wait_for_timeout(1000)
            api("ui.set_era", "spike2")
            api("ui.select_tab", "images")
            page.get_by_text(WIDE).first.wait_for(timeout=60000)
            page.wait_for_timeout(2000)
            if page.get_by_role("button", name="Got it").count():
                page.get_by_role("button", name="Got it").first.click()
            paint()
            page.wait_for_timeout(2600)
            page.locator(".modal").get_by_role("button", name="Close", exact=True).last.click()
            page.wait_for_timeout(300)
            if prefix == "after":
                page.locator(".dock-chip").hover()
                page.wait_for_timeout(900)
            shot("status-bar")
            if prefix == "after":
                after(page, out, shot, go, paint, api, errors)
            print("page errors:", errors)
    finally:
        proc.terminate()
        proc.wait(20)
        shutil.rmtree(scratch, ignore_errors=True)


def after(page, out, shot, go, paint, api, errors):
    page.wait_for_selector(".dock-chip.done", timeout=30000)
    page.locator(".dock-chip").click()                              # a page that stands still: no growing, no picture left
    page.locator(".mkpic").wait_for()
    print("still: ms the window moves after the click:", page.evaluate("document.querySelector('.modal').getAnimations().map((a) => a.effect.getTiming().duration)"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    print("looked at: chips left:", page.locator(".dock-chip").count())
    go(("&" if "?" in page.url else "?") + "motion=1")
    film(page, out, paint)
    api("dock.proof")
    page.mouse.move(600, 300)
    page.wait_for_timeout(1500)
    shot("dock-several")
    for w, zoom in ((1280, 1), (900, 1), (1280, 1.25), (900, 1.25)):
        page.set_viewport_size({"width": w, "height": 800})
        page.evaluate("z => { document.documentElement.style.zoom = z; }", zoom)
        page.wait_for_timeout(500)
        print(w, zoom, page.evaluate(PLACES))
        page.locator(".statusbar").screenshot(path=os.path.join(tempfile.gettempdir(), "pad2765_%d_%d.png" % (w, zoom * 100)))


def film(page, out, paint):
    from PIL import Image
    frames = []
    cdp = page.context.new_cdp_session(page)

    def got(e):
        frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
    paint()
    page.wait_for_timeout(700)
    cdp.on("Page.screencastFrame", got)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": 1280, "maxHeight": 800})
    page.wait_for_timeout(900)
    page.locator(".modal").get_by_role("button", name="Close", exact=True).last.click()
    page.wait_for_selector(".dock-chip.done", timeout=30000)
    page.wait_for_timeout(1300)
    page.locator(".dock-chip").click()
    page.locator(".mkpic").wait_for()
    page.wait_for_timeout(1500)
    cdp.send("Page.stopScreencast")
    page.locator(".modal").get_by_role("button", name="Close", exact=True).last.click()
    page.wait_for_timeout(500)
    print("chips left after it was looked at:", page.locator(".dock-chip").count())
    t0 = frames[0][0]
    shots = [(t - t0, Image.open(io.BytesIO(b)).convert("RGB")) for t, b in frames]
    gif(os.path.join(out, "after_make-a-picture-motion.gif"), shots)


if __name__ == "__main__":
    main()
