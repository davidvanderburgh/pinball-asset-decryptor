"""PAD-2139 screenshots: the Expression lights page on a JJP, a Spooky and a Pinball Brothers game.

    python scripts/shot_pad2139.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings with each maker's card selected (Godfather 02.03, Alice Cooper,
Predator 1.0) and scratch mode folders. Before: the Modes tab, whose rail has no Expression lights on these makers.
After: the Expression lights page, with a show of the cabinet's lights (a ready-made one, through the page's own
calls) playing on the drawing. Shoots <prefix>_lights_<maker>.png. Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

GAMES = (("jjp", r"D:\Pinball\images\JJP\Godfather-v02.03.iso"),
         ("spooky", r"D:\Pinball\images\Spooky\ac-gamecode.pkg"),
         ("pb", r"D:\Pinball\images\Pinball Brothers\pbpp_predator_game_1_0.upd"))


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else None
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2139-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {k: {"extract_input": card} for k, card in GAMES}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    for k, _card in GAMES:
        env["PAD_%s_MODES_DIR" % k.upper()] = os.path.join(scratch, k + "_modes")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " } catch (e) {}")
            for mk, card in GAMES:
                if only and mk not in only:
                    continue
                api("ui.pick_manufacturer", mk)
                api("ui.set", "extract", "input", card)
                if prefix == "before":
                    api("ui.select_tab", "modes")
                else:
                    api("ui.select_tab", "lights")
                    time.sleep(4)
                    print(mk, "new show:", api("lights.new_show", "rainbow"), flush=True)
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(6)
                got = page.get_by_text("Got it", exact=True)
                if got.count():
                    got.first.click()
                    time.sleep(1)
                rail = page.locator("nav.rail").inner_text().replace("\n", " | ")
                print(mk, "rail:", rail[:400], flush=True)
                if prefix != "before":
                    play = page.locator("button", has_text="Play")
                    if play.count():
                        play.first.click()
                        time.sleep(2.5)
                page.screenshot(path=os.path.join(out, "%s_lights_%s.png" % (prefix, mk)))
                for line in page.locator("main").inner_text().splitlines()[:40]:
                    print("  |", line[:160], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
