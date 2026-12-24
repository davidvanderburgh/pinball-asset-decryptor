"""PAD-2382 proof shots: the Emulate tab and the Modes tab on Chicago Gaming.

    python scripts/shot_pad2382.py <repo> <out_dir> <before|after> <project>

Serves <repo> with Chicago Gaming picked and *project* (a folder with the game's
``appdata/rom`` in it) as the open project, and photographs the sidebar with the tab
that is open: Emulate where the maker has one, and Modes with its build card.

PAD2382_IMAGE=<the .img a rig already runs> picks that image and lets the tab ask the
rig, so the shot shows the running game (PAD_SLOT says which rig).

Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import shutil
import site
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
    repo, out, when, project = sys.argv[1:5]
    os.makedirs(out, exist_ok=True)
    image = os.environ.get("PAD2382_IMAGE", "")
    scratch = tempfile.mkdtemp(prefix="pad2382-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "cgc",
                   "manufacturers": {"cgc": {"extract_output": project,
                                             "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env=dict({"PYTHONPATH": site.getusersitepackages()},
                       **({"PAD_UI_NO_RIG": "0"} if image else {})))
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "cgc")
            time.sleep(3)
            tip = page.locator("button.sx-hint-x")
            if tip.count():
                tip.first.click()
            print("the sidebar:", page.locator("nav, .sidebar, aside").first.inner_text()
                  .replace("\n", " | ")[:600])
            for tab, name in (("emulate_cgc", "emulate"), ("modes", "modes")):
                try:
                    webui_shot.api(url, "ui.select_tab", tab)
                except RuntimeError as e:         # before: the maker has no such tab
                    print(str(e).splitlines()[0])
                if image and name == "emulate":
                    box = page.locator("input[placeholder*='Installer.img']").first
                    box.fill(image)
                    box.press("Tab")
                time.sleep(12 if image else 4)
                if name == "modes":
                    b = page.locator("text=/Try it|Put in the project/").first
                    if b.count():
                        b.scroll_into_view_if_needed()
                        time.sleep(0.5)
                path = os.path.join(out, "%s_%s.png" % (when, name))
                page.screenshot(path=path)
                print("shot", path)
            print("page errors:", errors)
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
