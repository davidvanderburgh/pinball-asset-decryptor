"""PAD-2507 screenshots: "Lay out on the screen" for a Spike 3 mode, and a drag in it.

    python scripts/shot_pad2507.py <repo> <out dir> --project <project with modes/> --card <Spike 3 card image>
        [--mode plain_one] [--frame <picture of the game's display to lay it over>] [--prefix after]

Serves the app from <repo> on scratch settings with a copy of the project, opens the mode, shoots its Screen part, opens
the editor (<prefix>_layout_editor.png), drags the panel, the title and the timer (<prefix>_layout_editor-motion.gif, real
speed; <prefix>_layout_moved.png) and prints what the mode's file holds after. Nothing is written to a card.
"""
import argparse
import io
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402


def main():
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--project", required=True)
    ap.add_argument("--card", required=True)
    ap.add_argument("--mode", default="plain_one")
    ap.add_argument("--frame", default="")
    ap.add_argument("--prefix", default="after")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2507-")
    project = os.path.join(scratch, "project")
    shutil.copytree(a.project, project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": a.card, "input_name": os.path.basename(a.card)}, f)
    if a.frame:
        frames = os.path.join(project, "modes", a.mode, ".layout")
        os.makedirs(frames, exist_ok=True)
        shutil.copy(a.frame, os.path.join(frames, "game.png"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": a.card}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(a.repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from PIL import Image
    from playwright.sync_api import sync_playwright
    shot = lambda name: os.path.join(a.out, "%s_%s.png" % (a.prefix, name))    # noqa: E731
    frames = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.set_era", "spike3")
            time.sleep(2)
            webui_shot.api(url, "ui.select_tab", "modes")
            page.get_by_text(a.mode.replace("_", " ").upper(), exact=True).first.wait_for(timeout=60000)
            time.sleep(2)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
            webui_shot.api(url, "modes.select", a.mode)
            time.sleep(2)
            if page.get_by_text("Show", exact=True).count():
                page.get_by_text("Show", exact=True).first.click()
                time.sleep(1)
            lay = page.get_by_role("button", name="Lay out on the screen").first
            lay.scroll_into_view_if_needed(timeout=8000)
            page.screenshot(path=shot("modes_screen"))
            lay.click()
            page.locator(".jjpl-canvas").wait_for(timeout=15000)
            time.sleep(2)
            if a.frame:
                page.locator(".jjpl-hd select").last.select_option(label="The game's screen: game")
                time.sleep(1)
            page.screenshot(path=shot("layout_editor"))
            box = page.locator(".jjpl").first.bounding_box()
            clip = {k: box[k] for k in ("x", "y", "width", "height")}

            def grab():
                frames.append((time.time(), page.screenshot(clip=clip)))

            def drag(label, dx, dy, edge=False):
                el = page.locator(".jjpl-el", has=page.locator(".jjpl-tag", has_text=label)).first
                b = el.bounding_box()
                x, y = b["x"] + b["width"] / 2, b["y"] + (3 if edge else b["height"] / 2)
                page.mouse.move(x, y)
                page.mouse.down()
                for i in range(1, 13):
                    page.mouse.move(x + dx * i / 12, y + dy * i / 12)
                    grab()
                page.mouse.up()
                for _ in range(5):
                    time.sleep(0.12)
                    grab()
            grab()
            print("boxes:", page.locator(".jjpl-tag").all_inner_texts(), flush=True)
            drag("Panel", -225, -112, edge=True)
            drag("Value", 0, 14)
            drag("Timer", 450, -88)
            time.sleep(1)
            page.screenshot(path=shot("layout_moved"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    ims = [Image.open(io.BytesIO(b)).convert("RGB") for _t, b in frames]
    ims = [im.resize((900, round(im.height * 900 / im.width))).quantize(128) for im in ims]
    gaps = [max(20, int(1000 * (n[0] - m[0]))) for m, n in zip(frames, frames[1:])] + [1500]
    ims[0].save(os.path.join(a.out, "%s_layout_editor-motion.gif" % a.prefix), save_all=True,
                append_images=ims[1:], duration=gaps, loop=0)
    with open(os.path.join(project, "modes", a.mode, "mode.json"), encoding="utf-8") as f:
        print("saved:", json.load(f).get("screen_layout"), flush=True)
    print("server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
