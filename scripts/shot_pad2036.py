"""PAD-2036 proof shots: light shows, gauges and menus in a Pinball Brothers blocks mode.

    python scripts/shot_pad2036.py <out-dir> <name> <PB update> <step>

step "palette": a blocks mode open, its palette scrolled to the Screen and Lights blocks.
step "shows": the same mode with its Light shows page open (before PAD-2036 there is none: the Blocks page shows).
step "menus": the Blocks page scrolled to its Menus row (before PAD-2036 there is none).
The server runs from THIS tree against a scratch settings folder (shot_pad2035.py's rig).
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


def shoot(out_dir, name, upd, step, wait):
    scratch = tempfile.mkdtemp(prefix="pad2036-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb"}, f)
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "pb")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        print(webui_shot.api(url, "modes.pb_new", "Spin Frenzy", "blocks"), flush=True)
        time.sleep(2)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            page.evaluate("""() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim().startsWith('Hide log'));
                if (b) b.click(); }""")
            time.sleep(1)
            if step == "palette":
                page.evaluate("""() => { const h = [...document.querySelectorAll('.bk-pal-h')].find(x => x.textContent.trim() === 'Screen');
                    if (h) h.scrollIntoView({block: 'start'}); }""")
            elif step == "shows":
                tab = page.get_by_role("tab", name="Light shows")
                if tab.count():
                    tab.first.click()
                    time.sleep(3)
            elif step == "menus":
                page.evaluate("""() => { const h = [...document.querySelectorAll('.bk-ws *')].find(x => x.children.length === 0 && x.textContent.trim() === 'Menus');
                    if (h) h.scrollIntoView({block: 'start'}); }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, upd, step = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3]), sys.argv[4]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, upd, step, float(os.environ.get("PAD2036_WAIT", "4")))


if __name__ == "__main__":
    main()
