"""PAD-2173 proof shots: the Network tab as a Mac user sees it, and letting a second computer in.

    python scripts/shot_pad2173.py <out-dir> <prefix>

PAD_SHOT_PROJECT names another project than the saved one.

writes <out-dir>/<prefix>_score_feed.png (the Score feed box, ticked with an address, on a Mac: the server's
``mode_write``'s host checks answer as they do on macOS) and <prefix>_remote_keys.png (the Remote access panel
with its Advanced box open).  Uses a COPY of David's saved settings (Stern, his Spike 2 card and project); the
project's staged-changes file, which ticking the Score feed writes, is put back byte for byte afterwards.
"""

import json
import os
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.plugins.stern import mode_write as MW
# this run stands in for a Mac: each host check answers as it does on macOS (main has host_refusal only)
for _n in ('host_refusal', 'spike3_host_refusal'):
    if hasattr(MW, _n):
        setattr(MW, _n, (lambda f: lambda platform=None: f('darwin'))(getattr(MW, _n)))
from pinball_decryptor.webui import host
sys.exit(host.main(sys.argv[1:]))
'''


def _project():
    if os.environ.get("PAD_SHOT_PROJECT"):                 # another project than the saved one
        return os.environ["PAD_SHOT_PROJECT"]
    with open(os.path.join(os.environ["APPDATA"], "pinball_decryptor", "settings.json"), encoding="utf-8") as f:
        s = json.load(f)
    return (s.get("manufacturers", {}).get("stern", {}) or {}).get("extract_output") or ""


def main():
    out_dir, name = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2173-")
    hostpy = os.path.join(scratch, "host.py")
    with open(hostpy, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO})
    staged = os.path.join(_project(), ".staged_changes.json")
    kept = open(staged, "rb").read() if os.path.isfile(staged) else None
    settings = os.path.join(os.environ["APPDATA"], "pinball_decryptor", "settings.json")
    if os.environ.get("PAD_SHOT_PROJECT"):                 # a copy of the settings, pointed at that project
        with open(settings, encoding="utf-8") as f:
            s = json.load(f)
        s.setdefault("manufacturers", {}).setdefault("stern", {}).update(extract_output=_project(), write_assets=_project(), write_output=os.path.join(_project(), "build"))
        settings = os.path.join(scratch, "settings_in.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump(s, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, hostpy],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "network")
        time.sleep(6)
        print(webui_shot.api(url, "modes.set_score_feed", True, "http://192.168.1.50:8080/scores"), flush=True)
        time.sleep(2)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 2400})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            feed = page.locator(".net-opt", has_text="Your server's address").first
            feed.scroll_into_view_if_needed()
            out = os.path.join(out_dir, "%s_score_feed.png" % name)
            feed.screenshot(path=out)
            print("shot", out, flush=True)
            panel = page.locator(".net-sub", has_text="Keep remote access on").first
            panel.locator("button.net-contract-hd", has_text="Advanced").first.click()
            time.sleep(1)
            panel.scroll_into_view_if_needed()
            out = os.path.join(out_dir, "%s_remote_keys.png" % name)
            panel.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()
        if kept is None:
            if os.path.isfile(staged):
                os.remove(staged)
        else:
            with open(staged, "wb") as f:
                f.write(kept)


if __name__ == "__main__":
    main()
