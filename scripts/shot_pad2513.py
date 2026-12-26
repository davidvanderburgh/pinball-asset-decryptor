"""PAD-2513 screenshots: idle pause and insert colours on Spike 1, Chicago Gaming and Pedretti, remote buttons on CGC.

    python scripts/shot_pad2513.py <repo> <out dir> [--prefix before|after] [--only <name>]

Serves <repo> on scratch settings, scratch mode folders and stand-ins for the games (shot_pad2450.py's: the right names,
nothing in them). Nothing is written to a card and no machine is contacted (the address is a documentation one).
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

#: name -> (manufacturer, its key, the tab, the Network page)
SHOTS = {"play-options-spike1": ("stern", "s1m", "titleopts", ""), "play-options-cgc": ("cgc", "cgm", "titleopts", ""),
         "play-options-pedretti": ("pedretti", "pgm", "titleopts", ""), "network-cgc": ("cgc", "cgm", "network", ""),
         "remote-buttons-cgc": ("cgc", "cgm", "network", "screen")}
SET = (("idle_pause", "on"), ("colour_blind", "red_green"))


def shoot(repo, out, name, prefix, pw, size=(1440, 1300)):
    maker, key, tab, sub = SHOTS[name]
    scratch = tempfile.mkdtemp(prefix="pad2513-")
    settings, game = os.path.join(scratch, "settings.json"), stand_in(key, scratch)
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
            api("ui.set", "extract", "input", game)
        else:
            api("ui.set", "extract", "output", game)
        if tab == "titleopts":
            api("ui.select_tab", "modes")
            time.sleep(5)
            api("modes.%s_new" % key, "Life")                       # a mode of the person's own
        api("ui.select_tab", tab)
        if tab == "network":
            api("network.set_address", "192.0.2.10")
            if sub:
                api("network.open_sub", sub)
        elif prefix == "after":
            for k, v in SET[:1 if key == "cgm" else 2]:             # a WPC remake has no colour inserts
                api("titleopts.set_option", k, v)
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
        time.sleep(4)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print(name, "page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for name in SHOTS:
            if only in ("", name) and not (prefix == "before" and name == "remote-buttons-cgc"):
                shoot(repo, out, name, prefix, pw)


if __name__ == "__main__":
    main()
