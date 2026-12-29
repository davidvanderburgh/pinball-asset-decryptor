"""PAD-2675 proof shots: left and right speaker lights with steps of their own on the Expression lights tab.

    python scripts/shot_pad2675.py <repo> <out_dir> before|after

Serves <repo> on a scratch project of Led Zeppelin LE 1.22 (its card read in place, PAD2675_CARD; one made-up song)
whose show chases round the speaker lights. Before: both rings turn the same way. After: "Left and right apart" is
ticked and the right ring's step made Chase down, on the page itself; also recorded moving.
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import io
import json
import math
import os
import shutil
import site
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD2675_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
                                          r"\led_zeppelin_le-1_22_0.Release.8G.sdcard.raw")
SONG = "idx0415 - music.wav"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _tune(path, secs, hz=220):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        out = bytearray()
        for i in range(int(secs * 22050)):
            t = i / 22050.0
            env = (0.25 + 0.75 * math.exp(-6 * (t % 0.5))) * min(1.0, 0.3 + t / secs)
            out += struct.pack("<h", int(20000 * env * math.sin(2 * math.pi * hz * t)))
        w.writeframes(bytes(out))


def _project(repo, scratch):
    dst = os.path.join(scratch, "Led Zeppelin")
    os.makedirs(os.path.join(dst, "audio"))
    _tune(os.path.join(dst, "audio", SONG), 40)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import cab_shows as CS
    write_extract_source(dst, CARD)
    show = {"name": "Circles", "slot": 415, "loop": True,
            "blades": [CS.step("sweep_up", 5000, "#ffb000", "#201000"), CS.step("sweep_down", 5000, "#ffb000", "#201000")],
            "speakers": [CS.step("chase_up", 10000, "#00a0ff", "#000018", 120)]}
    staged_changes.save(dst, {CS.STAGED_KEY: {"shows": [CS.norm_show(show)]}})
    return dst


def _gif(page, path, secs=4.0):
    """The cabinet as it plays, at real speed (each frame held as long as it took)."""
    from PIL import Image
    box = page.locator(".xl-stage .xl-cab").first.bounding_box()
    box["height"] = box["height"] * 0.24                    # the backbox
    shots, t0 = [], time.time()
    while time.time() - t0 < secs:
        shots.append((time.time(), Image.open(io.BytesIO(page.screenshot(clip=box))).convert("RGB")))
    ends = [at for at, _im in shots[1:]] + [time.time()]
    ims = [im.resize((im.width * 2, im.height * 2)) for _at, im in shots]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                duration=[max(20, int(1000 * (e - at))) for (at, _im), e in zip(shots, ends)])
    print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


def main():
    repo, out_dir, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    base = r"C:\tmp\PAD-2675"
    os.makedirs(base, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    project = _project(repo, scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_input": CARD, "extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    lights = lambda: webui_shot.state(url).get("lights") or {}  # noqa: E731
    shot = lambda n: os.path.join(out_dir, n)               # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "lights")
            deadline = time.time() + 240
            while time.time() < deadline:
                x = lights()
                if not x.get("reading") and x.get("lights") and x.get("songs"):
                    break
                time.sleep(1)
            time.sleep(3)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            x = lights()
            print("lights", len(x.get("lights") or []), "songs", len(x.get("songs") or []), "why", x.get("why"), flush=True)
            if when == "after":
                page.locator(".xl-tl .chk", has_text="Left and right apart").nth(1).click()
                time.sleep(1)
                page.locator(".xl-tl-row").last.locator(".xl-bar").first.click()
                time.sleep(1)
                page.locator(".xl-step select").first.select_option(label="Chase down")
                time.sleep(2)
                print("saved", json.dumps(lights()["shows"][0])[:700], flush=True)
            else:
                page.locator(".xl-tl-row").last.locator(".xl-bar").first.click()
                time.sleep(1)
            page.locator(".xl-transport button").first.click()
            time.sleep(1.3)
            page.screenshot(path=shot("%s_lights-speakers.png" % when))
            _gif(page, shot("%s_lights-speakers-motion.gif" % when))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
