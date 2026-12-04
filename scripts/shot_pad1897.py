"""PAD-1897 (PR #65) proof shots: the Service menu map's go-to icons, and the mouse back button.

    python scripts/shot_pad1897.py <repo to run> <out dir> --prefix before|after [--settings <settings.json>]

Serves <repo> on a COPY of the saved settings (capture mode: nothing written back into the project), opens the
Service menu tab and shoots its "Arrange the menu" map:

* <prefix>_svcmenu_map.png - the map's setting tiles (after: each with its go-to icon);
* after only: after_goto_landed.png - a click on one tile's icon (Co-op Play on Spike 3, else Handicap): the tab it
  opened, with the section flashing red; and the tab the mouse's back button (button 3) then returns to, printed.
"""
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1700, 950


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    settings = (sys.argv[sys.argv.index("--settings") + 1] if "--settings" in sys.argv
                else os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"))
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    scratch = tempfile.mkdtemp(prefix="pad1897-")
    import site
    proc, url = webui_shot.start_server(settings, scratch,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    shot = lambda page, name, **k: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)), **k)  # noqa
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
            api("ui.select_tab", "svcmenu")
            try:
                page.wait_for_selector(".mm-tile", timeout=90000)
            except Exception:
                shot(page, "debug")
                print("no map; page says:", page.locator(".sm-page").first.inner_text()[:600], flush=True)
                raise
            time.sleep(2)
            board = page.locator(".sm-board-card").first
            board.scroll_into_view_if_needed()
            time.sleep(0.5)
            shot(page, "svcmenu_map")
            icons = page.locator(".mm-goto")
            print("tiles", page.locator(".mm-tile").count(), "go-to icons", icons.count(),
                  "greyed", page.locator(".mm-goto.off").count(), flush=True)
            if prefix == "after" and icons.count():
                tips = page.eval_on_selector_all(
                    ".mm-tile", "els => els.map(t => [(t.querySelector('.mm-name')||t).textContent.trim(),"
                    " (t.querySelector('.mm-goto')||{}).title])")
                for name, tip in tips:
                    print("  %-28s %s" % (name[:28], tip), flush=True)
                tile = None
                for name in ("Co-op Play", "Handicap"):
                    c = page.locator(".mm-tile").filter(
                        has=page.locator(".mm-name", has_text=re.compile("^%s$" % name))).locator(".mm-goto")
                    if c.count():
                        tile = (name, c.first)
                        break
                print("clicking the icon on", tile[0], flush=True)
                tile[1].click()
                page.wait_for_selector(".goto-flash", timeout=10000)
                time.sleep(0.8)
                print("flashing:", page.evaluate("document.querySelector('.goto-flash').className"), flush=True)
                shot(page, "goto_landed")
                time.sleep(1)
                page.evaluate("for (const t of ['mousedown','mouseup']) window.dispatchEvent("
                              "new MouseEvent(t, {button: 3, bubbles: true, cancelable: true}))")
                page.wait_for_selector(".mm-tile", timeout=20000)
                print("mouse back returned to the Service menu map", flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
