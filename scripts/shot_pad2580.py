"""PAD-2580: the Network tab's Twitch chat page for a maker that is not Stern (shot_pad2555_host.py serves it), on scratch settings and with a stand-in for Twitch.

    python scripts/shot_pad2580.py <out-dir> <before|after> <maker> [--repo DIR]
"""
import argparse
import json
import os
import shutil
import site
import sys
import tempfile

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))

GAMES = {
    "jjp": {"game": "Guns N' Roses 03.03", "can": [
        ["mode 0", "GOLD RUSH"], ["mode 1", "ENCORE"], ["award points", ""], ["award save", ""], ["award ball", ""],
        ["award extra", ""], ["handicap points", ""], ["handicap lights", ""]]},
    "cgc": {"game": "Medieval Madness", "can": [
        ["mode 0", "SHOT RUSH"], ["mode 1", "CASTLE SIEGE"], ["award points", ""], ["handicap points", ""],
        ["handicap lights", ""]]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("maker", choices=sorted(GAMES))
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    webui_shot.REPO = a.repo
    scratch = tempfile.mkdtemp(prefix="pad2580_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2555_host.py")],
                                        extra_env={"PAD2555": json.dumps({"repo": a.repo, **GAMES[a.maker]}), "PAD_NO_NOTICES": "",
                                                   "PYTHONPATH": site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    shot = lambda page, what: page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, what)))  # noqa: E731
    try:
        ask = lambda m, *args: webui_shot.api(url, m, *args)                                            # noqa: E731
        with sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge")
            app = edge.new_page(viewport={"width": 1280, "height": 1300})
            app.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            app.goto(url)
            app.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", a.maker)
            ask("ui.select_tab", "network")
            ask("network.open_sub", "phone")
            app.wait_for_selector(".goto-net-phone")
            app.wait_for_timeout(800)
            if not app.get_by_text("Twitch chat").count():          # the app before the ticket: the menu has no such page
                shot(app, "twitch-page-" + a.maker)
            else:
                ask("network.open_sub", "twitch")
                app.wait_for_selector(".goto-net-twitch")
                box = app.locator(".goto-net-twitch input[type=text]").first
                box.fill("https://www.twitch.tv/yourchannel")
                box.press("Enter")
                app.locator(".goto-net-twitch label", has_text="Let chat vote").first.click()
                app.wait_for_selector(".tw-last", timeout=30000)
                app.wait_for_selector(".tw-opts li", state="detached", timeout=30000)
                app.wait_for_selector(".tw-left", timeout=60000)
                app.wait_for_timeout(2600)
                app.mouse.move(5, 1290)
                shot(app, "twitch-page-" + a.maker)
            edge.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
