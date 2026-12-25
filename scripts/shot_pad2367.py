"""PAD-2367 screenshots: a form mode's screen rows (and the layout editor) on the Modes tab of each maker.

    python scripts/shot_pad2367.py <out dir> <before|after> [--only spooky,pb,bof,ap,dp] [--at "Heading"]
                                   [--set key=value]... [--name modes]

Serves the app from this tree on scratch settings and scratch mode folders, one maker at a time (all at once, each on
its own port), with the maker's stock file as the input. Makes one form mode and shoots <prefix>_<name>_<maker>.png.
Nothing is written to a card.
"""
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
MAKERS = {"spooky": ("spk", r"Spooky\code_H78.pkg"), "pb": ("pb", r"Pinball Brothers\pbq0210G.upd"),
          "bof": ("bof", r"BoF\lab.fun"), "ap": ("apm", r"AP\houdini-gamecode_21.10.25.pkg"),
          "dp": ("dpm", r"Dutch Pinball\TBL-v1.15.zip"), "jjp": ("jjp", r"JJP\GunsNRoses-v03.03.iso")}
SCROLL = """(want) => { const all = [...document.querySelectorAll('*')].filter(x => x.children.length === 0);
    for (const w of want) { const e = all.find(x => x.textContent.trim() === w && x.offsetParent);
        if (e) { e.scrollIntoView({block: 'start'}); return w; } } return ''; }"""


def shoot(out, prefix, maker, at, values, name):
    ns, card = MAKERS[maker]
    scratch = tempfile.mkdtemp(prefix="pad2367-%s-" % maker)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_input": os.path.join(IMAGES, card)}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    for k in MAKERS:
        env["PAD_%s_MODES_DIR" % k.upper()] = os.path.join(scratch, k + "_modes")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(os.environ.get("PAD_SHOT_REPO") or HERE, "Pinball Asset Decryptor.pyw")], extra_env=env)
    try:
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(4)
        print(maker, "made", webui_shot.api(url, "modes.%s_new" % ns, "Jungle Hunt", "form"), flush=True)
        time.sleep(1)
        for k, v in values:
            print(maker, k, webui_shot.api(url, "modes.%s_set" % ns, k, v), flush=True)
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
            print(maker, "at", page.evaluate(SCROLL, at), flush=True)
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_%s_%s.png" % (prefix, name, maker)))
            if os.environ.get("PAD_SHOT_VIDEO"):         # PAD-2492: New video mode by its button, the row it makes, its page
                page.get_by_text("New video mode", exact=True).click()
                page.get_by_placeholder("Its name").fill("Dive")
                page.keyboard.press("Enter")
                time.sleep(6)
                page.screenshot(path=os.path.join(out, "%s_%s_%s_editor.png" % (prefix, name, maker)))
                webui_shot.api(url, "ui.select_tab", "modes")
                time.sleep(5)
                page.screenshot(path=os.path.join(out, "%s_%s_%s_row.png" % (prefix, name, maker)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = lambda k, d: a[a.index(k) + 1] if k in a else d                            # noqa: E731
    sets = [a[i + 1].split("=", 1) for i, x in enumerate(a) if x == "--set"]
    os.makedirs(a[0], exist_ok=True)
    who = opt("--only", ",".join(MAKERS)).split(",")
    with ThreadPoolExecutor(5) as ex:
        for f in [ex.submit(shoot, os.path.abspath(a[0]), a[1], m, opt("--at", "On screen|Screen").split("|"), sets,
                            opt("--name", "modes")) for m in who]:
            try:
                f.result()
            except Exception as e:                                                   # noqa: BLE001
                print("FAILED", str(e)[:400], flush=True)
