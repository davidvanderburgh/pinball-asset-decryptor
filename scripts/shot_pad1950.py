r"""PAD-1950 proof shots: the TMNT row on the Visual Pinball tab asks a copy
patched before the pizza disc's magnet to be patched again.

    python scripts/shot_pad1950.py <emu dir> <scripts.vbs> <out.png>

<emu dir> is the tools\spike2_emu to read the maps from (a `git archive` of
main for "before", the worktree's for "after"). The tables folder is a
scratch one holding a stand-in TMNT (PAD) table and <scripts.vbs> as the
script patched beside it. Only the app's server gets the scratch home, so
the user's own ~/.pad-vpx.json is never touched.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

NAME = "Teenage Mutant Ninja Turtles (Stern-Data East mash-up) v2.86d (PAD)"


def main():
    emu, script, out = (os.path.abspath(a) for a in sys.argv[1:4])
    scratch = os.path.join(r"C:\tmp\PAD-1950", "shot_" + os.path.splitext(os.path.basename(out))[0])
    shutil.rmtree(scratch, ignore_errors=True)
    home, tables = os.path.join(scratch, "home"), os.path.join(scratch, "tables")
    os.makedirs(home)
    os.makedirs(tables)
    try:
        with open(os.path.expanduser("~/.pad-vpx.json"), encoding="utf-8") as f:
            kit = json.load(f)
    except (OSError, ValueError):
        kit = {}
    kit["tables"] = tables
    with open(os.path.join(home, ".pad-vpx.json"), "w", encoding="utf-8") as f:
        json.dump(kit, f)
    with open(os.path.join(tables, NAME + ".vpx"), "wb") as f:
        f.write(b"stand-in")
    shutil.copyfile(script, os.path.join(tables, NAME + ".script.vbs"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "getting_started_at_launch": False}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "USERPROFILE": home, "HOME": home,
           "PAD_EMU_DIR": emu, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": ""}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "vpx")
            row = page.locator("div.vpx-table", has_text="Teenage Mutant Ninja Turtles")
            for _ in range(60):
                if row.count():
                    break
                time.sleep(0.5)
            time.sleep(25)            # the first draw is the cached table list
            row.first.evaluate("e => e.scrollIntoView({block: 'center'})")
            time.sleep(1)
            text = row.first.inner_text()
            print("row:", " | ".join(text.split("\n")))
            page.screenshot(path=out)
            print("shot", out)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
