"""PAD-2089 (PR #90) shots: a folder holding settings and folders, on the Service menu tab's machine screen.

    python scripts/shot_pad2089.py <repo to run> <out dir> --prefix before|after [--source <project>]

A scratch copy of a stock Godzilla project (the PAD-1911 harness's files) with a "My Settings" folder holding Boot Menu
and Boot Menu Timer, and the folders "History" (Game History) and "Select" (Mode Select) inside it. Boot Menu clicked
on the map: <prefix>_svcmenu_machine.png, the machine screen of My Settings.
"""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    layout = {"service_menu": {"on": ["boot_show", "boot_timer", "game_history", "mode_select"], "pages": [
        {"id": "a", "name": "My Settings", "keys": ["boot_show", "boot_timer"]},
        {"id": "b", "name": "History", "keys": ["game_history"], "in": "a"},
        {"id": "c", "name": "Select", "keys": ["mode_select"], "in": "a"}]}}
    project = base.scratch_project(source, os.path.join(out, "scratch_" + prefix, "godzilla_stock"), staged=layout)
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pad2089-")
    proc, url = webui_shot.start_server(base.settings_for(project, os.path.dirname(project)), scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            box = {}

            def opener():
                try:
                    box["r"] = webui_shot.api(url, "ui.call_back", "on_open_recent_project", project)
                except Exception as e:  # noqa: BLE001
                    box["e"] = repr(e)
            t = threading.Thread(target=opener, daemon=True)
            t.start()
            t0 = time.time()
            while t.is_alive() and time.time() - t0 < 60:
                page.wait_for_timeout(1000)
            print("open project:", box, flush=True)
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            page.wait_for_selector(".sm-board-card", timeout=120000)
            page.wait_for_timeout(6000)
            tiles = page.locator(".mm-tile")
            print("tiles:", [tiles.nth(i).inner_text().split("\n")[0] for i in range(tiles.count())], flush=True)
            last = tiles.filter(has_text="Boot Menu").first
            last.locator(".mm-grip").click()
            page.wait_for_timeout(2500)
            el = page.locator(".sm-screen").first
            el.evaluate("e => e.scrollIntoView({block: 'center'})")
            page.wait_for_timeout(600)
            page.mouse.move(5, 5)
            bb = el.bounding_box()
            page.screenshot(path=os.path.join(out, "%s_svcmenu_machine.png" % prefix),
                            clip={"x": max(0, bb["x"] - 12), "y": max(0, bb["y"] - 50),
                                  "width": bb["width"] + 24, "height": bb["height"] + 62})
            print("screen:", el.inner_text().replace("\n", " | ")[:500], flush=True)
            print("help:", page.locator(".sm-help").first.inner_text().replace("\n", " | ")[:300], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
