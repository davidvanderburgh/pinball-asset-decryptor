"""PAD-2555: the Network tab's Twitch chat page, on scratch settings and with a stand-in for Twitch.

    python scripts/shot_pad2555.py <out-dir> <prefix> [--repo DIR]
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    webui_shot.REPO = a.repo
    scratch = tempfile.mkdtemp(prefix="pad2555_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2555_host.py")],
                                        extra_env={"PAD2555": json.dumps({"repo": a.repo}), "PAD_NO_NOTICES": "",
                                                   "PYTHONPATH": site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    shot = lambda page, what: page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, what)))  # noqa: E731
    try:
        ask = lambda m, *args: webui_shot.api(url, m, *args)                                            # noqa: E731
        with sync_playwright() as p:
            edge = p.chromium.launch(channel="msedge")
            app = edge.new_page(viewport={"width": 1280, "height": 1500})
            app.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            app.goto(url)
            app.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", "stern")
            ask("ui.select_tab", "network")
            ask("network.open_sub", "phone")
            app.wait_for_selector(".goto-net-phone")
            app.wait_for_timeout(800)
            shot(app, "phone_page")
            if app.get_by_text("Twitch chat").count():
                ask("network.open_sub", "twitch")
                app.wait_for_selector(".goto-net-twitch")
                app.wait_for_timeout(500)
                shot(app, "twitch_first")
                box = app.locator(".goto-net-twitch input[type=text]").first
                box.fill("https://www.twitch.tv/yourchannel")
                box.press("Enter")
                app.locator(".goto-net-twitch label", has_text="Let chat vote").first.click()
                app.wait_for_selector(".tw-last", timeout=30000)
                app.wait_for_selector(".tw-opts li", state="detached", timeout=30000)
                app.wait_for_selector(".tw-left", timeout=60000)
                app.wait_for_timeout(2600)
                app.mouse.move(5, 1490)
                shot(app, "twitch_voting")
                app.set_viewport_size({"width": 760, "height": 1500})
                app.wait_for_timeout(700)
                app.screenshot(path=os.path.join(scratch, "..", "pad2555_narrow.png"))
            edge.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
