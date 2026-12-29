"""PAD-2677 proof shots: the top and bottom speaker lights of a Spike 3 cabinet, each with steps of its own.

    python scripts/shot_pad2677.py <repo> <out_dir> before|after

Serves <repo> on a scratch project of Fallout LE 0.83 (its card read in place, PAD2677_CARD; one made-up song). Before:
each side of the backbox is one ring of lights, playing one row of steps. After: both ticks are on and the four rings
have the colors of silentcorp_co's photo (left: yellow over blue, right: blue over yellow), top and bottom turning
opposite ways, all done on the page itself; also recorded moving.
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

CARD = os.environ.get("PAD2677_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike3"
                                          r"\fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw")
SONG = "music_cat01_0000.wav"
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
    dst = os.path.join(scratch, "Fallout")
    os.makedirs(os.path.join(dst, "audio"))
    _tune(os.path.join(dst, "audio", SONG), 40)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import cab_shows as CS, sound_modes as SMo
    write_extract_source(dst, CARD)
    show = {"name": "Circles", "slot": SMo.slot_key("audio/" + SONG), "loop": True,
            "blades": [CS.step("sweep_up", 5000, "#0050ff", "#000018"), CS.step("sweep_down", 5000, "#0050ff", "#000018")],
            "speakers": [CS.step("chase_up", 10000, "#ffb000", "#201000", 150)]}
    staged_changes.save(dst, {CS.STAGED_KEY: {"shows": [CS.norm_show(show)]}})
    return dst


def _gif(page, path, secs=4.0):
    """The cabinet as it plays, at real speed (each frame held as long as it took)."""
    from PIL import Image
    box = page.locator(".xl-stage .xl-cab").first.bounding_box()
    box["height"] = box["height"] * 0.25                    # the backbox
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
    base = r"C:\tmp\PAD-2677"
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
                for word in ("left and right apart", "top and bottom apart"):
                    page.locator(".xl-tl .chk", has_text="Speaker lights: " + word).click()
                    time.sleep(1)
                for row, fx, a, b in (("left bottom", "Chase down", "#0050ff", "#000018"),
                                      ("right top", "Chase up", "#0050ff", "#000018"),
                                      ("right bottom", "Chase down", "#ffb000", "#201000")):
                    page.locator(".xl-tl-row", has_text="Speaker lights: " + row).locator(".xl-bar").first.click()
                    time.sleep(0.5)
                    page.locator(".xl-step select").first.select_option(label=fx)
                    for n, c in enumerate((a, b)):
                        page.locator(".xl-step input[type=color]").nth(n).fill(c)
                    time.sleep(1)
                print("saved", json.dumps(lights()["shows"][0])[:1500], flush=True)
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
