"""PAD-2710 proof shots: Make a sound, on the Audio tab.

    python scripts/shot_pad2710.py <repo to run> <out dir> --prefix before|after [--payloads DIR] [--lang de] [--heads]

Serves <repo> on scratch settings with a scratch project of three made-up sounds.  Before: the Audio tab with a sound
selected.  After: the same, then the window asking, working and done, for real, on this PC's processor, and
<out>/after_make-sound-motion.gif of one go.  --payloads is a download folder that already holds the model
(1.7 GB for each of the two kinds); without it the first use downloads it.
"""
import array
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
from shot_pad2463 import LAUNCHER, gif  # noqa: E402

W, H = 1500, 1000
EFFECT, BED = "coin_drop.wav", "attract_music.wav"
EFFECT_WORDS = "a heavy coin dropping into a metal slot, short echo"
BED_WORDS = "slow spooky organ music with deep drums, haunted house"


def tone(path, seconds, level):
    rate, rnd = 44100, random.Random(5)
    data = array.array("h")
    for i in range(int(seconds * rate)):
        t = i / rate
        v = math.sin(2 * math.pi * 330 * t) * math.exp(-3 * (t % 1.0)) + 0.1 * rnd.uniform(-1, 1)
        data.extend([int(v * level * 32000)] * 2)
    with wave.open(path, "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(data.tobytes())


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    prefix = opt("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2710-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "audio"))
    for name, seconds, level in ((EFFECT, 4, .5), (BED, 20, .3), ("ball_launch.wav", 1.5, .6)):
        tone(os.path.join(project, "audio", name), seconds, level)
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
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
                   "PAD_PAYLOAD_DIR": os.path.abspath(opt("--payloads") or os.path.join(scratch, "cache")),
                   "PAD_NO_TOOL_DOWNLOAD": ""})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(
                viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            page.get_by_text(EFFECT).first.wait_for(timeout=60000)
            time.sleep(2)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def row(name):
                page.get_by_text(name).first.click()
                time.sleep(1.2)
            row(EFFECT)
            shot("audio-tab")
            if prefix == "after":
                after(page, api, out, shot, row, opt("--lang"))
            print("page errors:", errors)
            print("project:", project)
    finally:
        proc.terminate()


def heads(page, shot):
    """The buttons over the Replacement pane stay inside it, wide or narrow."""
    for wide in (W, 1280, 1100):
        page.set_viewport_size({"width": wide, "height": H})
        time.sleep(0.6)
        print(wide, "over the edge:", page.evaluate(
            "[...document.querySelectorAll('.aud-pane-hd')].map(h => [Math.round(h.scrollWidth - h.clientWidth), "
            "Math.round(h.getBoundingClientRect().height)])"))
        if "--heads" in sys.argv:
            shot("heads-%d" % wide)
    page.set_viewport_size({"width": W, "height": H})
    time.sleep(0.6)


def after(page, api, out, shot, row, lang):
    opener = page.get_by_role("button", name="Make a sound…")
    box = page.locator(".mksnd textarea")
    stop = page.locator(".modal button", has_text="Stop")
    takes = page.locator(".mksnd .aud-split-part")
    if "--heads" in sys.argv:               # only the button row, nothing made
        api("audio.voice_close")
        heads(page, shot)
        return
    opener.click()
    box.wait_for()
    time.sleep(0.6)
    box.fill(EFFECT_WORDS)
    if lang:
        api("ui.set_language", lang)
        time.sleep(2)
        shot("make-sound-" + lang)
        return
    shot("make-sound-ask")
    frames, t0 = [], time.time()
    clip = {"x": 250, "y": 60, "width": 1000, "height": 880}

    def grab():
        frames.append((time.time() - t0, page.screenshot(clip=clip)))

    def go(mid_shot=None, film=False):
        t = time.time()
        page.locator(".mksnd-go").click()
        stop.wait_for(timeout=20000)
        shown = False
        while time.time() - t < 900 and stop.count():
            if film:
                grab()
            if mid_shot and takes.count() == 1 and not shown:
                shown = True
                time.sleep(1.5)
                shot(mid_shot)
            time.sleep(0.05)
        print("3 takes: %.1f s, %d shown" % (time.time() - t, takes.count()))
    grab()
    go(film=True)
    end = time.time() + 2.5
    while time.time() < end:
        grab()
    gif(frames, os.path.join(out, "after_make-sound-motion.gif"))
    shot("make-sound-done")
    takes.nth(1).get_by_role("button", name="Use as replacement").click()
    time.sleep(2)
    shot("make-sound-in-use")
    heads(page, shot)
    if box.count():
        page.keyboard.press("Escape")
        time.sleep(0.5)
    row(BED)
    opener.click()
    box.wait_for()
    box.fill(BED_WORDS)
    time.sleep(0.6)
    shot("make-sound-music-ask")
    go("make-sound-working")
    time.sleep(1)
    shot("make-sound-music-done")


if __name__ == "__main__":
    main()
