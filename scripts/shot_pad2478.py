"""PAD-2478 proof: Compare projects with the wipe, and merged rows that move.

    python scripts/shot_pad2478.py <repo to run> <out dir> --prefix before|after [--maker jjp] [--motion] [--stills]

Serves <repo> on scratch settings with two small made-up projects whose pictures, clips and sounds differ (drawn here,
no maker's files), opens Compare projects and shoots a picture, a clip and a sound row.  --motion records the wipe, a
merge and its Undo as looping GIFs at real speed.
"""
import io
import json
import math
import os
import re
import site
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

import webui_shot  # noqa: E402
from shot_pr101 import LAUNCHER  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
TOPS = {"bof": "_EDITABLE ASSETS"}
PICS = ("logo", "bonus", "jackpot", "multiball", "extra_ball", "skill_shot", "game_over")


def _arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _font(size):
    try:
        return ImageFont.truetype("arialbd.ttf", size)
    except OSError:
        return ImageFont.load_default()


def picture(text, theirs, size=(960, 540), at=0.0):
    """The same scene twice: night and blue for (A), sunset and gold for (B)."""
    w, h = size
    top, low, ink = ((60, 20, 70), (240, 130, 50), (255, 226, 120)) if theirs else ((8, 14, 40), (30, 80, 140), (190, 225, 255))
    y = np.linspace(0, 1, h)[:, None, None]
    im = Image.fromarray(np.broadcast_to(np.array(top) * (1 - y) + np.array(low) * y, (h, w, 3)).astype("u1").copy())
    d = ImageDraw.Draw(im)
    r, x = h * 0.17, w * (0.2 + 0.6 * at)
    d.ellipse((x - r, h * 0.16 - r / 2, x + r, h * 0.16 + r * 1.5), fill=ink)
    for i in range(9):
        t = h * (0.62 + 0.13 * math.sin(i * 1.9))
        d.rectangle((i * w / 9, t, (i + 1) * w / 9 - 6, h), fill=tuple(c // 3 for c in low))
    f = _font(int(h * 0.15))
    d.text((w / 2, h * 0.47), text, font=f, anchor="mm", fill=ink, stroke_width=5, stroke_fill=(0, 0, 0))
    return im


def tone(path, theirs, secs):
    n = int(22050 * secs)
    t = np.arange(n) / 22050
    beat = np.exp(-((t * (3 if theirs else 2)) % 1) * (3 if theirs else 5)) * (0.4 + 0.6 * t / secs if theirs else 1 - 0.6 * t / secs)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes((np.sin(t * 6.283 * (440 if theirs else 300)) * beat * 24000).astype("<i2").tobytes())


def clip(path, text, theirs, secs, tmp):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    frames = os.path.join(tmp, "f-%s-%d" % (text.replace(" ", ""), theirs))
    os.makedirs(frames)
    n = int(secs * 24)
    for i in range(n):
        picture(text, theirs, (640, 360), i / n).save(os.path.join(frames, "%04d.png" % i))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", "24", "-i", os.path.join(frames, "%04d.png"),
                    "-f", "lavfi", "-i", "sine=%d:duration=%s" % (500 if theirs else 300, secs), "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path], check=True)


#: a Stern pair gets one scene, the logo at another place in B
SCENE = """import os, sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import scene_edit
def tree(d):
    b = "Sunset" in str(d)
    return {"game/assets/lcd/auto/scenes/abc12345/scene.radium": {
        "root": {"frames": 10, "labels": [], "kids": [{"id": 1, "name": "logo", "comps": [[1, 11]], "kf": [[1, 1]], "col": [], "ch": [],
                                         "tr": [[1, [1, 0, 0, 1, 350 if b else 50, 180 if b else 40]]]}]},
        "fonts": {}, "stage": [1360, 768], "v": 4,
        "objects": {"11": {"kind": "Bitmap", "image": "scene_textures/logo.png", "w": 960, "h": 540, "tex": 13}}}}
scene_edit.trees_of = tree
"""


def build(root, maker):
    from pinball_decryptor.core import project_layout as PL, registry
    registry.load_plugins()
    top, ext = TOPS.get(maker, "game"), ".ogv" if maker == "bof" else ".mp4"
    out = []
    for theirs, name in enumerate(("My project", "Sunset project")):
        p = os.path.join(root, name)
        for s in PICS:
            path = os.path.join(p, top, "pics", s + ".png")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            picture(s.replace("_", " ").upper(), theirs).save(path)
        picture("THE SAME", 0).save(os.path.join(p, top, "pics", "same.png"))
        if theirs:
            picture("ONLY IN B", 1).save(os.path.join(p, top, "pics", "wizard.png"))
        for i, s in enumerate(("theme", "drain")):
            tone(os.path.join(p, top, "audio", s + ".wav"), theirs, 6 + i - (1.5 if theirs else 0))
        clip(os.path.join(p, top, "clips", "intro.mp4"), "INTRO", theirs, 5, root)
        if ext != ".mp4":
            os.rename(os.path.join(p, top, "clips", "intro.mp4"), os.path.join(p, top, "clips", "intro" + ext))
        if maker == "stern":
            os.makedirs(os.path.join(p, "images", "scene_textures"))
            picture("LOGO", theirs).save(os.path.join(p, "images", "scene_textures", "logo.png"))
        PL.remember(p, maker)
        out.append(p)
    return out


class Film:
    """What the page shows, at real speed, as a looping GIF."""

    def __init__(self, page, path, box=None):
        self.page, self.path, self.box, self.frames, self.t0 = page, path, box, [], time.monotonic()

    def snap(self):
        self.frames.append((time.monotonic() - self.t0, self.page.screenshot(type="jpeg", quality=90, clip=self.box)))

    def run(self, secs, each=None):
        t0 = time.monotonic()
        while (t := time.monotonic() - t0) < secs:
            if each:
                each(t / secs)
            self.snap()

    def save(self, width=900):
        ims, waits = [], []
        for i, (t, raw) in enumerate(self.frames):
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            ims.append(im.resize((width, im.height * width // im.width), Image.LANCZOS).quantize(110, dither=0))
            nxt = self.frames[i + 1][0] if i + 1 < len(self.frames) else t + 1.2
            waits.append(max(20, int((nxt - t) * 1000)))
        ims[0].save(self.path, save_all=True, append_images=ims[1:], duration=waits, loop=0, optimize=False)
        print(os.path.basename(self.path), len(ims), "frames", round(sum(waits) / 1000, 1), "s",
              os.path.getsize(self.path) // 1024, "KB", flush=True)


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    prefix, maker, motion = _arg("--prefix", "after"), _arg("--maker", "jjp"), "--motion" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2478-")
    here, there = build(os.path.join(scratch, "projects"), maker)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write((SCENE % repo if maker == "stern" else "") + LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "compare_projects": {"there": there},
                   "manufacturers": {maker: {"extract_output": here, "write_assets": here}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_CAPTURE": "",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            page = browser.new_page(viewport={"width": 1400, "height": 940})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + ("&" if "?" in url else "?") + "motion=1" if motion else url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.set_default_timeout(20000)
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            time.sleep(3)
            page.locator('[aria-label="Project menu"]').first.click()
            page.get_by_text("Compare projects…").first.click()
            win = page.locator(".sx-compare").first
            win.wait_for(timeout=30000)
            time.sleep(1.5)
            win.get_by_role("button", name="Compare", exact=True).click()
            win.locator(".sxc-bar").first.wait_for(timeout=120000)
            time.sleep(2)

            def tab(label, row=0):
                win.locator(".sxc-bar .seg").first.locator("button").filter(has_text=re.compile("^" + label)).click()
                time.sleep(0.6)
                win.locator(".tbl .tr:not(.th)").nth(row).click()
                time.sleep(1.8)

            def drag(film, secs=2.4):
                b = win.locator(".wipe-cover").bounding_box()
                y = b["y"] + b["height"] / 2
                page.mouse.move(b["x"] + b["width"] / 2, y)
                page.mouse.down()
                film.run(secs, lambda t: page.mouse.move(b["x"] + b["width"] * (0.5 + 0.36 * math.sin(t * 6.283)), y))
                page.mouse.up()

            kinds = [("picture", "Pictures"), ("scene", "Scenes"), ("clip", "Videos"), ("sound", "Audio")]
            if not motion or "--stills" in sys.argv:
                for what, label in kinds:
                    if not win.locator(".sxc-bar .seg").first.locator("button").filter(has_text=re.compile("^" + label + r" \([1-9]")).count():
                        print("no", label, "|", win.locator(".sxc-bar .seg").first.inner_text().replace("\n", " "))
                        continue
                    tab(label)
                    page.mouse.move(5, 900)
                    time.sleep(0.4)
                    page.screenshot(path=os.path.join(out, "%s_compare_%s.png" % (prefix, what)))
                    print(what, "|", win.locator(".sxc-detail").inner_text().replace("\n", " / ")[:300], flush=True)
            if motion:
                box = win.bounding_box()
                box = {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}
                low = win.locator(".sxc-body").bounding_box()          # the list and the two projects: a GIF under 10 MB
                film = Film(page, os.path.join(out, prefix + "_compare_wipe-motion.gif"), low)
                for what, label in kinds:
                    if what == "scene":
                        continue
                    tab(label)
                    film.t0 = time.monotonic() - (film.frames[-1][0] + 0.1 if film.frames else 0)
                    film.run(0.5)
                    if what != "picture":
                        win.locator(".sxc-play").click()
                        film.run(0.5)
                    drag(film)
                    if what != "picture":
                        win.locator(".sxc-play").click()
                film.save(840)
                tab("Pictures")
                boxes = win.locator(".tbl .tr:not(.th) input[type=checkbox]")
                for i in (1, 2, 4):
                    boxes.nth(i).click(force=True)
                time.sleep(0.5)
                film = Film(page, os.path.join(out, prefix + "_compare_merge-motion.gif"), box)
                film.run(0.8)
                win.get_by_role("button", name=re.compile("into .A.")).first.click()
                film.run(0.8)
                page.get_by_role("button", name="Yes", exact=True).last.click()
                ok = page.get_by_role("button", name="OK", exact=True)
                film.run(0.3)
                while not ok.count():
                    film.snap()
                film.run(1.0)
                ok.last.click()
                film.run(2.2)
                film.save()
                film = Film(page, os.path.join(out, prefix + "_compare_undo-motion.gif"), box)
                film.run(0.8)
                win.get_by_role("button", name="Undo merge").click()
                film.run(0.8)
                page.get_by_role("button", name="Yes", exact=True).last.click()
                film.run(2.6)
                film.save()
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
