r"""PAD-2082 proof shots: Settings > Manage disk space, the Spike 2 card disk tab.

    python scripts/shot_pad2082_store.py <app tree> <cache-list file> <out png> [<out png of a group opened>]

<app tree> is a checkout or a `git archive` export (main for "before", the ticket branch for "after").
<cache-list file> is the real `cardmount.sh --cache-list` output of David's card store, taken with that tree's
own cardmount.sh, so each tree's own parser reads what its own rig says.  Everything else in the window is the
PAD-1753 shot's stand-in (scripts/shot_pad1753_disk.py).  Nothing runs in WSL.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad1753_disk  # noqa: E402
import webui_shot  # noqa: E402

REPLAY = r'''
from pinball_decryptor.webui import emulate_core as _ec
class _Out:
    stdout = open(%(listing)r, "rb").read()
emu_cache._emu_rig = lambda: ((lambda *a: ["cardmount.sh"] + list(a[1:])), _ec.parse_cache_list)
_real_run = emu_cache.subprocess.run
emu_cache.subprocess.run = lambda argv, *a, **k: (_Out() if list(argv)[:2] == ["cardmount.sh", "--cache-list"]
                                                  else _real_run(argv, *a, **k))
'''


def launcher_text():
    src = shot_pad1753_disk.LAUNCHER
    a = src.index("emu_cache.scan_emu_cache = lambda: (")
    b = src.index("from pinball_decryptor.webui import host")
    return src[:a] + REPLAY + src[b:]


def main():
    tree, listing, out = (os.path.abspath(x) for x in sys.argv[1:4])
    out_open = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else None
    scratch = os.path.join(r"C:\tmp\PAD-2082", "shot_" + os.path.splitext(os.path.basename(out))[0])
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    launcher = os.path.join(scratch, "launch2082.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(launcher_text() % {"tree": tree, "temp": temp, "listing": listing})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SPACE_STATE": os.path.join(scratch, "keeper.json")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1)
            webui_shot.api(url, "ui.settings_action", "disk_space")
            for _ in range(60):
                d = (webui_shot.state(url).get("shellx") or {}).get("disk") or {}
                if d and not d.get("busy") and d.get("status"):
                    break
                time.sleep(0.5)
            time.sleep(1.5)
            tile = page.locator(".sx-tab.sx-meter", has_text="card disk").first
            print("tile:", " | ".join(tile.inner_text().split("\n")))
            tile.click()
            time.sleep(1)
            groups = [t.strip().replace("\n", " ") for t in page.locator(".sx-tree-row.lv1").all_inner_texts()]
            print("groups:", groups)
            page.screenshot(path=out)
            print("shot", out)
            if out_open:
                g = page.locator(".sx-tree-row.lv1", has_text="Spike 3 on the card store")
                (g if g.count() else page.locator(".sx-tree-row.lv1")).first.click()
                time.sleep(1)
                held = page.locator(".sx-tree-row.lv2", has_text="only copy")
                if held.count():
                    held.first.scroll_into_view_if_needed()
                    print("held row:", held.first.inner_text().replace("\n", " "),
                          "ticks:", held.first.locator("input[type=checkbox]").is_disabled() and "disabled")
                rows = page.locator(".sx-tree-row.lv2").all_inner_texts()
                print("rows:", len(rows), rows[:3])
                page.screenshot(path=out_open)
                print("shot", out_open)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
