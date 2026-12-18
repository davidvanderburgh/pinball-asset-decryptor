"""PAD-2203 proof shots: the Replace Video tab on a Scooby-Doo (Unity) project.

    python scripts/shot_pad2203.py <repo> <out_png> <project> [search]

<repo> is the tree to serve (the ticket branch, or a ``git archive`` of main
for the "before" shot); <project> an extracted Scooby-Doo project.  The tab is
searched for [search] (default "attract"): the old code lists none of the
game's own clips, the new one lists them as slots.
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

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out, project = (os.path.abspath(a) for a in sys.argv[1:4])
    search = sys.argv[4] if len(sys.argv) > 4 else "attract"
    scratch = tempfile.mkdtemp(prefix="pad2203-")
    launcher = os.path.join(scratch, "launch2203.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky",
                   "manufacturers": {"spooky": {"extract_output": project,
                                                "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true",
                                   timeout=60000)
            try:
                page.get_by_role("button", name="Got it").click(timeout=3000)
            except Exception:                           # noqa: BLE001
                pass
            webui_shot.api(url, "ui.select_tab", "video")
            st = {}
            for _ in range(120):
                st = (webui_shot.state(url) or {}).get("video") or {}
                if not st.get("scanning") and (st.get("rows")
                                               or st.get("empty")):
                    break
                time.sleep(1)
            webui_shot.api(url, "ui.set", "video", "search", search)
            time.sleep(4)
            st = (webui_shot.state(url) or {}).get("video") or {}
            print("rows", len(st.get("rows") or []),
                  "view", len(st.get("view") or []),
                  "empty", st.get("empty"))
            page.screenshot(path=out)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
