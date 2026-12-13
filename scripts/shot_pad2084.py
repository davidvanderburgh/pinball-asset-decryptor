"""PR #88 (PAD-2084) before/after shots of the top bar: My machines by the project with its "1 on" count, the tint
in both themes, the one-time hint, and a narrow window.

    python scripts/shot_pad2084.py <repo to serve> <out dir> <prefix>

Serves <repo> (a main export for "before", the worktree for "after") on a COPY of the real settings (webui_shot),
with the saved machines marked as answering (PAD_SHOT_ONLINE), and opens then closes My machines so the bar has
looked once this session."""
import json
import os
import sys
import tempfile
import time

repo, out, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(repo, "scripts"))
if os.environ.get("PAD_PWLIB"):
    sys.path.insert(0, os.environ["PAD_PWLIB"])
import webui_shot as W  # noqa: E402

W.REPO = repo
settings = os.path.join(os.environ["APPDATA"], "pinball_decryptor", "settings.json")
with open(settings, encoding="utf-8") as f:
    online = ",".join(m["address"] for m in json.load(f).get("machines", []) if m.get("address"))
proc, url = W.start_server(settings, tempfile.mkdtemp(prefix="pad2084-"), extra_env={"PAD_SHOT_ONLINE": online})
from playwright.sync_api import sync_playwright  # noqa: E402

os.makedirs(out, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")

    def page_for(width, hint):
        page = browser.new_page(viewport={"width": width, "height": 900})
        seed = "localStorage.setItem('pad.log.open', '0');"
        if not hint:
            seed += "localStorage.setItem('pad.hint.mymachines', '1');"
        page.add_init_script("try { %s } catch (e) {}" % seed)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        return page

    def shoot(page, name):
        time.sleep(2)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print("shot", name, flush=True)

    page = page_for(1440, False)
    W.api(url, "shellx.machines_open")
    time.sleep(4)
    W.api(url, "shellx.machines_close")
    for theme in ("dark", "light"):
        W.api(url, "ui.set_theme", theme)
        shoot(page, "topbar_" + theme)
    W.api(url, "ui.set_theme", "dark")
    page.close()
    shoot(page_for(1440, True), "hint")
    shoot(page_for(1000, False), "narrow")
    browser.close()
W.stop_all()
