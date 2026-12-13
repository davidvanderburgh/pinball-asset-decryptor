"""PAD-2090 proof shot: the Extract tab for a Spike 3 card offers the Godot project.

    python scripts/shot_pad2090.py <repo> <out_dir> [--after]

Serves <repo> with the Pokemon Pro 0.88 card (PAD2090_CARD) as the Stern Extract input and an
empty scratch project folder as its output, then snaps the Extract tab with the pointer over the
Godot project tick box (after) or the Scenes one (before). Writes <before_|after_>extract.png.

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

CARD = os.environ.get("PAD2090_CARD") or (
    r"D:\Pinball\images\Stern\spike3\pokemon_pro-0_88_0_spike3.Release.64G.sdcard-secure.raw")
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2090.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_input": CARD, "extract_output": project,
                                                 "write_assets": project}}}, f)
    import site
    return webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                   extra_env={"PYTHONPATH": site.getusersitepackages()})


def main():
    repo, out_dir = sys.argv[1:3]
    after = "--after" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2090-")
    project = os.path.join(scratch, "pokemon_pro")
    os.makedirs(project)
    proc, url = _serve(repo, scratch, project)
    out = os.path.join(out_dir, ("after_" if after else "before_") + "extract.png")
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
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(4)
            box = page.locator("[data-key='cat_godot'], #cat_godot, label:has-text('Godot project')")
            if not after or not box.count():
                box = page.locator("label:has-text('Scenes')")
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
