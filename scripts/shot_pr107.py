"""PR #107 (PAD-2393) proof shots: the Start menu tab's steps, welcome tips, Not used panels, Example layout, SWAP TEXT.

    python scripts/shot_pr107.py <repo to run> <out dir> --prefix before|after [--motion | --light]

Serves <repo> on scratch settings with a scratch Godzilla Premium/LE 1.17 project whose Split Flipper Battle has its
tournament on. Nothing is built and nothing talks to a machine. --light shoots the light theme only, --motion the GIFs.
"""
import io
import json
import os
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
    light, motion, after = "--light" in sys.argv, "--motion" in sys.argv, prefix == "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pr107-")
    project = os.path.join(scratch, "Godzilla LE 1.17")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    from pinball_decryptor.plugins.stern import battle_build as BB, split_battle as SB
    SB.set_on(project, True)
    d = SB.load(project, *BB.game_and_port(project))
    d["tournament"] = True
    SB.save(project, d)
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
            if "--svcmenu" in sys.argv:         # the Service menu map draws its root the same way
                api("ui.select_tab", "svcmenu")
                time.sleep(8)
                got_it()                        # a setting put straight in a main menu, with no folder between
                page.get_by_text("Spoken Scores", exact=True).last.drag_to(
                    page.locator(".mm-node", has_text="Machine Settings").first)
                time.sleep(3)
                shot("service_menu_map")
                print("page errors:", errors, flush=True)
                browser.close()
                return
            film = Film(page) if motion else None
            api("ui.select_tab", "attractmenu")
            if motion:
                page.locator(".smt-box").first.wait_for(timeout=120000)
                film.roll(3)
                film.save(os.path.join(out, "after_welcome_tip-motion.gif"))
            time.sleep(3)
            page.wait_for_function("!/Reading the game.s menu/.test(document.body.innerText)", timeout=120000)
            time.sleep(1)
            if after and not motion:
                for _ in range(6):          # the app's own tour tips first, the tab's own welcome stays
                    b = page.locator("button:visible", has_text="Got it")
                    if b.count() < 2:
                        break
                    b.first.click()
                    time.sleep(0.4)
                shot("welcome_map")
            got_it()
            if not motion:
                to(".pm-board")
                shot("start_menu_map")
                if after:
                    to(".pm-screen", "center")
                    time.sleep(2)
                    shot("welcome_preview")
                got_it()
                to(".pm-screen", "center")
                shot("start_menu_preview")
                to(".pm-board")
            if after:
                page.get_by_role("button", name="Example layout").first.click()
                time.sleep(2)
                got_it()
                if not motion:
                    to(".pm-board")
                    shot("example_layout")
                swap = page.locator(".pm-board button", has_text="SWAP TEXT").nth(1)
                for _ in range(2):          # the example has it on: off, and on again
                    swap.click()
                    time.sleep(1.5)
                got_it()
                to(".pm-screen", "center")
                time.sleep(2)
                got_it()
                if motion:
                    page.mouse.move(2, 2)
                    time.sleep(0.5)
                    film = Film(page, page.locator(".pm-screen").first.bounding_box())
                    film.roll(7)
                    film.save(os.path.join(out, "after_swap_text-motion.gif"))
                    show = page.locator(".pm-hint-show")
                    print("Show me buttons", show.count(), flush=True)
                    show.first.scroll_into_view_if_needed()
                    film = Film(page)
                    film.roll(0.6)
                    show.first.click()
                    film.roll(6.5)
                    film.save(os.path.join(out, "after_show_me-motion.gif"))
                    # the map scrolling by itself while a box is held near the window's edge
                    page.set_viewport_size({"width": 1500, "height": 850})
                    to(".pm-board")
                    a = page.locator(".pm-board .mm-tile:not(.in-off)").first.bounding_box()
                    film = Film(page)
                    page.mouse.move(a["x"] + 40, a["y"] + 12)
                    page.mouse.down()
                    top = page.locator(".pm-board .mm-scroll").first.evaluate("e => e.scrollTop")
                    for k in range(1, 13):
                        page.mouse.move(a["x"] + 40, a["y"] + 12 + (725 - a["y"] - 12) * k / 12)
                        film.snap()
                    end = time.time() + 2.5
                    k = 0
                    while time.time() < end:
                        k += 1
                        page.mouse.move(a["x"] + 40 + k % 2, 725)
                        film.snap()
                    print("map scrolled from", top, "to", page.locator(".pm-board .mm-scroll").first.evaluate("e => e.scrollTop"), flush=True)
                    page.keyboard.press("Escape")
                    page.mouse.up()
                    film.save(os.path.join(out, "after_drag_scroll-motion.gif"))
                else:
                    shot("swap_text_preview")
                    page.locator(".pm-hint-show").first.scroll_into_view_if_needed()
                    shot("button_help")
                    for _ in range(3):
                        page.get_by_text("↶ Undo").first.click()
                        time.sleep(1.2)
                    to(".pm-board")
                    print("after three Undos", json.dumps(page.evaluate(NAMES)), flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
