"""PAD-2092 shot: the Tips panel of the Stern Modes tab, scrolled to "Co-op play".

    python scripts/shot_pad2092.py <out.png>
"""
import os
import site
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def main():
    out = os.path.abspath(sys.argv[1])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    repo = os.path.dirname(HERE)
    webui_shot.REPO = repo
    real = os.path.join(os.environ.get("APPDATA", ""), "pinball_decryptor", "settings.json")
    scratch = tempfile.mkdtemp(prefix="pad2092-")
    proc, url = webui_shot.start_server(real, scratch,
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
            page.wait_for_timeout(1500)
            try:
                webui_shot.api(url, "ui.select_tab", "modes")
            except Exception as e:  # noqa: BLE001
                print("select_tab:", e, flush=True)
            page.wait_for_timeout(1500)
            page.locator(".sx-help").first.click()
            page.wait_for_timeout(500)
            item = page.get_by_text("Tips for this tab").first
            if item.count():
                item.click()
            else:
                print("no 'Tips for this tab' item", flush=True)
            page.wait_for_selector(".sx-tips-text h3", timeout=30000)
            page.wait_for_timeout(800)
            print("title:", page.locator(".sx-tips .hd .h2").inner_text(), flush=True)
            h = page.locator(".sx-tips-text h3", has_text="Co-op play").first
            h.evaluate("e => { const b = e.closest('.sx-tips-text'); b.scrollTop = e.offsetTop - 8; }")
            page.wait_for_timeout(500)
            tgt = page.get_by_text("Each team size has its own high score board").first
            tgt.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            page.mouse.move(5, 5)
            page.screenshot(path=out)
            print("visible:", tgt.is_visible(), "| errors:", errors, flush=True)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
