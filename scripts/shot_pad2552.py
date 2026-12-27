"""PAD-2552: the Phone alerts card on the Network tab's Phone page, on scratch settings.

    python scripts/shot_pad2552.py <out-dir> <prefix> [--repo DIR]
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
    scratch = tempfile.mkdtemp(prefix="pad2552_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2552_host.py")],
                                        extra_env={"PAD2552": json.dumps({"repo": a.repo}), "PAD_NO_NOTICES": "",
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
            if app.locator(".goto-net-alerts").count():
                app.locator(".goto-net-alerts label", has_text="Turn on phone alerts").click()
                app.wait_for_selector(".goto-net-alerts .net-qr")
                box = app.locator(".goto-net-alerts input[type=text]").first
                box.fill("DAV, David")
                box.press("Enter")
                app.locator(".goto-net-alerts button", has_text="Send a test").click()
                app.wait_for_timeout(1500)
                app.mouse.move(5, 1490)
                app.locator(".goto-net-alerts").scroll_into_view_if_needed()
                shot(app, "phone_alerts_on")
            edge.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
