"""PAD-2721 proof: the background falls away in Cut out the subject, for a picture and for a clip.

    python scripts/shot_pad2721.py <repo to run> <out dir> <photo of a person> --prefix before|after
        [--only picture|clip] [--reduced] [--masks <folder>]

Serves <repo> on scratch settings with the scratch project of shot_pad2462.py.  Before: the window with the result, and the
clip at work.  After: the same, <out>/after_cutout-picture-motion.gif and after_cutout-clip-motion.gif at real speed, and with
--reduced a computer set to reduce motion, where nothing must move.  Always cuts on the processor.  --masks keeps what the
model found there, so that the next run has it at once; a frame then takes the PACE seconds a graphics card would.
"""
import base64
import hashlib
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
from shot_pad2286 import H, W  # noqa: E402
from shot_pad2462 import CLIPS, PICS, clips, picture, told  # noqa: E402

LAUNCHER = "import sys\nsys.path.insert(0, %r)\nfrom pinball_decryptor.core import cutout_card\n" \
           "cutout_card.begin = lambda *a, **k: None\ncutout_card.download_size = lambda *a, **k: 0\n" \
           "from pinball_decryptor.webui import host\n%s" \
           "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n"

PACE = 0.8
KEPT = """
import hashlib, os, time
import numpy as np
from pinball_decryptor.core import cutout
Real = cutout.Helper
class Kept:
    card, seconds = None, %r
    def __init__(self, files, log=None):
        self.files, self.real, self.closed = files, None, False
    def small(self, im):
        if self.closed:
            raise cutout.Cancelled()
        at = os.path.join(%r, hashlib.sha1(im.tobytes()).hexdigest() + ".npy")
        if os.path.exists(at):
            time.sleep(self.seconds)
            return np.load(at)
        self.real = self.real or Real(self.files)
        got = self.real.small(im)
        np.save(at, got)
        return got
    def stop(self):
        self.closed = True
        if self.real:
            self.real.stop()
    def close(self):
        if self.real:
            self.real.close()
cutout.Helper = Kept
"""


