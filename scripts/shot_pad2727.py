"""PAD-2727 proof shots: Record a clip counts you in, stops at the slot's length and lands the clip on its row.

    python scripts/shot_pad2727.py <repo to run> <out dir> [--prefix before] [--reduced] [--maker jjp]

Serves <repo> on scratch settings with a scratch project of three 5 second clips.  The webcam, the screen and the
microphone are drawn ones, so no real camera, desktop or sound is in a picture.  Without --prefix before it also makes
<out>/after_record-webcam-take-motion.gif at real speed (the page opened with ?motion=1).  With --reduced it makes only the
shots with the computer set to reduce motion; the two can run side by side.
"""
import base64
import io
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402
from shot_pad2344 import RELS, film, stock  # noqa: E402

STAND_INS = """
import array as _array, math as _math, threading as _threading, time as _time
from pinball_decryptor.core import video_record as _vr, voice_record as _voice
_way = ["-re", "-stream_loop", "-1", "-i", %r]
_vr.cameras = lambda: [{"id": "cam", "name": "Desk webcam", "input": "cam"}]
_vr.camera_ways = lambda cam: [_way]
_vr.screens = lambda: [{"id": "1", "name": "The screen (1920 \\u00d7 1080)", "ways": [_way]}]
_voice.why_not = lambda: ""
_voice.inputs = lambda refresh=True: ["Desk microphone"]
_voice._sounddevice = lambda: object()
def _open(self, sd, name):
    def talk():
        t, n = 0.0, self.rate // 20
        while not self._done:
            loud = 9000 * abs(_math.sin(t * 2.3)) * (0.35 + 0.65 * abs(_math.sin(t * 7.1))) + 60
            self.feed(_array.array("h", (int(loud * _math.sin(i * .05)) for i in range(n))).tobytes())
            t += 0.05
            _time.sleep(0.05)
    _threading.Thread(target=talk, daemon=True).start()
_voice.Recorder._open = _open
"""


