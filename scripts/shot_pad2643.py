"""PAD-2643 proof shots: the Expression lights tab lists Fallout's own light shows.

    python scripts/shot_pad2643.py <repo> <out_dir> before|after

Serves <repo> on a scratch project of a Fallout LE 0.83 extract (PAD2643_PROJECT, its audio/ hard-linked, never
written) whose card is read in place (PAD2643_CARD), and opens the Expression lights tab. Before: "This game has no
light shows of its own". After: its songs' shows, one playing on the cabinet, and that show made the owner's own.
Writes <when>_lights-fallout.png, and after_lights-fallout-own.png and after_lights-fallout-motion.gif (after).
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

PROJECT = os.environ.get("PAD2643_PROJECT") or r"E:\PAD-2508-cards\fallout"
CARD = os.environ.get("PAD2643_CARD") or (
    r"E:\PAD-2443-cards\fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw")
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _project(repo, scratch):
    dst = os.path.join(scratch, "Fallout")
    os.makedirs(os.path.join(dst, "audio"))
    for name in os.listdir(os.path.join(PROJECT, "audio")):
        src = os.path.join(PROJECT, "audio", name)
        if os.path.isfile(src):
            os.link(src, os.path.join(dst, "audio", name))
    for name in ("sound_keys.tsv", "sound_requests.tsv"):
        shutil.copy2(os.path.join(PROJECT, name), os.path.join(dst, name))
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    return dst


def _gif(page, path, secs=5.0):
    """The cabinet as it plays, at real speed (each frame held as long as it took)."""
    from PIL import Image
    box = page.locator(".xl-stage").first.bounding_box()
    shots, t0 = [], time.time()
    while time.time() - t0 < secs:
        at = time.time()
        shots.append((at, Image.open(io.BytesIO(page.screenshot(clip=box, type="jpeg", quality=85))).convert("RGB")))
    ends = [at for at, _im in shots[1:]] + [time.time()]
    ims = [im.resize((im.width * 3 // 4, im.height * 3 // 4)) for _at, im in shots]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                duration=[max(20, int(1000 * (e - at))) for (at, _im), e in zip(shots, ends)])
    print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


def main():
    repo, out_dir, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    base = os.path.splitdrive(PROJECT)[0] + os.sep + "PAD-2643"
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
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport={"width": 1600, "height": 950}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "lights")
            deadline = time.time() + 300
            while time.time() < deadline:
                x = lights()
                if not x.get("reading") and x.get("songs") and (x.get("stock") or x.get("stock_why") or x.get("why")):
                    break
                time.sleep(1)
            time.sleep(3)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            x = lights()
            print("lights", len(x.get("lights") or []), "| why", x.get("why"), "| stock_why", x.get("stock_why"),
                  "| stock", [(s["req"], s["slot"], s["ms"]) for s in x.get("stock") or []], flush=True)
            if when == "after":
                page.locator(".xl-stock .xl-li-game").nth(1).click()
                time.sleep(3)
                page.get_by_role("button", name="Play", exact=True).first.click()
                time.sleep(20)
                page.screenshot(path=shot("after_lights-fallout.png"))
                _gif(page, shot("after_lights-fallout-motion.gif"))
                page.get_by_role("button", name="Make it a show of mine").first.click()
                time.sleep(3)
                page.locator(".xl-bar-game").first.click()
                time.sleep(2)
                page.screenshot(path=shot("after_lights-fallout-own.png"))
            else:
                page.screenshot(path=shot("%s_lights-fallout.png" % when))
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
