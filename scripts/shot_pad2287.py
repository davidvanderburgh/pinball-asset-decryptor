r"""PAD-2287 proof shots: the Mod library card on the Mod Pack tab.

    python scripts/shot_pad2287.py <out_dir> [<project folder>]

Serves a scratch copy of ``modlibrary/`` from this PC, installs the first pack through the page into a
made-up Stern project (or *a copy* of a real one given), and photographs the page, the import's question, its
last message, a list with a pack for another game, a phone-narrow window, and the page with the library out
of reach.  The browser's clicks are the real ones.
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


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(folder):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    out = os.path.abspath(sys.argv[1])
    scratch = os.path.join(out, "_scratch")
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    if len(sys.argv) > 2:
        proj = os.path.abspath(sys.argv[2])
    else:
        proj = os.path.join(scratch, "turtles_pro_159")
        os.makedirs(proj)
        open(os.path.join(proj, ".checksums.md5"), "w").close()
        with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_name": "turtles_pro-1_59_0.Release.8G.sdcard.raw", "card_version": "1.59.0"}, f)
    lib = os.path.join(scratch, "modlibrary")
    shutil.copytree(os.path.join(TREE, "modlibrary"), lib)
    srv = serve(lib)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False,
                   "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"write_assets": proj, "extract_output": proj}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0", "PAD_UI_NO_UPDATE_CHECK": "1",
           "PAD_LIBRARY_URL": "http://127.0.0.1:%d/index.json" % srv.server_port}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env)

    def shot(page, name):
        page.mouse.move(2, 400)
        time.sleep(.8)
        page.screenshot(path=os.path.join(out, name + ".png"))
        print("shot", name)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1300, "height": 860})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "modpack")
            page.wait_for_selector(".mp-lib img", timeout=30000)
            page.locator(".mp-library").scroll_into_view_if_needed()
            shot(page, "after_modpack")
            page.click(".mp-lib .btn.primary")
            page.wait_for_selector(".modal", timeout=120000)
            print(page.locator(".modal").last.inner_text())
            shot(page, "after_library_install")
            page.locator(".modal .btn.primary").last.click()
            page.wait_for_function("(document.querySelector('.modal')||{innerText:''}).innerText"
                                   ".includes('Import Complete')", timeout=120000)
            print(page.locator(".modal").last.inner_text())
            shot(page, "after_library_done")
            page.locator(".modal .btn.primary").last.click()
            time.sleep(1)
            with open(os.path.join(lib, "index.json"), encoding="utf-8") as f:
                data = json.load(f)
            data["packs"].insert(0, dict(data["packs"][0], id="other-game", name="A pack for another game",
                                         author="Example", games="Jaws Pro", match=["jaws_pro"],
                                         about="Made up for this picture.", note="", needs=[]))
            data["packs"][0].pop("preview")
            with open(os.path.join(lib, "index.json"), "w", encoding="utf-8") as f:
                json.dump(data, f)
            page.click("text=Refresh")
            page.wait_for_selector(".mp-lib.other", timeout=30000)
            shot(page, "after_library_other_game")
            page.set_viewport_size({"width": 620, "height": 1100})
            page.locator(".mp-library").scroll_into_view_if_needed()
            shot(page, "after_library_narrow")
            page.set_viewport_size({"width": 1300, "height": 860})
            srv.shutdown()
            srv.server_close()
            page.click("text=Refresh")
            page.wait_for_selector(".mp-library .note", timeout=60000)
            shot(page, "after_library_offline")
            print("page errors:", errors)
            b.close()
    finally:
        webui_shot.stop_all()
    from pinball_decryptor.core import staged_changes
    print("staged:", json.dumps(staged_changes.load(proj).get("attract_items")))


if __name__ == "__main__":
    main()
