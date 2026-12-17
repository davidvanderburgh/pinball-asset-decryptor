"""PAD-2156 proof shot: the Modes tab on a Barrels of Fun game.

    python scripts/shot_pad2156.py <out-dir> <name> <BoF image (.fun)>

writes <out-dir>/<name>.png: the app on Barrels of Fun with the image as the
game to open and the Modes tab asked for.  Before PAD-2156 Barrels of Fun has
no Modes tab, so the shot is the tab bar without one; after it, the tab holds
the game's custom modes (the example ones, seeded into a scratch folder).  The
server runs from THIS tree against a scratch settings folder (shot_pad980.py's
rig).
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def shoot(out_dir, name, upd, wait):
    scratch = tempfile.mkdtemp(prefix="pad2156-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "bof"}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_BOF_MODES_DIR": os.path.join(scratch, "bof_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "bof")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        try:
            webui_shot.api(url, "ui.select_tab", "modes")
            print("modes tab selected", flush=True)
        except Exception as e:                      # the before code has no such tab
            print("no modes tab:", e, flush=True)
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": int(os.environ.get("PAD2156_H", "1000"))})
            page.add_init_script("try { localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")  # no My machines hint
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, upd = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, upd, float(os.environ.get("PAD2156_WAIT", "4")))


if __name__ == "__main__":
    main()
