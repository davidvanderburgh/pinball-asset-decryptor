r"""PAD-1756 proof shots: Settings > Manage disk space in German, every tab, and what is still English.

    python scripts/shot_pad1756_german.py <app tree> <out_dir> <prefix>

<app tree> is a checkout or a `git archive` export (main for "before", the ticket branch for "after").  WSL is
stood in as scripts/shot_pad1753_disk.py does (David's numbers), plus a clean-up and a give-back on record so
the window's summary line shows both, and the app's disk table (work disk, card store) so its labels show.

Writes <prefix>disk_de_wsl.png, <prefix>disk_de_clean.png, <prefix>disk_de_cards.png and <prefix>disk_de_move.png
(the Move to another drive window), and prints every string the window shows that the German catalog lacks
(core/i18n.js untranslated()), tab by tab: "LEFT <tab> <text>", then "LEFTOVERS <n>".
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1753_disk as base  # noqa: E402

def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-1756", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    launcher = os.path.join(scratch, "launch1756.py")
    src = base.LAUNCHER % {"tree": tree, "temp": temp}
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(src)
    now = time.time()
    GB = 1024 ** 3
    keeper = os.path.join(scratch, "keeper.json")
    with open(keeper, "w", encoding="utf-8") as f:
        json.dump({"checked": now - 2 * 3600, "freed_total": 31 * GB,
                   "last": {"at": now - 2 * 3600, "count": 3, "freed": 4 * GB},
                   "giveback": {"at": now - 3 * 3600, "freed": 23 * GB, "disks": []},
                   "giveback_checked": now - 3 * 3600, "giveback_total": 48 * GB}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "ui_language": "de"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0", "PAD_SPACE_STATE": keeper}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    print("tree", tree)
    left_all = []

    def shot(page, name):
        path = os.path.join(out_dir, prefix + name + ".png")
        page.screenshot(path=path)
        print("shot", path)

    def leftovers(page, where, sel=".modal"):
        left = page.evaluate("(sel) => import('/static/js/core/i18n.js').then((m) =>"
                             " [...document.querySelectorAll(sel)].flatMap((e) => m.untranslated(e)))", sel)
        for s in sorted(set(left)):
            print("LEFT", where, repr(s))
            left_all.append((where, s))

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 820})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.evaluate("import('/static/js/core/i18n.js').then((m) => m.setLanguage('de'))")
            time.sleep(1)
            webui_shot.api(url, "ui.settings_action", "disk_space")
            for _ in range(60):
                d = (webui_shot.state(url).get("shellx") or {}).get("disk") or {}
                if d and not d.get("busy") and d.get("status"):
                    break
                time.sleep(0.5)
            time.sleep(2)
            for tab in ("wsl", "clean", "cards"):
                page.locator("#sx-disk-tab-" + tab).click()
                time.sleep(1.0)
                shot(page, "disk_de_" + tab)
                leftovers(page, tab, ".modal.sx-disk")
            page.locator("#sx-disk-tab-wsl").click()
            time.sleep(0.5)
            import re
            btn = page.locator(".modal.sx-disk button", has_text=re.compile("(another drive|anderes Laufwerk)"))
            print("move buttons", btn.count(), [b.strip() for b in btn.all_inner_texts()])
            if btn.count():
                btn.last.click()
                time.sleep(2.0)
                shot(page, "disk_de_move")
                leftovers(page, "move", ".modal:not(.sx-disk)")
            print("LEFTOVERS %d" % len(left_all))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
