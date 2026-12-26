"""PAD-2470 shots: the Service menu tab with the Play Times row on the card.

    python scripts/shot_pad2470.py <repo to run> <out dir> --prefix before|after [--source <project>]

A scratch copy of a stock Godzilla project (the PAD-1911 harness's files) with Game History and, where the app knows
it, Play Times in one folder. <prefix>_service-menu.png is the top of the map. Nothing is written to a card.
"""
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402


def staged():
    keys = ["game_history", "play_times", "boot_timer"]
    return {"play_times": {"open": "08:00", "close": "21:00", "pin": "2580", "minutes": 90},
            "service_menu": {"on": keys, "pages": [{"id": "ex", "name": "Extras", "keys": keys, "under": "machine"}]}}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    project = base.scratch_project(source, os.path.join(out, "scratch_" + prefix, "godzilla_stock"), staged=staged())
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pad2470-")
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
            try:
                page.wait_for_selector(".sm-board-card", timeout=30000)
            except Exception:
                page.screenshot(path=os.path.join(out, "%s_stuck.png" % prefix))
                print("page errors:", errors, flush=True)
                raise
            page.wait_for_timeout(3000)
            left = page.locator(".mm-left-off")
            print("left off:", left.first.inner_text() if left.count() else "(none)", flush=True)
            board = page.locator(".mm-pool-hd").first
            board.evaluate("e => e.closest('.sm-board-card') ? e.closest('.sm-board-card').scrollIntoView({block: 'start'})"
                           " : e.scrollIntoView({block: 'start'})")
            page.wait_for_timeout(800)
            got = page.get_by_text("Got it", exact=True)
            if got.count() and got.first.is_visible():
                got.first.click()
                page.wait_for_timeout(500)
            page.mouse.move(5, 5)
            page.screenshot(path=os.path.join(out, "%s_service-menu.png" % prefix))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
