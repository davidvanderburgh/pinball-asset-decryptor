"""PAD-2450 screenshots: Play options and Service menu on Stern Spike 1, Chicago Gaming and Pedretti.

    python scripts/shot_pad2450.py <repo> <out dir> [--prefix before|after] [--only <name>]

Serves <repo> on scratch settings, scratch mode folders and stand-ins for the games (files with the right names and
nothing in them). Before: the Modes tab, with neither tab in the left menu. After: the tab, with options set through its
own calls. Nothing is written to a card.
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

#: name -> (manufacturer, its key, the tab after)
SHOTS = {"play-options-spike1": ("stern", "s1m", "titleopts"), "play-options-cgc": ("cgc", "cgm", "titleopts"),
         "play-options-pedretti": ("pedretti", "pgm", "titleopts"), "service-menu-spike1": ("stern", "s1m", "pagemenu")}
SET = (("handicap", "1 0 -1 0"), ("difficulty", "hard"), ("coop", "teams"), ("captions", "on top"))


def stand_in(key, scratch):
    """A file (Spike 1) or project folder (the others) the app takes for the game: names only."""
    if key == "s1m":
        path = os.path.join(scratch, "GOT_LE-1_37.iso")
        open(path, "wb").close()
        return path
    path = os.path.join(scratch, "game")
    files = {"cgm": ["afmdata/rom/mars1_1.rom"], "dpm": ["opt/pinterface"]}.get(key, ["update/pp", "update/andata/dtt.so"])
    for f in files:
        os.makedirs(os.path.dirname(os.path.join(path, f)), exist_ok=True)
        open(os.path.join(path, f), "wb").close()
    return path


def shoot(repo, out, name, prefix, pw, size=(1440, 1000)):
    maker, key, tab = SHOTS[name]
    scratch = tempfile.mkdtemp(prefix="pad2450-")
    settings = os.path.join(scratch, "settings.json")
    game = stand_in(key, scratch)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_%s_MODES_DIR" % {"dpm": "DP"}.get(key, key.upper()): os.path.join(scratch, key + "_modes")}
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
        api("ui.select_tab", "modes")
        time.sleep(5)
        if prefix == "after":
            api("modes.%s_new" % key, "Life")                       # a mode of the person's own
            api("ui.select_tab", tab)
            for k, v in SET:
                api("%s.set_option" % tab, k, v)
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
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for name in SHOTS:
            if only in ("", name):
                shoot(repo, out, name, prefix, pw)


if __name__ == "__main__":
    main()
