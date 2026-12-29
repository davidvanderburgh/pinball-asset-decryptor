"""PAD-2635 screenshots: Lamp colors on the Play options tab of the makers other than Stern Spike 2.

    python scripts/shot_pad2635.py <repo> <out dir> [--prefix before|after] [--only <name>]

Serves <repo> on scratch settings and scratch mode folders. The games are the real images where the app reads their name
only (PAD_SHOT_IMAGES), else shot_pad2450.py's stand-ins. After: a map is set through the page's own calls, and each check
prints ok / FAIL. Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2450 import stand_in  # noqa: E402

IMAGES = os.environ.get("PAD_SHOT_IMAGES", r"E:\D-drive backup 2026-12-23\Pinball\images")
#: name -> (manufacturer, its key, the game's file under IMAGES or "" for the stand-in)
SHOTS = {"play-options-jjp": ("jjp", "jjp", r"JJP\GunsNRoses-v03.03.iso"),
         "play-options-spike1": ("stern", "s1m", ""),
         "play-options-spooky": ("spooky", "spooky", r"Spooky\code_H78.pkg"),
         "play-options-bof": ("bof", "bof", r"BoF\lab.fun"),
         "play-options-pb": ("pb", "pb", r"Pinball Brothers\pbap145.upd"),
         "play-options-ap": ("ap", "ap", r"AP\houdini-gamecode_21.10.25.pkg"),
         "play-options-pedretti": ("pedretti", "pgm", "")}
PICKS = {"red": "#00b4a0", "yellow": "#ff5aa0", "white": "#ffb060"}


def until(what, secs=20):
    """Wait for *what*() to be true, up to *secs*; whether it was."""
    end = time.time() + secs
    while time.time() < end:
        if what():
            return True
        time.sleep(0.25)
    return False


def shoot(repo, out, name, prefix, pw, size=(1440, 1500)):
    maker, key, card = SHOTS[name]
    scratch = tempfile.mkdtemp(prefix="pad2635-")
    settings = os.path.join(scratch, "settings.json")
    game = os.path.join(IMAGES, card) if card else stand_in(key, scratch)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_%s_MODES_DIR" % key.upper(): os.path.join(scratch, key + "_modes")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", maker)
        if key == "s1m":
            api("ui.set_era", "spike1")
        api("ui.set", "extract", "output" if key == "pgm" else "input", game)
        api("ui.select_tab", "modes")
        if key in ("s1m", "pgm"):                                   # a mode of the person's own, once the title is read
            until(lambda: os.path.isdir(os.path.join(scratch, key + "_modes")), 6)
            api("modes.%s_new" % key, "Life")
        api("ui.select_tab", "titleopts")
        if prefix == "after":
            print(name, "ticked:", api("titleopts.set_option", "lamp_colours", "on"))
            for k, v in PICKS.items():
                api("titleopts.set_lamp_colour", k, v)
        time.sleep(1)
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0');"
                             " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.locator(".to-opt").first.wait_for(timeout=30000)
        if prefix == "after":
            page.locator(".lampc-pf .ls-look, .lampc-none").first.wait_for(timeout=30000)    # the picture is read
        time.sleep(1)
        if prefix == "after":
            card_el = page.locator(".goto-opt-lamp_colours, .goto-lamp_colours").first
            card_el.scroll_into_view_if_needed()
            got = {k: page.locator(".lampc-row[data-colour=%s] input" % k).input_value() for k in PICKS}
            print("ok" if got == PICKS else "FAIL", name, "the picks show:", got)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print(name, "cards:", page.locator(".to-opt").count(), "page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d          # noqa: E731
    prefix, only = arg("--prefix", "after"), arg("--only", "")
    os.makedirs(out, exist_ok=True)
    from concurrent.futures import ThreadPoolExecutor
    from playwright.sync_api import sync_playwright

    def one(name):
        with sync_playwright() as pw:                       # one a thread: its objects can't be shared
            shoot(repo, out, name, prefix, pw)
    with ThreadPoolExecutor(4) as pool:                     # four servers at a time: a server is one Python process
        list(pool.map(one, [n for n in SHOTS if only in ("", n)]))


if __name__ == "__main__":
    main()
