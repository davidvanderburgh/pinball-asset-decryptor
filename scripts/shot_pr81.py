"""PR #81 (PAD-2025) proof shots: the Service menu tab's machine screen, where help lines and names are changed.

    python scripts/shot_pr81.py <repo to run> <out dir> --prefix before|after [--source <project>]

A scratch copy of a stock Godzilla project (the PAD-1911 harness's files) is laid out with a Players folder under
Machine Settings (the owner's help line on it) holding MODE SELECT (renamed Practice, the owner's help line on it) and
MODES AVAILABLE. Two shots of the red screen:

- <prefix>_svc_setting_help.png: Practice's tile clicked on the map, the pointer on the help line.
- <prefix>_svc_folder_help.png: Back to Machine Settings; on the after tree, Players clicked once and its help line
  clicked, so the edit box shows.
"""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402

LAYOUT = {"service_menu": {
    "pages": [{"id": "a", "name": "Players", "keys": ["mode_select", "alt_avail"], "under": "machine",
               "help": "Who plays and how the game starts"}],
    "on": ["mode_select"], "names": {"mode_select": "Practice"},
    "helps": {"mode_select": "Pick one mode to practise from the start menu"}}}


def shoot_screen(page, path):
    el = page.locator(".sm-screen").first
    el.evaluate("e => e.scrollIntoView({block: 'center'})")
    page.wait_for_timeout(500)
    b = el.bounding_box()
    page.screenshot(path=path, clip={"x": max(0, b["x"] - 12), "y": max(0, b["y"] - 50),
                                     "width": b["width"] + 24, "height": b["height"] + 62})


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    project = base.scratch_project(source, os.path.join(out, "scratch_" + prefix, "godzilla_stock"), staged=LAYOUT)
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pr81-")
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
            if t.is_alive():
                page.screenshot(path=os.path.join(out, prefix + "_debug.png"))
                return
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            page.wait_for_selector(".sm-board-card", timeout=120000)
            page.wait_for_timeout(6000)
            tile = page.locator(".mm-tile").filter(has_text="Practice").first
            tile.scroll_into_view_if_needed()
            tile.locator(".mm-grip").click()
            page.wait_for_timeout(2500)
            page.locator(".sm-screen").first.evaluate("e => e.scrollIntoView({block: 'center'})")
            page.wait_for_timeout(500)
            page.locator(".sm-help-text").first.hover()
            page.wait_for_timeout(600)
            shoot_screen(page, os.path.join(out, "%s_svc_setting_help.png" % prefix))
            print("help:", page.locator(".sm-help").first.inner_text().replace("\n", " | "), flush=True)
            page.get_by_role("button", name="Back", exact=True).first.click()
            page.wait_for_timeout(1500)
            if prefix == "after":
                page.locator(".sm-row.link").filter(has_text="Players").first.click()
                page.wait_for_timeout(800)
                page.locator(".sm-help-text.sm-editable").first.click()
                page.wait_for_timeout(800)
            page.mouse.move(5, 5)
            page.wait_for_timeout(400)
            shoot_screen(page, os.path.join(out, "%s_svc_folder_help.png" % prefix))
            print("screen:", page.locator(".sm-screen").first.inner_text().replace("\n", " | ")[:400], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
