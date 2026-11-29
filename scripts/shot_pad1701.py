"""PAD-1701 proof shots: Stern's prerequisites on a PC with no Chromaprint.

    python scripts/shot_pad1701.py <out_dir> <before|after>

The server runs from THIS tree against a scratch settings folder.  The one
machine fact faked is that no fpcalc and no FFmpeg with the Chromaprint muxer
exist (``musicid.find_fingerprint_backend`` returns None where the tree has
it; trees before PR #59 have no such check, so nothing changes there).

Writes <prefix>_prereqs.png: Stern's Extract page after the check, with the
Music fingerprinting chip hovered when there is one.
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.core import musicid
if hasattr(musicid, "find_fingerprint_backend"):
    musicid.find_fingerprint_backend = lambda: None
from pinball_decryptor.webui import host
sys.exit(host.main(sys.argv[1:]))
'''


def _shot(url, out):
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(3)
        chip = page.locator(".sx-prereq-chips .chip", has_text="Music")
        print("music chips:", chip.count(), flush=True)
        if chip.count():
            chip.first.hover()
            time.sleep(1.5)
        page.screenshot(path=out)
        browser.close()
    print("shot", out, os.path.getsize(out), flush=True)


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1701-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    hostpy = os.path.join(scratch, "host.py")
    with open(hostpy, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_PREREQS": ""}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, hostpy], extra_env=env)
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "extract")
        time.sleep(10)
        _shot(url, os.path.join(out_dir, prefix + "_prereqs.png"))
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
