"""PAD-2683 proof shots: the game's own light shows made into patterns, edited light by light.

    python scripts/shot_pad2683.py <repo> <out_dir> before|after

Serves <repo> on a scratch project of Fallout LE 0.83 (its card read in place, PAD2683_CARD) with a made-up tune in the
place of one of the songs it has a show for. Before: the game's own show can only be played, or played by a step of a
show of yours. After: it opens in the light by light editor, a part of it is kept as a pattern, a few lights get
other colors, and a step plays a pattern over and over; the editor is also recorded playing.
Needs Playwright (the user site-packages one) and the installed Edge.
"""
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
from shot_pad2677 import LAUNCHER, _tune  # noqa: E402

CARD = os.environ.get("PAD2683_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike3"
                                          r"\fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw")
SONG = "music_cat09_0000.wav"                               # the song of request 103, whose show is 35 s


def _project(repo, scratch):
    dst = os.path.join(scratch, "Fallout")
    os.makedirs(os.path.join(dst, "audio"))
    _tune(os.path.join(dst, "audio", SONG), 35)
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _gif(page, sel, path, secs=5.0, width=760):
    from PIL import Image
    box = page.locator(sel).first.bounding_box()
    shots, t0 = [], time.time()
    while time.time() - t0 < secs:
        shots.append((time.time(), Image.open(io.BytesIO(page.screenshot(clip=box))).convert("RGB")))
    ends = [at for at, _im in shots[1:]] + [time.time()]
    ims = [im.resize((width, int(im.height * width / im.width))) for _at, im in shots]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                duration=[max(20, int(1000 * (e - at))) for (at, _im), e in zip(shots, ends)])
    print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


def _before(page, shot):
    page.locator(".xl-edit button", has_text="Make it a show of mine").click()
    time.sleep(2)
    page.locator(".xl-tl-row .xl-bar").first.click()
    time.sleep(0.5)
    page.locator(".xl-scrub").evaluate("(e) => { e.value = 12000; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    time.sleep(1)
    page.screenshot(path=shot("before_lights-frames.png"))
    page.screenshot(path=shot("before_lights-patterns.png"))


def _drag(page, sel, x0, y0, x1, y1):
    """A drag over *sel*, its ends as parts of its box."""
    b = page.locator(sel).first.bounding_box()
    at = lambda x, y: (b["x"] + b["width"] * x, b["y"] + b["height"] * y)      # noqa: E731
    page.mouse.move(*at(x0, y0))
    page.mouse.down()
    page.mouse.move(*at((x0 + x1) / 2, (y0 + y1) / 2))
    page.mouse.move(*at(x1, y1))
    page.mouse.up()
    time.sleep(0.4)


def _after(page, shot):
    do = lambda name: page.locator(".xl-fr button", has_text=name).first.click()   # noqa: E731
    page.locator(".xl-edit button", has_text="Edit its lights").click()
    page.wait_for_selector(".xl-fr-lines canvas", timeout=60000)
    page.set_viewport_size({"width": 1600, "height": 1180})             # the whole editor in one picture
    time.sleep(2)
    page.screenshot(path=shot("scratch_open.png"))
    for _i in range(4):
        page.locator(".xl-fr-time .hd button").nth(1).click()
    time.sleep(0.5)
    _drag(page, ".xl-fr-lines", 0.25, 0.10, 0.6, 0.16)                 # a few lights of a blade over a second or so
    page.locator(".xl-fr .xl-swatch").nth(11).click()
    do("Set color")
    _drag(page, ".xl-fr-lines", 0.35, 0.90, 0.7, 0.97)                 # and of a speaker
    page.locator(".xl-fr .xl-swatch").nth(6).click()
    do("Set color")
    time.sleep(0.5)
    page.screenshot(path=shot("after_lights-frames.png"))
    page.set_viewport_size({"width": 1000, "height": 1180})             # a small window, to look at only
    time.sleep(1)
    page.screenshot(path=shot("scratch_narrow.png"))
    page.set_viewport_size({"width": 1600, "height": 1180})
    time.sleep(1)
    page.locator(".xl-fr-do input.fld, .xl-fr-do .field input, .xl-fr-do input[placeholder$=part]").last.fill("Chorus hit")
    time.sleep(0.4)
    do("Save this part as a pattern")
    time.sleep(1.5)
    page.keyboard.press("Escape")
    do("Save")
    time.sleep(1.5)
    do("Play")
    _gif(page, ".xl-fr-cols", shot("after_lights-frames-motion.gif"))
    do("Pause")
    do("Close")
    page.set_viewport_size({"width": 1600, "height": 1000})
    time.sleep(1)
    page.locator(".xl-li-game", has_text="Chorus hit").click()
    time.sleep(1)
    page.locator(".xl-edit button", has_text="Make it a show of mine").click()
    time.sleep(1.5)
    page.locator(".xl-tl-row .xl-bar").first.click()
    time.sleep(0.8)
    page.set_viewport_size({"width": 1600, "height": 1180})
    time.sleep(0.8)
    page.screenshot(path=shot("after_lights-patterns.png"))


def main():
    repo, out_dir, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    base = r"C:\tmp\PAD-2683"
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
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "lights")
            deadline = time.time() + 240
            while time.time() < deadline:
                x = lights()
                if not x.get("reading") and x.get("lights") and x.get("songs") and x.get("stock"):
                    break
                time.sleep(1)
            time.sleep(3)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            x = lights()
            print("lights", len(x.get("lights") or []), "songs", len(x.get("songs") or []), "stock", len(x.get("stock") or []), flush=True)
            page.locator(".xl-li-game").last.click()
            time.sleep(2)
            page.locator(".xl-scrub").evaluate("(e) => { e.value = 12000; e.dispatchEvent(new Event('input', {bubbles: true})); }")
            time.sleep(1)
            page.screenshot(path=shot("%s_lights-own-show.png" % when))
            (_after if when == "after" else _before)(page, shot)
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
