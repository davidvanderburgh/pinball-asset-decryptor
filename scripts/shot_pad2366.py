"""PAD-2366 proof shot: a Pinball Brothers form mode, on the Modes tab, down at the rows the ticket adds.

    python scripts/shot_pad2366.py <out-dir> <name> <PB update> [--rules]

Without --rules the form is as it opens, scrolled to its last groups.  With --rules the new keys carry values and the
form is scrolled to the "Rules from Spike 2" group.  The server runs from THIS tree against a scratch settings folder
(shot_pad2038.py's rig).
"""

import json
import os
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

VALUES = json.loads(os.environ.get("PAD2366_VALUES") or "{}")

SCROLL = """(want) => { const all = [...document.querySelectorAll('*')].filter(x => x.children.length === 0);
    for (const w of want) { const e = all.find(x => x.textContent.trim().startsWith(w));
        if (e) { e.scrollIntoView({block: 'start'}); return w; } } return ''; }"""


def shoot(out_dir, name, upd, rules):
    scratch = tempfile.mkdtemp(prefix="pad2366-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb"}, f)
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "pb")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        print("made", webui_shot.api(url, "modes.pb_new", "Jungle Hunt", "form"), flush=True)
        time.sleep(2)
        for k, v in (VALUES if rules else {}).items():
            print(k, webui_shot.api(url, "modes.pb_set", k, v), flush=True)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            print("at", page.evaluate(SCROLL, ["Rules from Spike 2", "Coils"]), flush=True)
            time.sleep(1)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    shoot(os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3]), "--rules" in sys.argv)
