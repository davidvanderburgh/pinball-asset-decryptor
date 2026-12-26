"""PAD-2494 screenshots: the Modes tab on JJP, American Pinball and Dutch Pinball, before and after it edits the game's
own modes.

    python scripts/shot_pad2494.py <out dir> <before|after> [--only jjp,ap,dp]

Serves the app (PAD_SHOT_REPO, or this tree) on scratch settings and scratch mode folders, one maker at a time, with the
maker's update file as the input (PAD_SHOT_IMAGES).  Makes one form mode; "after" also changes one of the game's own
modes through the page's calls and opens it.  Nothing is built and no machine is used."""
import json
import os
import site
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402

IMAGES = os.environ.get("PAD_SHOT_IMAGES") or r"E:\D-drive backup 2026-12-23\Pinball\images"
#: maker -> (api name, input file, the game mode opened, [(key, value) set on it])
MAKERS = {"jjp": ("jjp", r"JJP\Wonka-v03.03.iso", None, [("points", "50000"), ("seconds", "90")]),
          "ap": ("apm", r"AP\houdini-gamecode_21.10.25.pkg", None, [("points_x", "2")]),
          "dp": ("dpm", r"Dutch Pinball\TBL-v1.15.zip", None, [("points", "5000")])}


def shoot(out, prefix, maker):
    ns, card, name, sets = MAKERS[maker]
    scratch = tempfile.mkdtemp(prefix="pad2494-%s-" % maker)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_input": os.path.join(IMAGES, card)}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_%s_MODES_DIR" % maker.upper(): os.path.join(scratch, "modes")}
    repo = os.environ.get("PAD_SHOT_REPO") or HERE
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[
        sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")])
    try:
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        webui_shot.api(url, "modes.%s_new" % ns, "Jungle Hunt", "form")
        time.sleep(1)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
                time.sleep(1)
            if prefix == "after":
                rows = page.locator(".jjpm-own-row")
                print(maker, "rows:", rows.count(), flush=True)
                row = rows.filter(has_text=name).first if name else rows.first
                raw = row.get_attribute("data-mode")
                for key, value in sets:
                    print(maker, raw, key, webui_shot.api(url, "modes.%s_own_set" % ns, raw, key, value), flush=True)
                row.click()
                time.sleep(2)
            page.mouse.move(2, 2)
            page.wait_for_timeout(700)
            page.screenshot(path=os.path.join(out, "%s_modes-%s.png" % (prefix, maker)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    a = sys.argv[1:]
    os.makedirs(a[0], exist_ok=True)
    who = a[a.index("--only") + 1].split(",") if "--only" in a else list(MAKERS)
    with ThreadPoolExecutor(len(who)) as ex:
        list(ex.map(lambda m: shoot(os.path.abspath(a[0]), a[1], m), who))
