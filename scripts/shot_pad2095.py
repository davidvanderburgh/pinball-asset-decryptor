"""PAD-2095 proof shot: the Audio tab's trim / pad note for Chicago Gaming's remakes.

    python scripts/shot_pad2095.py <repo> <out_png>

Serves <repo> with CGC picked and an empty scratch project, opens the Audio tab and holds
the pointer over "Trim / pad replacements to the original slot length", whose tooltip says
how Cactus Canyon's sounds play.  Serve the main checkout for the before shot and the
ticket branch for the after one.

Needs Playwright (the user site-packages one) and the installed Edge.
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
    repo, out = sys.argv[1:3]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2095-")
    project = os.path.join(scratch, "cactus_canyon")
    os.makedirs(project)
    launcher = os.path.join(scratch, "launch2095.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "cgc",
                   "manufacturers": {"cgc": {"extract_output": project,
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
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "cgc")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "audio")
            time.sleep(4)
            box = page.locator("label:has-text('Trim / pad replacements')")
            print("trim box found:", box.count(), flush=True)
            if box.count():
                box.first.hover()
                time.sleep(1.5)
            page.screenshot(path=out)
            print("shot", out, "| page errors:", errors, flush=True)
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
