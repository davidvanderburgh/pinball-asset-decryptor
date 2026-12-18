"""PAD-2200 shots: Play options > Split Flipper Battle, its top card (where the loading picture is set).

    python scripts/shot_pad2200.py <repo to run> <out dir> --prefix before|after [--source <project>]

A scratch copy of a stock Godzilla project (the PAD-1911 harness's files) with the battle ticked. In the after run the
battle also has a loading picture set (battle/loading.png, 3 seconds). <prefix>_battle_top.png is the card.
Nothing is written to a card.
"""
import json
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
    battle = {"on": True}
    if prefix == "after":
        battle.update(loading="battle/loading.png", loading_secs=3)
    project = base.scratch_project(source, os.path.join(out, "scratch_" + prefix, "godzilla_stock"),
                                   staged={"battle": battle})
    if prefix == "after":
        from PIL import Image
        os.makedirs(os.path.join(project, "battle"), exist_ok=True)
        Image.new("RGB", (1360, 768), (40, 20, 60)).save(os.path.join(project, "battle", "loading.png"))
    import site
    import tempfile
    scratch = tempfile.mkdtemp(prefix="pad2200-")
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
            webui_shot.api(url, "ui.select_tab", "playopts")
            page.wait_for_timeout(3000)
            webui_shot.api(url, "playopts.open_sub", "battle")
            card = page.locator(".goto-battle").first
            card.wait_for(timeout=60000)
            page.wait_for_timeout(2500)
            for _ in range(3):
                got = page.get_by_text("Got it", exact=True)
                if not got.count():
                    break
                got.first.click()
                page.wait_for_timeout(500)
            card.evaluate("e => e.scrollIntoView({block: 'start'})")
            page.wait_for_timeout(600)
            page.mouse.move(5, 5)
            bb = card.bounding_box()
            page.screenshot(path=os.path.join(out, "%s_battle_top.png" % prefix),
                            clip={"x": max(0, bb["x"] - 12), "y": max(0, bb["y"] - 12),
                                  "width": bb["width"] + 24, "height": bb["height"] + 24})
            print("card:", card.inner_text().replace("\n", " | ")[:600], flush=True)
            tips = page.locator(".goto-battle [title]")
            print("tips:", json.dumps([tips.nth(i).get_attribute("title") for i in range(tips.count())])[:1500],
                  flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
