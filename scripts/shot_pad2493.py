"""PAD-2493 screenshots: the mode form's list to pick from, what ends a mode and the lit shots.

    python scripts/shot_pad2493.py <repo> <out dir> <jjp|spk|pb> <image> [--prefix before|after]

Serves the app from <repo> on scratch settings and a scratch mode folder, opens the first example mode and shoots its
form. After: the new rows are filled in through the page's own set call first. Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

MAKERS = {"jjp": ("jjp", "PAD_JJP_MODES_DIR"), "spk": ("spooky", "PAD_SPOOKY_MODES_DIR"), "pb": ("pb", "PAD_PB_MODES_DIR")}
SET = {"starts_on": "select", "select_title": "PICK YOUR SHOW", "ends_on": "clock", "light_shots": "ff8000 blink"}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    ns, image = sys.argv[3:5]
    maker, env = MAKERS[ns]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2493-")
    modes = os.path.join(scratch, "modes")
    os.makedirs(modes)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1", env: modes})
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        webui_shot.api(url, "ui.pick_manufacturer", maker)
        webui_shot.api(url, "ui.set", "extract", "input", image)
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(6)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            page.locator(".jjpm-mode").first.click()
            page.wait_for_selector('.jjpm-row[data-key="start_count"]', timeout=20000)
            if prefix == "after":
                for k, v in SET.items():
                    webui_shot.api(url, "modes.%s_set" % ns, k, v)
                time.sleep(2)
            for name, key, block in (("rules", "start_count", "start"), ("lights", "lamps", "center")):
                page.evaluate("([k, b]) => document.querySelector(`.jjpm-row[data-key=\"${k}\"]`).scrollIntoView({block: b})", [key, block])
                time.sleep(1)
                if prefix == "after" and name == "rules" and ns != "pb":
                    page.locator('.jjpm-row[data-key="ends_on"] .jjpm-lbl').hover()
                    time.sleep(1.2)
                page.screenshot(path=os.path.join(out, "%s_%s_mode_%s.png" % (prefix, ns, name)))
            for k in list(SET) + ["shots"]:
                row = page.locator('.jjpm-row[data-key="%s"]' % k)
                print(ns, prefix, k, row.count() and row.first.inner_text().replace("\n", " | ")[:150], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