def reel(frames, gif, width=840, fps=16):
    """*frames* ``[(seconds, jpeg)]`` as a looping GIF at the speed they came."""
    from PIL import Image
    end, kept = frames[-1][0], []
    at = frames[0][0]
    k = 0
    while at <= end:                                    # the picture there was at each step
        while k + 1 < len(frames) and frames[k + 1][0] <= at:
            k += 1
        kept.append(frames[k][1])
        at += 1 / fps
    ims, lens, last = [], [], None
    for jpeg in kept:
        if jpeg is last:
            lens[-1] += round(1000 / fps)
            continue
        last = jpeg
        im = Image.open(io.BytesIO(jpeg)).convert("RGB")
        ims.append(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS).quantize(96, dither=0))
        lens.append(round(1000 / fps))
    lens[-1] += 1200
    ims[0].save(gif, save_all=True, append_images=ims[1:], duration=lens, loop=0)
    print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), sum(lens) / 1000, os.path.getsize(gif) / 1e6))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    maker = sys.argv[sys.argv.index("--maker") + 1] if "--maker" in sys.argv else "stern"
    after, reduced = prefix != "before", "--reduced" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2727-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "video"))
    drawn = os.path.join(scratch, "drawn.mp4")
    jobs = [threading.Thread(target=stock, args=(os.path.join(project, rel), k)) for k, rel in enumerate(RELS)]
    jobs.append(threading.Thread(target=film, args=(drawn, 20)))
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()
    checksums.generate_checksums(project)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        body = LAUNCHER % repo
        at = body.index("from pinball_decryptor")
        f.write(body[:at] + (STAND_INS % drawn).lstrip() + body[at:])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    name = os.path.basename(RELS[0])

    def path(what):
        return os.path.join(out, "%s_%s.png" % (prefix, what))

    def opened(browser, **how):
        page = browser.new_context(viewport={"width": W, "height": H}, **how).new_page()
        page.set_default_timeout(15000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                             " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
        page.goto(url + ("&" if "?" in url else "?") + "motion=1")
        page.wait_for_function("window.__padReady === true", timeout=60000)
        return page

    def window(page):
        """Open the window for the first clip, with the microphone picked."""
        row = page.locator(".vid-tbl").get_by_text(name).first
        row.wait_for(timeout=30000)
        time.sleep(2)
        row.click()
        time.sleep(1.5)
        row.click(button="right")
        page.get_by_text("Record a clip…").last.click()
        page.wait_for_selector(".vr-box", timeout=30000)
        modal = page.locator(".vr-modal")
        modal.locator(".vs-line select").last.select_option(label="Desk microphone")
        page.mouse.move(W / 2, H - 4)
        time.sleep(1.2)
        return modal

    errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
            page = opened(browser, **({"reduced_motion": "reduce"} if reduced else {}))
            api("ui.pick_manufacturer", maker)
            time.sleep(1)
            if maker == "stern":
                api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "video")
            modal = window(page)
            if reduced:
                modal.get_by_role("button", name="Record", exact=True).click()
                page.mouse.move(W / 2, H - 4)
                page.wait_for_selector(".vr-count")
                page.wait_for_timeout(1250)
                page.screenshot(path=path("record-reduced-motion-countin"))
                page.wait_for_selector(".vr-clock")
                page.wait_for_timeout(3300)
                page.screenshot(path=path("record-reduced-motion"))
                page.wait_for_selector(".cc-box", timeout=30000)
                print("reduced motion: the take ended by itself; page errors:", errors)
                return
            frames = []
            if after:
                page.screenshot(path=path("record-ready"))
                cdp = page.context.new_cdp_session(page)

                def got(e):
                    frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
                    cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
                cdp.on("Page.screencastFrame", got)
                cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 88, "maxWidth": 1000, "maxHeight": 643})
                page.wait_for_timeout(500)
            modal.get_by_role("button", name="Record", exact=True).click()
            page.mouse.move(W / 2, H - 4)
            page.wait_for_selector(".vr-dial, .vr-count", timeout=20000)
            page.wait_for_timeout(1250)
            page.screenshot(path=path("record-countin"))
            page.wait_for_selector(".vr-dial.small, .vr-clock", timeout=20000)
            page.wait_for_timeout(3300)
            page.screenshot(path=path("record-taking"))
            if after:                                           # it ends by itself
                page.wait_for_selector(".cc-box", timeout=30000)
            else:
                page.wait_for_timeout(2000)
                modal.get_by_role("button", name="Stop").click()
                page.wait_for_selector(".cc-box", timeout=30000)
            page.wait_for_timeout(1800)
            use = page.locator(".cc-modal").get_by_role("button", name="Use in this slot")
            if after:
                page.evaluate("""() => { window.__flew = null; const see = () => { const g = document.querySelector('.drop-ghost');
                    if (g && !window.__flew) window.__flew = Date.now() / 1000; if (!window.__flew) requestAnimationFrame(see); }; see(); }""")
            use.click()
            page.wait_for_function("() => !document.querySelector('.cc-modal')", timeout=60000)
            if after:
                page.wait_for_timeout(2600)
                cdp.send("Page.stopScreencast")
                flew = page.evaluate("window.__flew")
                print("frames:", len(frames), "flight seen:", bool(flew))
                mid = min(frames, key=lambda f: abs(f[0] - (flew or frames[-1][0]) - 0.3))
                from PIL import Image
                Image.open(io.BytesIO(mid[1])).save(path("clip-kept"))
                reel(frames, os.path.join(out, "after_record-webcam-take-motion.gif"))
            else:
                page.wait_for_timeout(250)
                page.screenshot(path=path("clip-kept"))
            page.wait_for_selector("text=Recording (part).mp4", timeout=60000, state="attached")
            for d in ("Recorded clips", "Cut clips"):
                for f in sorted(os.listdir(os.path.join(project, d))):
                    if f.endswith((".mp4", ".mov")):
                        said = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                               "stream=nb_read_frames,duration", "-of", "csv=p=0", os.path.join(project, d, f)],
                                              capture_output=True, text=True).stdout.strip()
                        print(d, f, "seconds,pictures:", said)
            print("page errors:", errors)
    finally:
        proc.kill()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
