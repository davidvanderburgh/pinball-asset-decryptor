"""PAD-2420 proof shots: the Start menu tab with battles left out of the owner's map, and how to go back in the preview.

    python scripts/shot_pad2420.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch Godzilla Premium/LE 1.17 project whose own PRACTICE MODE folder holds all
but two of the game's modes. Nothing is built and nothing talks to a machine.
"""
import io
import json
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot  # noqa: E402
from shot_pr101 import CARD, LAUNCHER  # noqa: E402
from shot_pr103 import NAMES  # noqa: E402

VIEW = {"width": 1500, "height": 1300}


class Film:
    """Screenshots with the time each was taken, kept as a GIF at real speed."""
    def __init__(self, page, clip=None):
        self.page, self.clip, self.frames = page, clip, []

    def snap(self):
        self.frames.append((time.time(), self.page.screenshot(clip=self.clip, type="jpeg", quality=80)))

    def roll(self, secs):
        end = time.time() + secs
        while time.time() < end:
            self.snap()

    def save(self, path, width=900):
        from PIL import Image
        ims = [Image.open(io.BytesIO(x)).convert("RGB") for _t, x in self.frames]
        k = min(1, width / ims[0].width)
        ims = [i.resize((int(i.width * k), int(i.height * k))).quantize(96, dither=0) for i in ims]
        ts = [t for t, _x in self.frames]
        ms = [max(20, int((q - p) * 1000)) for p, q in zip(ts, ts[1:])] + [1200]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=ms, loop=0)
        print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", sum(ms), "ms", flush=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    light = "--light" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2420-")
    project = os.path.join(scratch, "Godzilla LE 1.17")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    from pinball_decryptor.plugins.stern import practice_menu as PM, service_menu as SM
    SM.save(project, {"on": ["mode_select"], "values": {}})      # Practice Mode on
    tree = PM.load(project)
    modes = [n for _p, n in PM._walk(tree) if n["kind"] == "mode"]
    tree = [n for n in tree if n["name"] not in (PM.MODES_HOME, "CHALLENGE")]
    tree.append({"name": "PRACTICE MODE", "kind": "folder", "items": modes[:-2]})
    PM.save(project, tree, [], from_map=True)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_START_MENU_SCHEMES": os.path.join(scratch, "schemes.json"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport=VIEW)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            if light:
                api("ui.set_theme", "light")
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)

            def shot(name):
                page.mouse.move(2, 2)
                time.sleep(0.8)
                page.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, "_light" if light else "")))
                print(name, json.dumps(page.evaluate(NAMES)), flush=True)

            def to(sel, block="start"):
                page.locator(sel).first.evaluate("(e, b) => e.scrollIntoView({block: b})", block)
                time.sleep(0.6)

            def got_it():
                for _ in range(8):
                    tip = page.get_by_text("Got it", exact=True)
                    if not tip.count() or not tip.first.is_visible():
                        return
                    tip.first.click()
                    time.sleep(0.4)
            api("ui.select_tab", "attractmenu")
            page.locator(".pm-board").first.wait_for(timeout=120000)
            page.wait_for_function("!/Reading the game.s menu/.test(document.body.innerText)", timeout=120000)
            time.sleep(1)
            got_it()
            to(".pm-board")
            shot("start_menu_folders")
            print("folders", re.findall(r"[A-Z -]*MODES?", page.locator(".pm-board").first.inner_text()), flush=True)
            to(".pm-screen", "center")
            time.sleep(2)
            got_it()
            time.sleep(1)
            screen = page.locator(".pm-screen").first
            screen.click(position={"x": 5, "y": 5})
            page.keyboard.press("Home")
            for _ in range(12):                 # Right to the owner's folder, Up opens it
                if "PRACTICE MODE" in screen.inner_text():
                    break
                page.keyboard.press("ArrowRight")
                time.sleep(0.4)
            page.keyboard.press("ArrowUp")
            time.sleep(0.5)
            to(".pm-screen", "center")
            page.mouse.move(2, 2)
            time.sleep(0.6)
            film = Film(page, screen.bounding_box())
            film.roll(7)
            film.save(os.path.join(out, "%s_go_back_preview-motion.gif" % prefix))
            for _ in range(40):
                if "GO BACK" in screen.inner_text():
                    break
                time.sleep(0.1)
            screen.screenshot(path=os.path.join(out, prefix + "_go_back_preview.png"))
            print("preview", ascii(screen.inner_text()), flush=True)
            t = page.locator("[title^='Adds a Custom Start Menus row']")
            print("row", t.count() and t.first.get_attribute("title"), flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
