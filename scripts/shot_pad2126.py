"""PAD-2126 proof shots: Auto-name music on Spooky (and the other non-Stern makers).

    python scripts/shot_pad2126.py <repo> <out_dir> <rob_zombie_project> <rob_zombie_card>

Serves <repo> with Spooky picked and takes two shots:

* ``extract.png`` - the Extract tab with the card and project set, the
  pointer on "Auto-name music" (absent before PAD-2126) so its tooltip shows;
* ``audio.png`` - the Audio tab on the Rob Zombie project, searched to its
  songs folder (SFX/_FZ), where Auto-name music put each found song in the
  sound's comment.

Serve the main checkout for the before shots and the ticket branch for the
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
    repo, out_dir, project, card = sys.argv[1:5]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2126-")
    launcher = os.path.join(scratch, "launch2126.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky",
                   "manufacturers": {"spooky": {"extract_input": card,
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
            webui_shot.api(url, "ui.pick_manufacturer", "spooky")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(3)
            box = page.locator("label:has-text('Auto-name music')")
            print("music box found:", box.count(), flush=True)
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
            webui_shot.api(url, "ui.set", "audio", "search", "_FZ/")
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
