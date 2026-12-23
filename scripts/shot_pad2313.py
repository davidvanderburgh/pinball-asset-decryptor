"""PAD-2313 proof shots: Use part of a song, on the Audio tab.

    python scripts/shot_pad2313.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project: a 29 second stock sound whose replacement is a 90 second
song.  Both: the tab and the right-click menu.  After: the window on the song with 29 seconds kept, the cut in the
list, and <out>/after_song-cut-motion.gif: the kept part slid along the song and played, at real speed.
"""
import array
import io
import json
import math
import os
import random
import site
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1916 import SONGS, tone  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402


def song(path, seconds=90, rate=22050):
    """Something with a beat, and quiet and loud stretches: a stand-in song."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rnd = random.Random(5)
    loud = (.25, .3, .55, .6, .95, .9, .5, .45, 1.0, .95, .6, .2)
    notes = (110, 131, 165, 147, 196, 165, 131, 123)
    out = array.array("h")
    beats = [rnd.uniform(.6, 1) for _ in range(int(seconds * 2) + 2)]
    for i in range(int(seconds * rate)):
        t = i / rate
        b = t * 2
        f = notes[int(b / 2) % 8]
        env = loud[int(t / seconds * 12)] * beats[int(b)] * (.35 + .65 * math.exp(-5 * (b % 1)))
        v = env * (math.sin(2 * math.pi * f * t) + .5 * math.sin(2 * math.pi * f * 2 * t) + .3 * math.sin(2 * math.pi * f * 3 * t))
        s = int(15000 * v)
        out.append(s)
        out.append(s)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(out.tobytes())


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2313-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):
        tone(os.path.join(project, rel), 29 if not k else 6, -10, 196 + 30 * k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine", "My song.wav")
    song(mine)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {SONGS[0]: mine}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
                                     ).new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            page.wait_for_selector("text=idx0003.wav", timeout=30000)
            time.sleep(2)

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def ready(url_more=""):
                if url_more:
                    page.goto(url + ("&" if "?" in url else "?") + url_more)
                    page.wait_for_function("window.__padReady === true", timeout=60000)
                    page.wait_for_selector("text=idx0003.wav", timeout=30000)
                    time.sleep(2)
                page.locator(".aud-tbl").get_by_text("idx0003.wav").first.click()
                time.sleep(1.5)
            ready()
            for wide in (1200, 1300, W):                # does the Replacement pane's row of buttons fit?
                page.set_viewport_size({"width": wide, "height": H})
                time.sleep(0.4)
                print("%d wide, buttons past the edge by px:" % wide, page.evaluate(
                    "[...document.querySelectorAll('.aud-pane-hd')].map(h => Math.round(h.scrollWidth - h.clientWidth))"))
            shot("audio-tab")
            page.locator(".aud-tbl").get_by_text("idx0003.wav").first.click(button="right")
            page.wait_for_selector("text=Play replacement")
            time.sleep(0.6)
            shot("audio-menu")
            if prefix == "after":
                page.get_by_text("Use part of a song…").last.click()
                page.wait_for_selector(".vs-band", timeout=30000)
                time.sleep(1)
                shot("song-cut-first")
                start = page.get_by_label("Starts at", exact=True)
                start.fill("0:30")
                start.press("Enter")
                time.sleep(0.5)
                shot("song-cut")
                page.keyboard.press("Escape")
                time.sleep(0.5)
                ready("motion=1")
                page.get_by_role("button", name="Use part…").click()
                page.wait_for_selector(".vs-band", timeout=30000)
                time.sleep(1)
                box = page.locator(".vs-modal").bounding_box()
                clip = {"x": box["x"] - 12, "y": box["y"] - 12, "width": box["width"] + 24, "height": box["height"] + 24}
                frames, t0 = [], time.time()

                def grab():
                    frames.append((time.time() - t0, page.screenshot(clip=clip)))
                for _ in range(4):
                    grab()
                b, wave_ = page.locator(".vs-band").bounding_box(), page.locator(".vs-wave").bounding_box()
                x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                for i in range(1, 25):
                    page.mouse.move(x + wave_["width"] * .4 * i / 24, y)
                    grab()
                page.mouse.up()
                for _ in range(4):
                    grab()
                page.locator(".vs-modal").get_by_role("button", name="Play").click()
                end = time.time() + 5
                while time.time() < end:
                    grab()
                page.locator(".vs-modal").get_by_role("button", name="Stop").click()
                for _ in range(3):
                    grab()
                page.locator(".vs-modal").get_by_role("button", name="Use in this slot").click()
                page.wait_for_selector("text=My song (part).wav")
                time.sleep(1.5)
                shot("song-cut-in-list")
                from PIL import Image
                ims = [Image.open(io.BytesIO(b)).convert("RGB").quantize(200, dither=0) for _t, b in frames]
                times = [f[0] for f in frames] + [frames[-1][0] + 1.5]
                ims[0].save(os.path.join(out, "after_song-cut-motion.gif"), save_all=True, append_images=ims[1:],
                            duration=[max(20, int(1000 * (b - a))) for a, b in zip(times, times[1:])], loop=0)
                print("gif: %d frames, %.1f s" % (len(ims), times[-1]))
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    cut = json.load(f)["audio"][SONGS[0]]
                with wave.open(cut) as w:
                    print(cut, w.getnframes() / w.getframerate(), "s")
            print("page errors:", errors)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
