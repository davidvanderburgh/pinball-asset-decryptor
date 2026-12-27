"""PAD-2562: "Draft from a movie" cuts the movie into the game: pictures of the window, and the cut as a GIF at real speed.

    python scripts/shot_pad2562.py project SOURCE PROJECT                  a scratch project of some of SOURCE's clips
    python scripts/shot_pad2562.py REPO OUT PROJECT --film MOVIE --prefix before|after [--light]

The "before" code has no cut, so only its two pictures are made.  PAD_DRAFT_CACHE keeps what is read of the movie.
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402
from shot_pad2468 import PICKERS, arg  # noqa: E402

CLIPS = 90


def make_project(source, project):
    """CLIPS of the source's middling clips, spread over its list.  SOURCE is only read."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from pinball_decryptor.core import checksums
    folder = os.path.join(source, "video")
    names = sorted(n for n in os.listdir(folder) if 1000000 < os.path.getsize(os.path.join(folder, n)) < 9000000)
    os.makedirs(os.path.join(project, "video"))
    for n in names[::max(1, len(names) // CLIPS)][:CLIPS]:
        shutil.copyfile(os.path.join(folder, n), os.path.join(project, "video", n))
    checksums.generate_checksums(project)


class Screen:
    """The page's own pictures of itself, with their times."""

    def __init__(self, page):
        self.page, self.frames = page, []
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._got)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 85, "maxWidth": W, "maxHeight": H})

    def _got(self, e):
        self.frames.append((e["metadata"]["timestamp"], e["data"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def save(self, path, first, last, step=0.05, width=820):
        """The frames from *first* to *last* (times) as a looping GIF at the speed they came."""
        from PIL import Image
        self.cdp.send("Page.stopScreencast")
        keep, at = [], 0
        for t, data in self.frames:
            if first <= t <= last and t - at >= step:
                keep.append((t, Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")))
                at = t
        gaps = [max(20, round(1000 * (b[0] - a[0]))) for a, b in zip(keep, keep[1:])] + [1800]
        ims = [im.resize((width, round(width * im.height / im.width)), Image.LANCZOS).quantize(128, dither=Image.Dither.NONE)
               for _t, im in keep]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=gaps, loop=0)
        print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), sum(gaps) / 1000, os.path.getsize(path) / 1e6), flush=True)


def draft(page, out, prefix, tail):
    def shoot(name):
        page.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, tail)))
        print("shot", name, flush=True)
    b = page.get_by_role
    page.locator(".vid-draft").click()
    page.locator(".fd-modal").wait_for()
    b("button", name="Choose a movie…").click()
    page.wait_for_timeout(3000)
    b("button", name="Make the draft").click()
    t = time.time()
    # a movie read before is there at once: no picture of the reading then
    page.wait_for_function("""document.querySelector('.fd-tbl .tr:not(.th)') ||
        parseInt((document.querySelector('.fd-work .mono') || {}).textContent) >= 35""", timeout=2400000)
    if page.locator(".fd-work").count():
        shoot("draft-work")
    screen = None
    if prefix != "before":
        page.wait_for_function("""document.querySelector('.fd-tbl .tr:not(.th)') ||
            parseInt((document.querySelector('.fd-work .mono') || {}).textContent) >= 92""", timeout=2400000)
        screen = Screen(page)
    page.locator(".fd-tbl .tr:not(.th)").nth(2).wait_for(timeout=2400000)
    began = time.time()
    print("drafted in %.0f s" % (began - t), flush=True)
    if screen:
        page.wait_for_function("!document.querySelector('.fc-stage')", timeout=20000)
        ended = time.time()
        print("the cut took %.1f s" % (ended - began), flush=True)
        page.wait_for_timeout(1500)
        screen.save(os.path.join(out, "after_draft-cut-motion%s.gif" % tail), began - 1.5, ended + 1.2)
        folder = os.path.join(out, "frames%s" % tail)
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        for t, data in screen.frames:
            if began - 0.5 <= t <= ended + 0.5:
                with open(os.path.join(folder, "%05d.jpg" % round(1000 * (t - began) + 1000)), "wb") as f:
                    f.write(base64.b64decode(data))
    else:
        page.wait_for_timeout(700)
        shoot("draft-landing")
    page.wait_for_function("document.querySelectorAll('.fd-tbl .fd-still img').length > 9", timeout=120000)
    page.wait_for_timeout(9000)
    shoot("draft-review")


def main():
    if sys.argv[1] == "project":
        return make_project(*sys.argv[2:4])
    repo, out, project = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    light = "--light" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2562-")
    launcher = os.path.join(scratch, "launch.py")
    head, tail = (LAUNCHER % repo).split("from pinball_decryptor.webui import host\n")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(head + PICKERS % (arg("--film"), []) + "from pinball_decryptor.webui import host\n" + tail)
    try:
        os.remove(os.path.join(project, ".film_draft.json"))
    except OSError:
        pass
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "light" if light else "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "video")
            page.locator(".vid-tbl .tr, .vid-tbl [role=row]").nth(3).wait_for(timeout=120000)
            time.sleep(4)
            try:
                draft(page, out, prefix, "-light" if light else "")
            except Exception:
                page.screenshot(path=os.path.join(scratch, "..", "PAD-2562-failed.png"))
                raise
            finally:
                print("page errors:", errors, flush=True)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
