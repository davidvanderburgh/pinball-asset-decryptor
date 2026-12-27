"""PAD-2550 shots: the Themes tab with themes that show by date.

    python scripts/shot_pad2550.py <repo to run> <out dir> --prefix before|after [--source <project>]

A scratch copy of a stock Godzilla project with three themes: the usual look, Christmas (December) and a birthday (one
day of December). <prefix>_themes.png is the tab. Nothing is written to a card.
"""
import os
import sys
sys.stdout.reconfigure(errors="replace")
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402


def staged():
    return {"scene_variants": {"names": ["Standard", "Christmas", "Sam's birthday"], "on": True,
                               "dates": {"2": {"from": "12-01", "to": "12-31"}, "3": {"from": "12-14", "to": "12-14"}}},
            "service_menu": {"on": ["themes"], "machine": ["themes"], "home": [], "pages": []}}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    source = (sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv
              else os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\godzilla"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    work = os.path.join(r"C:\tmp\PAD-2550", "shot_" + prefix, "godzilla_stock")
    project = base.scratch_project(source, work, staged=staged())
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pad2550-")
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
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open.themes', '0'); } catch (e) {}")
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
            while t.is_alive() and time.time() - t0 < 25:
                page.wait_for_timeout(1000)
            print("open project:", box, flush=True)
            webui_shot.api(url, "ui.select_tab", "themes")
            try:
                page.wait_for_selector(".themes-card", timeout=40000)
            except Exception:
                page.screenshot(path=os.path.join(out, "%s_stuck.png" % prefix))
                print("page errors:", errors, flush=True)
                raise
            page.wait_for_timeout(2000)
            got = page.get_by_text("Got it", exact=True)
            if got.count() and got.first.is_visible():
                got.first.click()
                page.wait_for_timeout(500)
            page.mouse.move(5, 5)
            page.locator(".themes-card").nth(1).evaluate("e => e.scrollIntoView({block: 'start'})")
            page.wait_for_timeout(700)
            page.screenshot(path=os.path.join(out, "%s_themes.png" % prefix))
            if "--tick" in sys.argv:                    # the tick box and the selects, used as a person does
                card = page.locator(".themes-card").nth(1)
                tick = card.locator(".themes-dates input[type=checkbox], .themes-dates [role=checkbox]").first
                tick.click()
                page.wait_for_timeout(700)
                print("unticked:", card.locator(".themes-dates").inner_text().replace("\n", " | "), flush=True)
                tick = card.locator(".themes-dates input[type=checkbox], .themes-dates [role=checkbox]").first
                tick.click()
                page.wait_for_timeout(700)
                print("ticked:", card.locator(".themes-dates").inner_text().replace("\n", " | ")[:300], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
