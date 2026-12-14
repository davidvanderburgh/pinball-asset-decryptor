"""PAD-2108 shot: the Extract tab of an extracted Stern project, its Source
control pick set to "Git repository" (the log says what that did) and its
tooltip showing.

    python scripts/shot_pad2108.py <repo> <out.png> <project folder>

*repo* is the code to serve (the ticket's tree, or main's for the before shot).
"""
import os
import site
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def main():
    repo, out, project = (os.path.abspath(a) for a in sys.argv[1:4])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    webui_shot.REPO = repo
    real = os.path.join(os.environ.get("APPDATA", ""), "pinball_decryptor", "settings.json")
    scratch = tempfile.mkdtemp(prefix="pad2108-")
    proc, url = webui_shot.start_server(real, scratch, extra_env={
        "PYTHONPATH": repo + os.pathsep + site.getusersitepackages(),
        "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '1');"
                                 " localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page.wait_for_timeout(1500)
            webui_shot.api(url, "ui.select_tab", "extract")
            webui_shot.api(url, "ui.set", "extract", "output", project)
            page.wait_for_timeout(1500)
            sel = page.locator("#x-vcs")
            if sel.count():
                sel.select_option("git_repo")
                page.wait_for_timeout(2500)
                sel.scroll_into_view_if_needed()
                sel.hover()
                page.wait_for_timeout(1200)
            else:
                print("no Source control pick on this build", flush=True)
            page.screenshot(path=out)
            print("saved", out, "errors:", errors, flush=True)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
