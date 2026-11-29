"""PAD-1677 proof shots: the Video modes editor's machine list (Pack for the machine), the same document on main and
on this branch.

    python scripts/shot_pad1677.py <repo> <out.png> <mode folder> [--machine KEY]

Serves <repo> headless on a scratch Stern project holding <mode folder> (Night Harbour, the plan's worked example with
its original placeholder art), opens the Video modes tab on it, picks the machine (when given and offered), checks the
cost, and shoots the Pack card.
"""
import json
import os
import shutil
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
    repo, out, src = (os.path.abspath(a) for a in sys.argv[1:4])
    machine = sys.argv[sys.argv.index("--machine") + 1] if "--machine" in sys.argv else ""
    scratch = tempfile.mkdtemp(prefix="pad1677shot-")
    project = os.path.join(scratch, "VM Extract")
    slug = os.path.basename(src)
    shutil.copytree(src, os.path.join(project, "modes", slug),
                    ignore=shutil.ignore_patterns("machine", "assets.json", slug + ".c", "bof"))
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            pg = b.new_page(viewport={"width": 1500, "height": 1000})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            t0 = time.time()
            while time.time() - t0 < 60 and not (webui_shot.state(url).get("vmodes") or {}).get("modes"):
                time.sleep(0.5)
            webui_shot.api(url, "vmodes.select", slug)
            time.sleep(2)
            keys = [m["key"] for m in (webui_shot.state(url).get("vmodes") or {}).get("machines", [])]
            print("machines offered:", keys)
            if machine and machine in keys:
                webui_shot.api(url, "vmodes.set_machine", machine)
            webui_shot.api(url, "vmodes.pack", False)
            t0 = time.time()
            while time.time() - t0 < 120 and not (webui_shot.state(url).get("vmodes") or {}).get("report"):
                time.sleep(0.5)
            time.sleep(1.5)
            card = pg.locator(".vm-pack").first
            card.scroll_into_view_if_needed()
            time.sleep(0.8)
            card.screenshot(path=out)
            print("shot", out)
            b.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
