"""PAD-2155 proof shot: the Modes tab on an American Pinball or Dutch Pinball game.

    python scripts/shot_pad2155.py <out-dir> <name> <ap|dp> <game file>
    (PAD2155_TAB=multiboot: the Multi-boot tab instead; PAD2155_REPO=<tree>: run that tree, for a before shot)

writes <out-dir>/<name>.png: the app on American Pinball (ap) or Dutch Pinball (dp)
with the game file as the game to open and the Modes tab asked for.  Before
PAD-2155 neither maker has a Modes tab, so the shot is the tab bar without one;
after it, the tab holds the game's custom modes (the example ones, seeded into a
scratch folder).  The server runs from THIS tree against a scratch settings
folder (shot_pad980.py's rig).
"""

import json
import os
import sys
import tempfile
import time

REPO = os.environ.get("PAD2155_REPO") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAB = os.environ.get("PAD2155_TAB", "modes")      # multiboot: the Multi-boot tab (its Custom modes row)
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def shoot(out_dir, name, mfr, upd, wait):
    scratch = tempfile.mkdtemp(prefix="pad2155-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_%s_MODES_DIR" % mfr.upper(): os.path.join(scratch, mfr + "_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", mfr)
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        try:
            webui_shot.api(url, "ui.select_tab", TAB)
            print(TAB, "tab selected", flush=True)
        except Exception as e:                      # the before code has no such tab
            print("no modes tab:", e, flush=True)
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": int(os.environ.get("PAD2155_H", "1000"))})
            page.add_init_script("try { localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out, full_page=TAB != "modes")
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, mfr, upd = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], os.path.abspath(sys.argv[4])
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, mfr, upd, float(os.environ.get("PAD2155_WAIT", "4")))


if __name__ == "__main__":
    main()
