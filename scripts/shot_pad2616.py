"""PAD-2616's pictures of the drawn room, without a game: the page, in the light theme, narrow, and each moment clicked.

    python scripts/shot_pad2616.py <out-dir> [--light]

Writes room-lights.png, narrow.png and moments.gif (real speed); with --light, light.png only.  The lights are never touched."""
import io
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw                               # noqa: E402

import webui_shot                                              # noqa: E402
from shot_pr101 import LAUNCHER                                # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    out, light = sys.argv[1], "--light" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2616_shot-")
    proj = os.path.join(scratch, "Godzilla")
    os.makedirs(proj)
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(proj, "godzilla_le-1_16_0.raw"), "input_name": "godzilla_le-1_16_0.raw"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "light" if light else "dark",
                   "manufacturers": {"stern": {"extract_output": proj, "write_assets": proj}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": 1360, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "network")
            webui_shot.api(url, "network.open_sub", "lights")
            time.sleep(2)
            hint = page.get_by_role("button", name="Got it")
            hint.count() and hint.first.click()
            time.sleep(.6)
            page.screenshot(path=os.path.join(out, "light.png" if light else "room-lights.png"))
            if light:
                return
            top, last = page.locator(".rl-room").bounding_box(), page.locator(".rl-looks").bounding_box()
            clip = {"x": top["x"], "y": top["y"], "width": max(top["width"], last["width"]),
                    "height": min(1000, last["y"] + last["height"]) - top["y"]}
            frames, mouse = [], None

            def shoot(secs):
                end = time.time() + secs
                while time.time() < end:
                    im = Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")
                    if mouse:
                        x, y = mouse[0] - clip["x"], mouse[1] - clip["y"]
                        ImageDraw.Draw(im).polygon([(x + a, y + b) for a, b in ((0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12),
                                                                               (13, 12))], fill="white", outline="black")
                    frames.append((time.time(), im))
            shoot(1)
            names = page.locator(".rl-see")
            for i in range(names.count()):
                b = names.nth(i).bounding_box()
                mouse = (b["x"] + 30, b["y"] + b["height"] / 2)
                page.mouse.move(*mouse)
                shoot(.3)
                page.mouse.click(*mouse)
                shoot(3)
            ims = [im for _t, im in frames]
            ms = [max(20, min(400, round((b[0] - a[0]) * 100) * 10)) for a, b in zip(frames, frames[1:])] + [600]
            ims[0].save(os.path.join(out, "moments.gif"), save_all=True, append_images=ims[1:], duration=ms, loop=0, optimize=True)
            page.set_viewport_size({"width": 700, "height": 1000})
            time.sleep(.8)
            page.screenshot(path=os.path.join(out, "narrow.png"))
            print("frames", len(ims), "s", sum(ms) / 1000, "errors", errors)
    finally:
        proc.kill()


main()
