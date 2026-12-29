"""PAD-2600 shots: the Network tab's Score feed page with the Duel card, and the Service menu tab with the Duel row.

    python scripts/shot_pad2600.py <repo to run> <out dir> --prefix before|after --source <project>

A scratch copy of a stock Godzilla project (the PAD-1911 harness's files), with Duel ticked and the machine named where
the app knows it. Nothing is written to a card.
"""
import json
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import webui_shot  # noqa: E402
import shot_pad1911 as base  # noqa: E402


def settings(project, where):
    """A settings file that knows the scratch project and nothing else: no project of the user's can be opened."""
    path = os.path.join(where, "settings.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "projects": [{"folder": project, "manufacturer": "stern", "last_opened": "2099-01-01 00:00"}]}, f)
    return path


def staged(after):
    keys = ["game_history", "race_best"] + (["duel"] if after else [])
    return {"service_menu": {"on": keys, "pages": [{"id": "ex", "name": "Extras", "keys": keys, "under": "machine"}]},
            **({"duel": {"name": "GARAGE"}} if after else {})}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    source = sys.argv[sys.argv.index("--source") + 1]
    webui_shot.REPO = repo
    scratch = tempfile.mkdtemp(prefix="PAD-2600-")
    project = base.scratch_project(source, os.path.join(scratch, prefix, "godzilla_stock"), staged=staged(prefix == "after"))
    from pinball_decryptor.core import extract_source, project_file
    card = (extract_source.read_extract_source(project) or {}).get("input_path", "")
    project_file.save(project_file.anchor_path(project), manufacturer_key="stern",
                      paths={"extract_input": card, "extract_output": project, "write_assets": project,
                             "write_original": card}, extract_options={})
    import site
    proc, url = webui_shot.start_server(settings(project, os.path.dirname(project)), scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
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

            # stop unless the scratch project is the one open: a picture must never open a project of the user's
            page.wait_for_timeout(2000)
            text = json.dumps(webui_shot.state(url)).lower()
            if json.dumps(os.path.normpath(project)).strip('"').lower() not in text:
                raise SystemExit("the scratch project is not open")

            def close_tips():
                scrim = page.locator(".scrim")
                if scrim.count():                                   # a question the scratch copy's project asks as it opens
                    print("dialog:", scrim.first.inner_text()[:300].replace("\n", " | "), flush=True)
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(700)
                got = page.get_by_text("Got it", exact=True)
                if got.count() and got.first.is_visible():
                    got.first.click(timeout=3000)
                    page.wait_for_timeout(500)
                page.mouse.move(5, 5)
            webui_shot.api(url, "ui.select_tab", "network")
            page.wait_for_timeout(1500)
            webui_shot.api(url, "network.open_sub", "feed")
            page.wait_for_selector(".goto-score-feed", timeout=30000)
            page.wait_for_timeout(2500)
            close_tips()
            if page.locator(".goto-net-duel").count():
                page.locator(".goto-net-duel").first.evaluate("e => e.scrollIntoView({block: 'center'})")
                page.wait_for_timeout(500)
            page.screenshot(path=os.path.join(out, "%s_network-duel.png" % prefix))
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            page.wait_for_selector(".sm-board-card", timeout=30000)
            page.wait_for_timeout(3000)
            page.locator(".mm-pool-hd").first.evaluate(
                "e => (e.closest('.sm-board-card') || e).scrollIntoView({block: 'start'})")
            page.wait_for_timeout(800)
            close_tips()
            page.screenshot(path=os.path.join(out, "%s_service-menu.png" % prefix))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
