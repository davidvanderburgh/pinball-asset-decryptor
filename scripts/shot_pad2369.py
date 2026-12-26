"""PAD-2369 proof shots: which blocks each maker's palette offers, and why the rest are greyed.

    python scripts/shot_pad2369.py <repo to run> <out dir> --prefix before|after [--only jjp,spooky,pb,pinheck,ap]

Serves <repo> on scratch settings and scratch mode folders. For each maker a new blocks mode is made (on JJP with a
Fill the gauge block and a light show in it) and the editor is shot with its palette scrolled to the Screen group.
Nothing is built.
"""
import os
import re
import sys
import tempfile
import time
import json

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from shot_pad2268 import ready, start  # noqa: E402

IMAGES = os.environ.get("PAD2369_IMAGES", "E:/D-drive backup 2026-12-23/Pinball/images")
W, H = 1440, 1160
N = lambda v: {"k": "num", "v": v}      # noqa: E731
PROGRAM = {"vars": [{"name": "hits", "reset": "mode"}], "timers": [{"name": "hurry"}], "scripts": [
    {"hat": {"kind": "mode_start"}, "do": [{"op": "hud_gauge", "value": N(2)}, {"op": "show", "show": "burst"},
                                           {"op": "hud_progress", "value": N(3)}]},
    {"hat": {"kind": "any_shot"}, "do": [{"op": "score", "points": N(1000000)}]}]}
#: name -> (manufacturer, its input, the api names' prefix, the group the palette is scrolled to)
CASES = {"jjp": ("jjp", "JJP/Godfather-v02.03.iso", "jjp", "Screen"),
         "spooky": ("spooky", "Spooky/code_H78.pkg", "spk", "Balls and flippers"),
         "pb": ("pb", "Pinball Brothers/pbap411.upd", "pb", "Score and variables"),
         "pinheck": ("spooky", "Spooky/Jetsons_Code.zip", "spk", "Balls and flippers"),
         "ap": ("ap", "AP/bbq-gamecode_24.07.04.pkg", "apm", "Balls and flippers")}
SCROLL = """(name) => { const h = [...document.querySelectorAll('.bk-pal-h')].find(x => x.textContent.trim() === name);
  const pal = document.querySelector('.bk-palette'); if (h) pal.scrollTop += h.getBoundingClientRect().top - pal.getBoundingClientRect().top; }"""
LIST = """() => [...document.querySelectorAll('.bk-pal')].map(b => (b.getAttribute('aria-disabled') ? '- ' : '+ ') + b.textContent.trim())"""


def one(repo, name, out, prefix, page):
    mfr, image, api_name, group = CASES[name]
    scratch = tempfile.mkdtemp(prefix="pad2369-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr}, f)
    for k in ("SPOOKY", "PB", "BOF", "AP", "DP"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(scratch, k.lower() + "_modes")
    api, url = start(repo, settings, scratch)
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
    api("ui.pick_manufacturer", mfr)
    time.sleep(1)
    api("ui.set", "extract", "input", IMAGES + "/" + image)
    api("ui.select_tab", "modes")
    time.sleep(6)
    fn = api("modes.%s_new" % api_name, "Gauge Rush", "blocks")
    fn = fn.get("fn") if isinstance(fn, dict) else fn
    print(name, "new mode:", fn, flush=True)
    time.sleep(2)
    if name == "jjp":
        api("modes.jjp_blocks_save", fn, PROGRAM)
        time.sleep(2)
    page.goto(url)
    ready(page)
    page.wait_for_selector(".bk-pal", timeout=180000)
    time.sleep(2)
    for g in page.get_by_role("button", name=re.compile("Got it")).all():
        g.click()
    rows = page.evaluate(LIST)
    with open(os.path.join(tempfile.gettempdir(), "pad2369_%s_%s.txt" % (prefix, name)), "w", encoding="utf-8") as f:
        f.write("\n".join(rows))
    print(name, len(rows), "blocks,", sum(r[0] == "-" for r in rows), "greyed", flush=True)
    page.evaluate(SCROLL, group)
    time.sleep(0.5)
    off = page.locator('.bk-pal[aria-disabled="true"]:visible')
    pal = page.locator(".bk-palette").first.bounding_box()
    for i in range(off.count()):
        b = off.nth(i).bounding_box()
        if b and pal["y"] + 60 < b["y"] < pal["y"] + pal["height"] - 60 and b["y"] < H - 160:
            page.mouse.move(b["x"] + 20, b["y"] + b["height"] / 2)      # its reason, in its tooltip
            time.sleep(1.5)
            break
    p = os.path.join(out, "%s_%s-palette.png" % (prefix, name))
    page.screenshot(path=p)
    print("shot", p, flush=True)


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else list(CASES)
    os.makedirs(out, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        for name in only:
            page = browser.new_page(viewport={"width": W, "height": H})
            try:
                one(repo, name, out, prefix, page)
            except Exception as e:      # noqa: BLE001 - the other makers still get their shot
                print(name, "FAILED", repr(e)[:600], flush=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