def arg(name, other=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else other


def serve(repo, scratch, photo, mfr):
    from pinball_decryptor.core import checksums
    at = os.path.join(scratch, mfr)
    project = os.path.join(at, "proj")
    for k, rel in enumerate(PICS):
        picture(os.path.join(project, rel), k)
    mine = os.path.join(at, "mine", "My photo.png")
    film = os.path.join(at, "mine", "My film.mp4")
    os.makedirs(os.path.dirname(mine))
    shutil.copyfile(photo, mine)
    clips(project, photo, film)
    checksums.generate_checksums(project)
    staged = os.path.join(project, ".staged_changes.json")
    with open(staged, "w", encoding="utf-8") as f:
        json.dump({"image": {PICS[0]: mine, PICS[1]: mine}, "video": {CLIPS[0]: film}}, f)
    launcher = os.path.join(at, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        masks = arg("--masks")
        if masks:
            os.makedirs(masks, exist_ok=True)
        f.write(LAUNCHER % (repo, KEPT % (PACE, os.path.abspath(masks)) if masks else ""))
    settings = os.path.join(at, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, at, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(at, "titles")})
    return proc, url, staged


class Film:
    """What part of the page shows, as fast as the browser draws it, written as a GIF with the real times."""

    def __init__(self, page, clip):
        self.page, self.clip, self.frames = page, clip, []
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._take)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95})

    def _take(self, e):
        self.frames.append((e["metadata"]["timestamp"], e["data"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def run(self, seconds, until=lambda: False):
        end = time.time() + seconds
        while time.time() < end and not until():
            self.page.wait_for_timeout(50)

    def save(self, path, width):
        """Pictures at 20 a second at most, a still stretch as one."""
        from PIL import Image
        self.cdp.send("Page.stopScreencast")
        kept = []
        for t, data in self.frames:
            if kept and t - kept[-1][0] < 0.045:
                kept[-1] = (kept[-1][0], data)
            else:
                kept.append((t, data))
        x, y, w, h = (self.clip[k] for k in ("x", "y", "width", "height"))
        pics = []
        for _t, data in kept:
            i = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB").crop((round(x), round(y), round(x + w), round(y + h)))
            pics.append(i.resize((width, round(h * width / w)), Image.LANCZOS))
        table = Image.new("RGB", (width, pics[0].height * 3))       # one set of colors, so that nothing flickers
        for k, i in enumerate((pics[0], pics[len(pics) // 2], pics[-1])):
            table.paste(i, (0, k * i.height))
        table = table.quantize(255)
        pics = [i.quantize(palette=table, dither=0) for i in pics]
        gaps = [max(20, round((b[0] - a[0]) * 1000)) for a, b in zip(kept, kept[1:])] + [1200]
        pics[0].save(path, save_all=True, append_images=pics[1:], duration=gaps, loop=0)
        print("%s: %d frames, %.1f s, %.1f MB" % (os.path.basename(path), len(pics), sum(gaps) / 1000, os.path.getsize(path) / 1e6))


def main():
    repo, out, photo = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix, reduced = arg("--prefix", "after"), "--reduced" in sys.argv
    makers = {"picture": ("stern",), "clip": ("jjp",)}.get(arg("--only"), ("stern", "jjp"))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2721-")
    sys.path.insert(0, repo)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            for mfr in makers:              # JJP's games are the ones with see-through clips
                proc, url, staged = serve(repo, scratch, photo, mfr)
                try:
                    page = browser.new_page(viewport={"width": W, "height": H},
                                            reduced_motion="reduce" if reduced else "no-preference")
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                         " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
                    page.goto(url + ("&" if "?" in url else "?") + "motion=1")
                    page.wait_for_function("window.__padReady === true", timeout=60000)
                    webui_shot.api(url, "ui.pick_manufacturer", mfr)
                    time.sleep(1)
                    if mfr == "stern":
                        webui_shot.api(url, "ui.set_era", "spike2")
                        time.sleep(1)
                    go = one_picture if mfr == "stern" else one_clip
                    go(page, url, out, prefix, reduced, staged)
                    print(mfr, "reduced" if reduced else "", "page errors:", errors)
                    page.close()
                finally:
                    proc.terminate()
                    proc.wait(20)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def pick(page, url, tab, rel):
    webui_shot.api(url, "ui.select_tab", tab)
    row = page.locator(".tbl:visible, .vid-tbl:visible").get_by_text(os.path.basename(rel)).first
    row.wait_for(timeout=30000)
    time.sleep(2)
    row.click()
    time.sleep(2)
    page.get_by_role("button", name="Cut out…", exact=True).click()


def same(page, what, n=8):
    """Nothing in the window moves."""
    box = page.locator(".co-modal").first.bounding_box()
    got = {page.screenshot(clip=box) for _ in range(n)}
    print("reduced motion, %s: %d different pictures of %d" % (what, len(got), n))


def one_picture(page, url, out, prefix, reduced, staged):
    use = page.get_by_role("button", name="Use as replacement")
    pick(page, url, "images", PICS[0])
    use.wait_for(timeout=400000)
    if prefix == "before":
        time.sleep(2)
        page.screenshot(path=os.path.join(out, "before_cutout-compare.png"))
        saved(page, use, staged)
        return
    if reduced:
        page.locator(".co-stage .co-before").wait_for()
        same(page, "the picture just arrived")
        page.locator(".co-cover").click()
        same(page, "a click on it")
        page.get_by_role("button", name="Cancel", exact=True).click()
        page.locator(".co-modal").wait_for(state="detached")
        return
    film = Film(page, page.locator(".co-modal").first.bounding_box())
    film.run(3.2)
    page.screenshot(path=os.path.join(out, "after_cutout-compare.png"))
    b = page.locator(".co-pic").first.bounding_box()
    page.mouse.move(b["x"] + b["width"] * .5, b["y"] + b["height"] * .5)
    for _ in range(2):
        page.mouse.down()
        page.mouse.up()
        film.run(1.1)
    film.save(os.path.join(out, "after_cutout-picture-motion.gif"), 760)
    saved(page, use, staged)
    # a press while the result arrives: it is all there at once, the press does nothing else, and the next one flips
    pick(page, url, "images", PICS[1])
    page.locator(".co-arrive").wait_for(timeout=100000)
    b = page.locator(".co-pic").first.bounding_box()
    page.mouse.click(b["x"] + b["width"] * .5, b["y"] + b["height"] * .5)
    page.wait_for_timeout(100)
    line = lambda: page.locator(".co-cover").get_attribute("aria-valuenow")         # noqa: E731
    one = line()
    page.locator(".co-cover").click()
    page.wait_for_timeout(600)
    print("a press while it arrives: arriving %d, line at %s; the next one: %s" % (page.locator(".co-arrive").count(), one, line()))
    page.get_by_role("radio", name="Remove", exact=True).click()
    page.get_by_role("radio", name="Compare", exact=True).click()
    page.wait_for_timeout(200)
    print("after a brush and back: arriving", page.locator(".co-arrive").count())


def saved(page, use, staged):
    use.click()
    page.locator(".co-modal").wait_for(state="detached", timeout=60000)
    time.sleep(1)
    told(staged, "image", PICS[:1])
    with open(staged, encoding="utf-8") as f, open(json.load(f)["image"][PICS[0]], "rb") as g:
        print("sha256 of the saved picture:", hashlib.sha256(g.read()).hexdigest())


def one_clip(page, url, out, prefix, reduced, staged):
    pick(page, url, "video", CLIPS[0])
    whole = page.get_by_role("button", name="Cut out the whole clip")
    whole.wait_for(timeout=200000)
    time.sleep(2.2)
    gone = lambda: page.locator(".co-modal").count() == 0           # noqa: E731
    whole.click()
    if prefix == "before" or reduced:
        page.get_by_text("Frame 6 of").wait_for(timeout=200000)
        if reduced:
            same(page, "the strip")
        else:
            page.screenshot(path=os.path.join(out, "before_cutout-clip-working.png"))
        page.locator(".co-modal").get_by_role("button", name="Stop", exact=True).click()
        page.locator(".co-modal").wait_for(state="detached", timeout=60000)
        return
    time.sleep(.4)
    film = Film(page, page.locator(".co-modal").first.bounding_box())
    six = page.get_by_text("Frame 6 of")
    film.run(200, lambda: six.count() or gone())
    page.screenshot(path=os.path.join(out, "after_cutout-clip-working.png"))
    film.run(200, gone)
    film.frames = [f for f in film.frames if f[0] < time.time() - .6]          # not the window going
    film.save(os.path.join(out, "after_cutout-clip-motion.gif"), 760)
    yes = page.get_by_role("button", name="Yes", exact=True)       # shorter than the game's clip: loop it
    yes.wait_for()
    yes.click()
    time.sleep(4)
    told(staged, "video", CLIPS[:1])


if __name__ == "__main__":
    main()
