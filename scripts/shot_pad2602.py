"""PAD-2602 proof shots: Record a clip, on the Replace Video tab.

    python scripts/shot_pad2602.py <repo to run> <out dir> --camera "<command that takes reg | unreg | send SECONDS>"

Serves <repo> on scratch settings with a scratch project of three clips.  There is no webcam on the PC this was made on:
--camera is a stand-in one that Windows lists like any other.  It is taken away first (record-no-camera), then put back
and found with Look again.  The Screen shot shows a drawn film rather than this PC's own desktop.
<out>/after_record-webcam-motion.gif is the countdown and the start of the recording, at real speed.
"""
import io
import json
import os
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

DRAWN_SCREEN = """
from pinball_decryptor.core import video_record as _vr
_vr.screens = lambda: [{"id": "1", "name": "The screen (1920 \\u00d7 1080)", "ways": [["-re", "-stream_loop", "-1", "-i", %r]]}]
"""


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    camera = sys.argv[sys.argv.index("--camera") + 1].split(" ")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2602-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "video"))
    drawn = os.path.join(scratch, "drawn.mp4")
    jobs = [threading.Thread(target=stock, args=(os.path.join(project, rel), k)) for k, rel in enumerate(RELS)]
    jobs.append(threading.Thread(target=film, args=(drawn, 8)))
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()
    checksums.generate_checksums(project)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        body = LAUNCHER % repo
        at = body.index("from pinball_decryptor")
        f.write(body[:at] + (DRAWN_SCREEN % drawn).lstrip() + body[at:])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    subprocess.run(camera + ["unreg"], check=True)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    name, sender = os.path.basename(RELS[0]), None
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
                                     ).new_page(viewport={"width": W, "height": H})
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
            row = page.locator(".vid-tbl").get_by_text(name).first
            row.wait_for(timeout=30000)
            time.sleep(2)

            def shot(what):
                page.screenshot(path=os.path.join(out, "after_%s.png" % what))
            row.click()
            time.sleep(2)
            shot("replacement-pane")
            row.click(button="right")
            page.wait_for_selector("text=Play original")
            time.sleep(0.6)
            shot("row-menu")
            page.get_by_text("Record a clip…").last.click()
            modal = page.locator(".vr-modal")
            modal.get_by_role("button", name="No camera found").wait_for(timeout=30000)
            time.sleep(0.4)
            shot("record-no-camera")
            subprocess.run(camera + ["reg"], check=True)
            sender = subprocess.Popen(camera + ["send", "70"])
            time.sleep(1.5)
            modal.get_by_role("button", name="Look again").click()
            ready = modal.get_by_role("button", name="Record", exact=True)
            page.wait_for_selector(".vr-box", timeout=30000)
            time.sleep(1)
            shot("record-webcam")
            modal.get_by_text("Screen", exact=True).first.click()
            time.sleep(0.5)
            page.wait_for_function("() => { const i = document.querySelector('.vr-pic img'); return i && !i.className && i.naturalWidth; }", timeout=20000)
            time.sleep(1.5)
            shot("record-screen")
            modal.get_by_text("Webcam", exact=True).first.click()
            page.wait_for_selector(".vr-pic img.vr-mirror", timeout=20000)
            time.sleep(1.5)
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")      # a driven page stands still otherwise
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".vr-box", timeout=20000)
            time.sleep(1.5)
            box = modal.bounding_box()
            clip = {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}
            frames, t0 = [], time.time()

            def grab(until):
                while time.time() - t0 < until and not page.locator(".cc-modal").count():
                    time.sleep(max(0, len(frames) / 12 - (time.time() - t0)))
                    frames.append((time.time() - t0, page.screenshot(clip=clip, type="jpeg", quality=90)))
            grab(0.5)
            ready.click()
            grab(8.5)
            page.wait_for_function("(document.querySelector('.vr-modal')?.innerText || '').includes('0:07')", timeout=60000)
            shot("record-webcam-recording")
            modal.get_by_role("button", name="Stop").click()
            page.wait_for_selector(".cc-box", timeout=30000)
            page.evaluate("""() => new Promise((ok) => { const i = new Image(); i.onload = i.onerror = ok;
                i.src = document.querySelector(".cc-cells i").style.backgroundImage.slice(5, -2); })""")     # its strip
            time.sleep(1)
            shot("recording-in-cutter")
            page.locator(".cc-modal").get_by_role("button", name="Use in this slot").click()
            for _ in range(120):                             # it may ask about a clip larger than the original
                ok = page.get_by_role("button", name="OK", exact=True)
                if ok.count():
                    ok.first.click()
                elif not page.locator(".cc-modal").count() and page.get_by_text("Recording (part).mp4").count():
                    break
                time.sleep(0.5)
            else:
                shot("stuck")
                raise SystemExit("the clip did not reach the list")
            time.sleep(2)
            shot("recording-in-list")
            from PIL import Image
            ims = [Image.open(io.BytesIO(b)).convert("RGB") for _t, b in frames]
            ims = [i.resize((760, round(i.height * 760 / i.width)), Image.LANCZOS).quantize(96, dither=0) for i in ims]
            times = [f[0] for f in frames] + [frames[-1][0] + 1]
            gif = os.path.join(out, "after_record-webcam-motion.gif")
            ims[0].save(gif, save_all=True, append_images=ims[1:],
                        duration=[max(20, int(1000 * (b - a))) for a, b in zip(times, times[1:])], loop=0)
            print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), times[-1], os.path.getsize(gif) / 1e6))
            for d in ("Recorded clips", "Cut clips"):
                print(d, os.listdir(os.path.join(project, d)))
            print("page errors:", errors)
    finally:
        proc.kill()
        if sender:
            sender.kill()


if __name__ == "__main__":
    main()
