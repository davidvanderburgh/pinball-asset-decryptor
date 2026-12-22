"""PAD-2261 (PR #102) proof shot: the Service menu tab on a project made from a renamed card.

    python scripts/shot_pad2261.py <repo to run> <renamed card> <out png>

Serves <repo> on scratch settings and an empty title cache (nothing has read the card yet), with a scratch project whose
extract record names <renamed card> and has no index name, and opens the Service menu tab first. The
card is only read. Prints what the tab says, its pages, and the Co-op Play row.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1500, 950


def main():
    repo, card, out = (os.path.abspath(a) for a in sys.argv[1:4])
    scratch = tempfile.mkdtemp(prefix="pad2261-")
    project = os.path.join(scratch, "proj")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "size": os.path.getsize(card)}, f)
    from_repo = "import sys; sys.path.insert(0, %r); " % repo
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(from_repo + "from pinball_decryptor.webui import host\n"
                "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            if "--spike3" in sys.argv:
                webui_shot.api(url, "ui.set_era", "spike3")
                time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            page.wait_for_function("() => document.querySelector('.mm-page') || /not there|not be read/.test("
                                   "document.body.innerText)", timeout=45000)
            hint = page.get_by_role("button", name="Got it")
            if hint.count():
                hint.first.click()
            page.mouse.move(W - 5, H - 5)
            time.sleep(1)
            page.screenshot(path=out)
            print(page.inner_text("body")[:3500].encode("ascii", "replace").decode())
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
