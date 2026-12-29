"""PAD-2667 proof shots: the cutting room, on the Replace Video tab.

    python scripts/shot_pad2667.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project of three clips.  Both: a row's right-click menu and the preview's
buttons.  After: the cutting room filled with parts of two films drawn here and a picture, as a user would do it.
"""
import json
import os
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402
from shot_pad2551 import RELS, photo, record, stock  # noqa: E402


def night(path, w=2400, h=1350):
    """A city at night with a moon, for the second film."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        k = y / h
        d.line((0, y, w, y), fill=(int(8 + 40 * k), int(12 + 30 * k), int(44 + 70 * k)))
    for k in range(160):
        x, y = (k * 709) % w, (k * 283) % int(h * .55)
        d.ellipse((x, y, x + 4, y + 4), fill=(220, 225, 255))
    d.ellipse((w * .7, h * .1, w * .7 + 240, h * .1 + 240), fill=(244, 240, 214))
    for i in range(16):
        x, tall = i * w / 16, h * (.25 + .4 * ((i * 7) % 11) / 11)
        d.rectangle((x, h - tall, x + w / 17, h), fill=(14, 15, 26))
        for a in range(5):
            for b in range(int(tall // 60)):
                if (i * 5 + a * 3 + b * 7) % 4:
                    d.rectangle((x + 14 + a * 24, h - tall + 20 + b * 60, x + 28 + a * 24, h - tall + 50 + b * 60),
                                fill=((255, 206, 110), (120, 200, 240))[(a + b + i) % 5 == 0])
    im.save(path)


def film(path, picture, zoom, seconds, tone):
    """*picture* with the camera moving over it, with a sound of its own."""
    move = {"in": "crop=w='iw*(.9-.35*t/%d)':h='ih*(.9-.35*t/%d)'" % (seconds, seconds),
            "pan": "crop=iw*.6:ih*.6:x='iw*.4*t/%d':y=ih*.4" % seconds}
    vf = move[zoom] if zoom == "pan" else "zoompan=z='1+on/%d':x='iw*.2*on/%d':y='ih*.3*on/%d':d=1:s=1280x720:fps=24" % (
        seconds * 24, seconds * 24, seconds * 24)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", "24", "-i", picture, "-f", "lavfi", "-i",
                    "sine=f=%d" % tone, "-t", str(seconds), "-vf", vf + ",scale=1280:720,format=yuv420p", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "18", "-c:a", "aac", path], check=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2667-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "video"))
    for k, rel in enumerate(RELS):
        stock(os.path.join(project, rel), k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine")
    files = [os.path.join(mine, n) for n in ("Coast drive.mp4", "Night city.mp4", "Coast road.png")]
    photo(files[2])
    if prefix == "after":
        night(os.path.join(scratch, "night.png"))
        film(files[0], files[2], "in", 20, 330)
        film(files[1], os.path.join(scratch, "night.png"), "pan", 24, 220)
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
    name = os.path.basename(RELS[0])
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
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, what)))
            row.click()
            time.sleep(2)
            row.click(button="right")
            page.wait_for_selector("text=Choose replacement…")
            time.sleep(0.6)
            shot("video-row-menu")
            page.keyboard.press("Escape")
            if prefix == "after":
                after(page, api, out, shot, project, row, files)
            print("page errors:", errors)
    finally:
        proc.terminate()


def after(page, api, out, shot, project, row, files):
    raise SystemExit("not written yet")


if __name__ == "__main__":
    main()
