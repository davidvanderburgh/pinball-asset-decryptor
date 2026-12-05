"""PAD-1909 proof shots: the Service menu tab's list of the app's settings, with the music modes' loudness rows.

    python scripts/shot_pad1909.py <repo to run> <project> <out dir> --prefix before|after [--card <source card>]

Serves <repo> on a COPY of the saved settings whose Stern project is <project> (capture mode), opens the Service menu
tab and shoots:

* <prefix>_svcmenu_settings.png - the map's side panel: the settings, those placed and those not used, each with the
  value it starts at;
* <prefix>_svcmenu_map.png - the whole "Arrange the menu" card.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1700, 1100


def main():
    repo, project, out = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1909-")
    with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
        settings = json.load(f)
    mf = settings.setdefault("manufacturers", {})
    stern = dict(mf.get("stern") or {})
    stern["extract_output"] = stern["write_assets"] = project
    if "--card" in sys.argv:                            # the card the project was made from (the menu's program)
        stern["extract_input"] = stern["write_original"] = sys.argv[sys.argv.index("--card") + 1]
    mf["stern"] = stern
    settings["manufacturer"] = "stern"
    src = os.path.join(scratch, "settings.json")
    with open(src, "w", encoding="utf-8") as f:
        json.dump(settings, f)
    webui_shot.REPO = repo
    import site
    proc, url = webui_shot.start_server(src, scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    shot = lambda target, name: target.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            try:
                page.wait_for_selector(".mm-side .mm-tile", timeout=120000)
            except Exception:
                shot(page, "debug")
                print("no list; page says:", page.inner_text("body")[:1500].encode("ascii", "replace").decode(), flush=True)
                raise
            time.sleep(2)
            names = page.eval_on_selector_all(".mm-side .mm-tile", "els => els.map(e => e.innerText.replace(/\\s+/g,' '))")
            for n in names:
                print("  ", n[:150].encode("ascii", "replace").decode(), flush=True)
            board = page.locator(".sm-board-card").first
            board.scroll_into_view_if_needed()
            time.sleep(0.5)
            shot(page.locator(".mm-side").first, "svcmenu_settings")
            shot(board, "svcmenu_map")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
