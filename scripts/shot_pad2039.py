"""PAD-2039 proof shot: Blocks modes on a Spooky game's Modes tab.

    python scripts/shot_pad2039.py <out-dir> <name> <Spooky update> <step>

step "new": the Modes tab after pressing New mode (before PAD-2039 that makes a
form mode at once; after it, a window offers Blocks or the form where the runtime plays blocks).
step "blocks": a blocks mode made over the app's own call, open in the editor.
The server runs from THIS tree against a scratch settings folder (shot_pad2032.py's rig).
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def shoot(out_dir, name, upd, step, wait):
    scratch = tempfile.mkdtemp(prefix="pad2039-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky"}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_SPOOKY_MODES_DIR": os.path.join(scratch, "spooky_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "spooky")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        if step == "blocks":
            print(webui_shot.api(url, "modes.spk_new", "Portal Frenzy", "blocks"), flush=True)
            time.sleep(2)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            if step == "new":
                page.get_by_role("button", name="New mode").first.click()
                time.sleep(2)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, upd, step = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3]), sys.argv[4]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, upd, step, float(os.environ.get("PAD2039_WAIT", "4")))


if __name__ == "__main__":
    main()
