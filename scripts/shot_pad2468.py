"""Pictures of the Replace Video tab for PAD-2468 (First draft from a movie), driven on a real project.

    python scripts/shot_pad2468.py REPO OUT PROJECT --prefix before
    python scripts/shot_pad2468.py REPO OUT PROJECT --film MOVIE --songs FOLDER

With --film: the draft window at every step, and <out>/after_draft-motion.gif of the review at real speed.  PROJECT is a
scratch copy: its draft is started over, and what is kept is used in it.
"""
import glob
import io
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402


PICKERS = """
from pinball_decryptor.webui import compat
compat.filedialog.askopenfilename = lambda **k: %r
compat.filedialog.askopenfilenames = lambda **k: tuple(%r)
"""


def arg(name):
    return os.path.abspath(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else ""


def draft(page, api, url, out):
    """The draft, from the button to the clips in their slots."""
    from PIL import Image

    def shoot(name):
        page.wait_for_timeout(500)
        page.screenshot(path=os.path.join(out, "after_%s.png" % name))
        print("shot", name, flush=True)
    b = page.get_by_role
    page.locator(".vid-draft").click()
    page.locator(".fd-modal").wait_for()
    shoot("draft-start-empty")
    b("button", name="Choose a movie…").click()
    b("button", name="Choose songs…").click()
    page.wait_for_timeout(3000)
    shoot("draft-start")
    t = time.time()
    b("button", name="Make the draft").click()
    page.wait_for_timeout(6000)
    shoot("draft-working")
    page.locator(".fd-tbl .tr").nth(2).wait_for(timeout=1200000)
    print("drafted in %.0f s" % (time.time() - t), flush=True)
    page.wait_for_function("document.querySelectorAll('.fd-tbl .fd-still img').length > 9", timeout=120000)
    page.wait_for_timeout(9000)
    shoot("draft-review")
    page.locator(".fd-side2 button", has_text="Change…").click()
    page.locator(".cc-strip").wait_for(timeout=120000)
    page.wait_for_timeout(3000)
    shoot("draft-change")
    b("button", name="Later", exact=True).click()
    page.wait_for_timeout(800)
    page.locator(".cc-strip").wait_for(timeout=120000)
    b("button", name="Use this part").click()
    page.locator(".cc-modal").wait_for(state="detached", timeout=30000)
    if page.locator(".fd-more").count():
        page.locator(".fd-more").click()
        shoot("draft-left-out")
        page.locator(".fd-more").click()
    page.locator(".fd-bar .seg button", has_text="Music").click()
    page.wait_for_timeout(3000)
    shoot("draft-music")
    page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(0).click()
    page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(1).click()
    page.locator(".fd-bar .seg button", has_text="Clips").click()

    # the motion: the review at real speed, two rows decided and one asked for another part
    page.goto(url + ("&" if "?" in url else "?") + "motion=1")
    page.wait_for_timeout(3000)
    if not page.locator(".fd-modal").count():       # the window is still open after a reload
        page.locator(".vid-draft").click()
    page.locator(".fd-pair video").nth(1).wait_for(timeout=60000)
    page.wait_for_timeout(5000)
    page.locator(".fd-tbl .tr").nth(2).locator(".fd-still").first.click()     # one that is still to be decided
    page.wait_for_timeout(2500)
    cdp, frames = page.context.new_cdp_session(page), []

    def got(e):
        frames.append((e["metadata"]["timestamp"], e["data"]))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
    cdp.on("Page.screencastFrame", got)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 80, "maxWidth": 900, "maxHeight": 700})
    page.wait_for_timeout(2500)
    page.locator(".fd-big button", has_text="Keep").click()
    page.wait_for_timeout(3000)
    page.locator(".fd-big button", has_text="Another").click()
    page.wait_for_timeout(3500)
    page.locator(".fd-big button", has_text="Drop").click()
    page.wait_for_timeout(2500)
    cdp.send("Page.stopScreencast")
    import base64
    keep, last = [], 0
    for at, data in frames:
        if at - last >= 0.12:
            keep.append((at, Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")))
            last = at
    gaps = [max(20, round(1000 * (b2[0] - a[0]))) for a, b2 in zip(keep, keep[1:])] + [400]
    ims = [im.resize((760, round(760 * im.height / im.width)), Image.LANCZOS).quantize(96, dither=Image.Dither.NONE) for _t, im in keep]
    gif = os.path.join(out, "after_draft-review-motion.gif")
    ims[0].save(gif, save_all=True, append_images=ims[1:], duration=gaps, loop=0)
    print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), sum(gaps) / 1000, os.path.getsize(gif) / 1e6), flush=True)

    page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(3).click()
    page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(5).click()
    page.wait_for_timeout(500)
    page.locator(".fd-modal .ft .btn.primary").click()
    page.wait_for_timeout(1500)
    shoot("draft-using")
    page.locator(".fd-modal .note.ok").wait_for(timeout=300000)
    shoot("draft-used")
    page.locator(".fd-modal .ft button", has_text="Close").click()
    page.wait_for_timeout(1500)
    shoot("video-tab")


def main():
    repo, out, project = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2468-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        text = LAUNCHER % repo
        if arg("--film"):
            head, tail = text.split("from pinball_decryptor.webui import host\n")
            songs = sorted(glob.glob(os.path.join(arg("--songs"), "*"))) if arg("--songs") else []
            text = head + PICKERS % (arg("--film"), songs) + "from pinball_decryptor.webui import host\n" + tail
            try:
                os.remove(os.path.join(project, ".film_draft.json"))
            except OSError:
                pass
        f.write(text)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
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
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "video")
            page.locator(".vid-tbl .tr, .vid-tbl [role=row]").nth(3).wait_for(timeout=120000)
            time.sleep(4)
            if arg("--film"):
                try:
                    draft(page, api, url, out)
                except Exception:
                    page.screenshot(path=os.path.join(out, "failed.png"))
                    raise
            else:
                page.screenshot(path=os.path.join(out, "%s_video-tab.png" % prefix))
            print("page errors:", errors)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
