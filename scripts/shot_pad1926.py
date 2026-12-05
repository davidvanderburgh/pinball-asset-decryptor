r"""PR #72 (PAD-1926) proof shots: the "PAD is using a lot of disk space" warning.

    python scripts/shot_pad1926.py <app tree> <out_dir> <prefix>

<app tree> is a checkout or a `git archive` export (main for "before", the ticket branch for "after").  The machine
is shot_pad1753_disk.py's stand-in (nothing runs in WSL), with PAD's disk files at 172 GB and 3.6 GB in Windows temp,
so the app counts 176 GB: past the 150 GB step, the next at 200 GB.  The warning's state is a scratch file.

Writes <prefix>disk_warning.png (the app a few seconds after start: the warning, or nothing before it existed),
<prefix>disk_space.png (Manage disk space as it opens) and <prefix>settings_menu.png (the gear menu, with the
"Disk space warning" submenu open where there is one).  Prints PASS/FAIL checks for the warning, its buttons, the
step box and the German text.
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

STUB = r'''
disk_giveback.disks = lambda: [
    {"name": "PAD-Runtime", "vhdx": r"C:\x\ext4.vhdx", "mount": "/", "distro": True, "size": 120 * GB},
    {"name": "rigs' data disk", "vhdx": r"C:\x\paddata.vhdx", "mount": "/mnt/wsl/paddata", "kind": "data",
     "size": 52 * GB}]
'''
MARK = "from pinball_decryptor.webui import host\n"


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-1926", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    launcher = os.path.join(scratch, "launch1926.py")
    assert base.LAUNCHER.count(MARK) == 1
    with open(launcher, "w", encoding="utf-8") as f:
        f.write((base.LAUNCHER % {"tree": tree, "temp": temp}).replace(MARK, STUB + MARK))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    warn_state = os.path.join(scratch, "disk_warning.json")
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SPACE_STATE": os.path.join(scratch, "keeper.json"),
           "PAD_DISK_WARNING_STATE": warn_state}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    print("tree", tree)
    checks = []

    def check(name, ok, got=""):
        checks.append(bool(ok))
        print("PASS" if ok else "FAIL", name, got)

    def saved():
        try:
            with open(warn_state, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def shot(page, name):
        path = os.path.join(out_dir, prefix + name + ".png")
        page.screenshot(path=path)
        print("shot", path)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 820})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            warn = page.locator(".modal", has_text="of this PC's disk space")
            for _ in range(30):
                if warn.count():
                    break
                time.sleep(0.5)
            time.sleep(1.0)
            shot(page, "disk_warning")
            has_warning = bool(warn.count())
            print("warning shown:", has_warning)
            if has_warning:
                text = warn.inner_text()
                check("the warning says how much PAD uses", "PAD is using 176 GiB of this PC's disk space." in text,
                      text.replace("\n", " | ")[:160])
                check("and that the next one comes at 200 GB", "200 GiB" in text)
                warn.locator("button", has_text="Manage disk space").click()
                time.sleep(1.0)
                check("Manage disk space… opens the window", page.locator(".modal.sx-disk").count() == 1)
                check("answering counts as seen (150 GB)", saved().get("dismissed") == 150, str(saved()))
            else:
                webui_shot.api(url, "ui.settings_action", "disk_space")
            for _ in range(60):
                d = (webui_shot.state(url).get("shellx") or {}).get("disk") or {}
                if d and not d.get("busy") and d.get("status"):
                    break
                time.sleep(0.5)
            time.sleep(1.5)
            shot(page, "disk_space")
            row = page.locator(".sx-warn")
            if row.count():
                box = row.locator("input[type=text], input:not([type])").first
                check("the step box shows 50", box.input_value() == "50", box.input_value())
                box.fill("50x")
                time.sleep(0.3)
                check("50x shows the box as wrong", row.locator(".field.bad").count() == 1)
                page.keyboard.press("Tab")
                time.sleep(1.0)
                check("50x is refused: 50 is kept", "step" not in saved() and box.input_value() == "50",
                      "%r shown, %r" % (box.input_value(), saved()))
                box.fill("1000")
                check("the box takes 3 digits at most", box.input_value() == "100", box.input_value())
                box.fill("0")
                page.keyboard.press("Tab")
                time.sleep(1.0)
                check("0 is refused", "step" not in saved() and box.input_value() == "50", box.input_value())
                box.fill("20")
                page.keyboard.press("Tab")
                time.sleep(1.0)
                check("20 is saved, its warnings from scratch",
                      saved().get("step") == 20 and "dismissed" not in saved(), str(saved()))
                row.locator("input[type=checkbox]").click()
                time.sleep(1.0)
                check("the tick box turns the warning off", saved().get("on") is False and box.is_disabled(),
                      str(saved()))
                row.locator("input[type=checkbox]").click()
                box.fill("50")
                page.keyboard.press("Tab")
                time.sleep(1.0)
                check("and back on, at 50", saved().get("on") is True and saved().get("step") == 50, str(saved()))
            page.locator(".modal.sx-disk button", has_text="Close").last.click()
            time.sleep(1.5)
            again = page.locator(".modal", has_text="of this PC's disk space").count()
            if has_warning:
                # the step was changed above, so the window's close (a new badge check) warns again at 150 GB
                check("a new step warns again from scratch on the next check", again == 1)
                if again:
                    page.locator(".modal", has_text="of this PC's disk space").locator(
                        "button", has_text="Dismiss").click()
                    time.sleep(1.0)
                    check("Dismiss keeps the next for 200 GB", saved().get("dismissed") == 150, str(saved()))
            page.locator('button[aria-label="Settings"], button[title="Settings"]').first.click()
            time.sleep(0.8)
            sub = page.locator(".menu .mi", has_text="Disk space warning")
            if sub.count():
                sub.first.hover()
                time.sleep(0.8)
                menu = page.locator(".menu").last.inner_text()
                check("the gear submenu has the switch and the step",
                      "Warn when PAD uses a lot of disk space" in menu and "Warn every 50 GiB" in menu, menu)
            shot(page, "settings_menu")
            page.keyboard.press("Escape")
            time.sleep(0.5)
            if row.count() or has_warning:
                page.evaluate("import('/static/js/core/i18n.js').then((m) => m.setLanguage('de'))")
                time.sleep(1.5)
                webui_shot.api(url, "ui.settings_action", "disk_space")
                time.sleep(2.5)
                text = page.locator(".sx-warn").inner_text()
                check("the row reads in German", "Warnen, wenn PAD viel Speicherplatz belegt" in text, text)
                page.screenshot(path=os.path.join(scratch, "german.png"))
            print("CHECKS %d/%d" % (sum(checks), len(checks)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
