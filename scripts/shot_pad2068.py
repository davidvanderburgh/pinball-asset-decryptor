"""PAD-2068 proof shots: the Service menu tab's Practice Ball Save tile, where the owner now picks the row's top value.

    python scripts/shot_pad2068.py <repo to run> <out dir> --prefix before|after [--most <seconds>] [--source <project>]

Opens a scratch copy of a stock Godzilla project (the PAD-1911 harness's files) with Practice Mode and Practice Ball
Save ticked, on the Service menu tab, and shoots the tiles around Practice Ball Save to <prefix>_service_menu.png.
*--most* is written to the sidecar as the row's top value first (an after shot). The values each dropdown on the tile
offers are printed, since a dropdown's open list cannot be photographed.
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
    most = int(sys.argv[sys.argv.index("--most") + 1]) if "--most" in sys.argv else None
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    menu = {"on": ["mode_select", "practice_save"]}
    if most:
        menu["most"] = {"practice_save": most}
    project = base.scratch_project(source, os.path.join(out, "scratch_" + prefix, "godzilla_stock"),
                                   staged={"service_menu": menu})
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pad2068-")
    proc, url = webui_shot.start_server(base.settings_for(project, os.path.dirname(project)), scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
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
            print("open project:", box, "after %.0f s" % (time.time() - t0), flush=True)
            if t.is_alive():
                page.screenshot(path=os.path.join(out, prefix + "_debug.png"))
                return
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            page.wait_for_selector(".sm-board-card", timeout=120000)
            page.wait_for_timeout(6000)
            tile = page.locator(".mm-tile", has_text="Practice Ball Save").first
            tile.scroll_into_view_if_needed()
            page.wait_for_timeout(800)
            for i, sel in enumerate(tile.locator("select").all()):
                print("select %d: title=%r value=%r options=%s" % (
                    i, sel.get_attribute("title"), sel.input_value(),
                    [o.inner_text() for o in sel.locator("option").all()]), flush=True)
            b = tile.bounding_box()
            top = max(0, b["y"] - 200)
            page.screenshot(path=os.path.join(out, "%s_service_menu.png" % prefix),
                            clip={"x": 0, "y": top, "width": 1440, "height": min(460, 900 - top)})
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
