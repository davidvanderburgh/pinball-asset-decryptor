"""PAD-2360 proof shots: Auto-name call-outs on the makers that find sounds by name.

    python scripts/shot_pad2360.py <repo> <out_dir> <maker> <project> <game_file> [search]

Serves <repo> with <maker> picked and takes two shots:

* ``extract.png`` - the Extract tab, the pointer on "Auto-name call-outs"
  (absent before PAD-2360) so its tooltip shows;
* ``audio.png`` - the Audio tab with the comments shown, searched to <search>, or the
  speech, where each callout's words are its comment.

Serve an untouched checkout for the before shots and the ticket branch for the
after ones.  Needs Playwright (the user site-packages one) and the installed
Edge.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def main():
    repo, out_dir, maker, project, card = sys.argv[1:6]
    search = sys.argv[6] if len(sys.argv) > 6 else "speech/"
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2360-")
    launcher = os.path.join(scratch, "launch2360.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_input": card,
                                                "extract_output": project,
                                                "write_assets": project}}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1600, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(3)
            box = page.locator("label:has-text('Auto-name call-outs')")
            print("call-outs box found:", box.count(), flush=True)
            if box.count():
                box.first.hover()
            else:
                page.mouse.move(5, 5)
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out_dir, "extract.png"))
            webui_shot.api(url, "ui.select_tab", "audio")
            time.sleep(4)
            webui_shot.api(url, "audio.set_show_comments", True)
            time.sleep(1)
            webui_shot.api(url, "ui.set", "audio", "search", search)
            time.sleep(3)
            page.mouse.move(5, 5)
            time.sleep(1)
            page.screenshot(path=os.path.join(out_dir, "audio.png"))
            print("shots in", out_dir, "| page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
