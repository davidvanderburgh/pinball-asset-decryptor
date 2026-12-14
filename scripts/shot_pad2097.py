r"""PAD-2097 proof shots: the Visual Pinball tab with a player's own map in
~/.pad-vpx/maps (a copy of the kit's Rush map, so it replaces the app's).

    python scripts/shot_pad2097.py <emu dir> <out dir> <prefix> [--help]

<emu dir> is the tools\spike2_emu to run (a `git archive` of main for
"before", the worktree's for "after"). Writes <prefix>_authors.png (the "For
table authors" card) and <prefix>_tables.png (the head of the Tables card);
with --help the authors shot has the "Make your own mapping" panel open.
Only the app's server gets the scratch home, so the user's own
~/.pad-vpx.json and maps folder are never touched.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def shoot_box(page, sel, path, max_h=720):
    el = page.locator(sel).first
    el.evaluate("e => e.scrollIntoView({block: 'start'})")
    time.sleep(0.5)
    box = el.bounding_box()
    sy = page.evaluate("window.scrollY")
    page.screenshot(path=path, full_page=True,
                    clip={"x": box["x"], "y": box["y"] + sy, "width": box["width"],
                          "height": min(box["height"], max_h)})
    print("shot", path)


def main():
    emu, outdir, prefix = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3])
    want_help = "--help" in sys.argv
    scratch = os.path.join(r"C:\tmp\PAD-2097", "shot_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    home = os.path.join(scratch, "home")
    maps = os.path.join(home, ".pad-vpx", "maps")
    os.makedirs(maps)
    shutil.copy(os.path.join(emu, "vpx", "rush_le.shadow.json"), maps)
    try:
        with open(os.path.expanduser("~/.pad-vpx.json"), encoding="utf-8") as f:
            kit = json.load(f)
    except (OSError, ValueError):
        kit = {}
    with open(os.path.join(home, ".pad-vpx.json"), "w", encoding="utf-8") as f:
        json.dump(kit, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "getting_started_at_launch": False}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "USERPROFILE": home, "HOME": home,
           "APPDATA": os.environ.get("APPDATA", ""),
           "PAD_EMU_DIR": emu, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": ""}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1700})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "vpx")
            page.wait_for_selector(".vpx-tables .vpx-list", timeout=90000)
            time.sleep(8)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if not got.count():
                    break
                got.first.click()
                time.sleep(0.5)
            if want_help:
                page.get_by_role("button", name="Make your own mapping").first.click()
                time.sleep(1)
            shoot_box(page, ".vpx-authors", os.path.join(outdir, prefix + "_authors.png"), 1100 if want_help else 720)
            shoot_box(page, ".vpx-tables", os.path.join(outdir, prefix + "_tables.png"))
            rush = page.locator(".vpx-table", has_text="Rush LE").first
            if rush.count():
                rush.evaluate("e => e.scrollIntoView({block: 'center'})")
                time.sleep(0.5)
                b = rush.bounding_box()
                sy = page.evaluate("window.scrollY")
                page.screenshot(path=os.path.join(outdir, prefix + "_rush.png"), full_page=True,
                                clip={"x": b["x"], "y": b["y"] + sy - 60, "width": b["width"], "height": b["height"] + 120})
                print("rush row:", " | ".join(rush.inner_text().split("\n"))[:300])
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
