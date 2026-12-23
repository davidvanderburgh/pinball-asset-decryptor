r"""PAD-2287 proof shots: the Custom games page, both sides of it.

    python scripts/shot_pad2287_games.py <out_dir> <image to register>

A creator's PAD registers *image* (it is WRITTEN TO: give a copy) through the page's own form, then a second
PAD with empty settings opens that image and shows the game.  The games in the pictures are made up.
"""

import functools
import http.server
import json
import os
import shutil
import site
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.dirname(HERE)
sys.path[:0] = [TREE, HERE]
import webui_shot  # noqa: E402
from pinball_decryptor.core import custom_games as CG  # noqa: E402


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def picture(path, sky, sun, seed=3):
    """A made-up cover: hills, a sun and a road."""
    import math
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1280, 720))
    d = ImageDraw.Draw(im)
    for y in range(720):
        d.line((0, y, 1280, y), fill=tuple(int(c * (0.25 + 0.75 * y / 720)) for c in sky))
    d.ellipse((800, 150, 1060, 410), fill=sun)
    for n, shade in enumerate((0.45, 0.28, 0.12)):
        pts = [(x, 420 + 80 * n + 50 * math.sin(x / (150 - 25 * n) + seed + n)) for x in range(0, 1281, 16)]
        d.polygon(pts + [(1280, 720), (0, 720)], fill=tuple(int(c * shade) for c in sky))
    d.polygon([(600, 520), (640, 520), (860, 720), (360, 720)], fill=sun)
    im.save(path)
    return path


def main():
    out, image = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    scratch = os.path.join(out, "_scratch_games")
    shutil.rmtree(scratch, ignore_errors=True)
    lib = os.path.join(scratch, "modlibrary")
    shutil.copytree(os.path.join(TREE, "modlibrary"), lib)
    # what the public shelf looks like with games on it
    with open(os.path.join(lib, "index.json"), encoding="utf-8") as f:
        data = json.load(f)
    import mod_library as script
    for n, (title, who, sky, sun) in enumerate((("Example Game One", "Creator One", (60, 150, 170), (240, 230, 190)),
                                                ("Example Game Two", "Creator Two", None, None))):
        pic = b""
        if sky:
            with open(picture(os.path.join(scratch, "c%d.png" % n), sky, sun, n), "rb") as f:
                pic = CG.make_picture(f.read())
        pg = os.path.join(scratch, "g%d.padgame" % n)
        CG.write_file(pg, {"id": "example-%d-00000000" % n, "title": title, "creator": who, "version": "1.0",
                           "about": "Made up for this picture.", "maker": "stern", "era": "spike2",
                           "base": "Example Pro", "page": "https://example.com/game-%d" % n}, pic)
        script.add_game(script.parser().parse_args(["add-game", pg]), lib)
    assert data["games"] == []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=lib))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_NO_UPDATE_CHECK": "1", "PAD_LIBRARY_URL": "http://127.0.0.1:%d/index.json" % srv.server_port}

    def server(name, extra=None):
        d = os.path.join(scratch, name)
        os.makedirs(d)
        s = os.path.join(d, "settings.json")
        with open(s, "w", encoding="utf-8") as f:
            json.dump(dict({"disclaimer_accepted": True, "getting_started_at_launch": False,
                            "last_manufacturer": "stern"}, **(extra or {})), f)
        return webui_shot.start_server(s, d, extra_env=env)[1]

    errors = []

    def shot(page, name):
        page.mouse.move(2, 500)
        time.sleep(.8)
        page.screenshot(path=os.path.join(out, name + ".png"))
        print("shot", name)

    def open_page(b, url):
        page = b.new_page(viewport={"width": 1300, "height": 860})
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(1)
        return page

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            url = server("creator")
            page = open_page(b, url)
            page.click(".sx-cg-open")
            page.wait_for_selector(".cg .cg-tile")
            shot(page, "after_games_empty")
            pic = picture(os.path.join(scratch, "night.png"), (90, 70, 190), (255, 170, 60))
            page.click("text=Register your game…")
            page.wait_for_selector(".cg-reg #cg-title")
            page.fill("#cg-title", "Night Shift")
            page.fill("#cg-version", "1.0")
            page.fill("#cg-creator", "Example Creator")
            page.fill("#cg-base", "TMNT Pro")
            page.fill("#cg-about", "A made-up game for this picture: new art, new music and two new modes.")
            page.fill("#cg-page", "https://example.com/night-shift")
            shot(page, "after_games_register")
            form = webui_shot.api(url, "shellx.games_form", "")
            form = form.get("result", form) if isinstance(form, dict) else form
            form.update(title="Night Shift", version="1.0", creator="Example Creator", base="TMNT Pro",
                        maker="stern", era="spike2", page="https://example.com/night-shift", image=image,
                        picture=pic, about="A made-up game for this picture: new art, new music and two new modes.")
            print("save:", webui_shot.api(url, "shellx.games_save", form))
            page.locator(".cg-reg .btn", has_text="Cancel").click()
            page.wait_for_selector(".cg-hero >> text=Share on Discord…")
            shot(page, "after_games_creator")
            page.click("text=Share on Discord…")
            page.wait_for_selector(".cg-share .cg-file")
            shot(page, "after_games_share")
            page.close()

            # the receiver: another PC, nothing on its shelf, the image alone
            moved = os.path.join(os.path.dirname(image), "received")
            os.makedirs(moved, exist_ok=True)
            got = os.path.join(moved, os.path.basename(image))
            os.replace(image, got)
            try:
                url = server("receiver", {"manufacturers": {"stern": {"extract_input": got}}})
                page = open_page(b, url)
                try:
                    page.wait_for_selector(".sx-cg-new", timeout=20000)
                except Exception:       # noqa: BLE001
                    print("no badge:", (webui_shot.state(url) or {}).get("shellx", {}).get("games"))
                    raise
                shot(page, "after_games_arrived")
                page.click(".sx-cg-open")
                page.wait_for_selector(".cg .cg-tile")
                shot(page, "after_games")
                page.set_viewport_size({"width": 620, "height": 1100})
                shot(page, "after_games_narrow")
            finally:
                os.replace(got, image)
            print("page errors:", errors)
            b.close()
    finally:
        webui_shot.stop_all()
        srv.shutdown()


if __name__ == "__main__":
    main()
