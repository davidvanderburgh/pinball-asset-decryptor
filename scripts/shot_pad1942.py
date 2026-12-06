"""PAD-1942 proof shots: working with no project.

no_project    - Stern Spike 2, no project open, on a tab that keeps its changes in
                a project (Service menu): is it locked, and what does it offer?
project_menu  - a project open, the Project menu dropped down: can it be closed?
closed        - (after only) the menu's Close project picked: back to no project,
                and the Emulate tab is open for scratch work.

    python scripts/shot_pad1942.py --out DIR
"""
import argparse
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot as W  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tab", default="svcmenu")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1942-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "show_getting_started": False}, f)
    project = os.path.join(scratch, "my-project")
    os.makedirs(project)
    proc, url = W.start_server(settings, scratch, extra_env={
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    report = {"errors": [], "notes": []}
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda e: report["errors"].append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            W.api(url, "shellx.getting_started_close")
            W.api(url, "ui.pick_manufacturer", "stern")
            if W.state(url)["shell"]["mfr"].get("era") != "spike2":
                W.api(url, "ui.set_era", "spike2")
            W.api(url, "ui.set", "extract", "output", "")

            def shoot(name):
                time.sleep(1.5)
                page.screenshot(path=os.path.join(args.out, name + ".png"))
                print("shot", name, flush=True)

            tabs = W.state(url)["shell"]["tabs"]
            report["notes"].append({t["ns"]: t.get("needs") for t in tabs if t["visible"]})
            W.api(url, "ui.select_tab", args.tab)
            shoot("no_project")
            W.api(url, "ui.set", "extract", "output", project)
            time.sleep(1.0)
            page.click("[aria-label='Project menu']")
            shoot("project_menu")
            item = page.locator("text=Close project")
            if item.count():
                item.first.click()
                time.sleep(1.0)
                st = W.state(url)["shell"]
                report["notes"].append({"after_close_project": st.get("project")})
                W.api(url, "ui.select_tab", "emulate")
                shoot("closed")
            else:
                page.keyboard.press("Escape")
                report["notes"].append("no Close project entry")
            browser.close()
    finally:
        proc.terminate()
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
