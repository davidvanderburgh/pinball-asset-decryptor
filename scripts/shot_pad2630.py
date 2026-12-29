"""PAD-2630 proof shots: New mode on the other makers' Modes tab, with the box that takes a sentence.

    python scripts/shot_pad2630.py <repo to run> <out dir> --prefix before|after [--only jjp,pb,spike1,...] [--write]

Serves <repo> on scratch settings and scratch mode folders, opens New mode and shoots the Blocks step (the form step on
a game whose modes are only a form). With --write it also types a sentence in and shoots the mode it made. The model has
to be on the PC for that (PAD_PAYLOAD_DIR); nothing is downloaded.
"""
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from shot_pad2268 import ready, start  # noqa: E402

IMAGES = os.environ.get("PAD2630_IMAGES", "E:/D-drive backup 2026-12-23/Pinball/images")
HURRY = "a 30 second hurry-up on the %s worth 5 million"
#: name -> (manufacturer, its input, the kind of mode, a sentence)
CASES = {"jjp": ("jjp", "JJP/Godfather-v02.03.iso", "blocks", HURRY % "left ramp"),
         "pb": ("pb", "Pinball Brothers/pbap411.upd", "blocks", HURRY % "left ramp"),
         "spike1": ("stern", "", "form", "30 seconds, the left ramp scores 5 million"),
         "spooky": ("spooky", "Spooky/code_H78.pkg", "blocks", HURRY % "left ramp"),
         "ap": ("ap", "AP/bbq-gamecode_24.07.04.pkg", "blocks", HURRY % "left ramp")}


def one(repo, name, out, prefix, page, write, image):
    mfr, card, kind, sentence = CASES[name]
    scratch = tempfile.mkdtemp(prefix="PAD-2630-shot-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr}, f)
    for k in ("SPOOKY", "PB", "BOF", "AP", "DP", "S1M", "CGM", "PGM", "JJP"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(scratch, k.lower() + "_modes")
    api, url = start(repo, settings, scratch)
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                         " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
    api("ui.pick_manufacturer", mfr)
    time.sleep(1)
    api("ui.set", "extract", "input", image or IMAGES + "/" + card)
    api("ui.select_tab", "modes")
    time.sleep(6)
    page.goto(url)
    ready(page)

    def shot(what):
        p = os.path.join(out, "%s_%s-%s.png" % (prefix, name, what))
        page.screenshot(path=p)
        print("shot", p, flush=True)
    time.sleep(3)
    for g in page.get_by_role("button", name=re.compile("Got it")).all():
        g.click()
    page.get_by_role("button", name=re.compile(r"^\s*New( mode)?…?\s*$")).first.click()
    time.sleep(1)
    if page.locator(".nmw-tile").count():                   # one way to make a mode: its step comes at once
        page.locator('.nmw-tile[data-kind="%s"]' % kind).first.click()
    time.sleep(1.5)
    shot("new-mode")
    if not write:
        return
    page.locator("#nmw-words").fill(sentence)
    page.locator(".nmw button", has_text="Write it").first.click()
    page.locator(".nmw-made, .nmw-missing").first.wait_for(timeout=400000)
    time.sleep(1)
    shot("written")
    page.locator(".nmw button", has_text=re.compile("^Show")).first.click()
    time.sleep(3)
    for g in page.get_by_role("button", name=re.compile("Got it")).all():
        g.click()
    time.sleep(1)
    shot("mode")


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    arg = lambda k, d="": sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d       # noqa: E731
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        for name in arg("--only", ",".join(CASES)).split(","):
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            try:
                one(repo, name, out, arg("--prefix"), page, "--write" in sys.argv, arg("--image"))
            except Exception as e:      # noqa: BLE001 - the other makers still get their shot
                print(name, "FAILED", repr(e)[:600], flush=True)
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "PAD-2630-failed-%s.png" % name))
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
