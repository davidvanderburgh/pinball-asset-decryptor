"""PAD-2429 proof shots: Compare projects on the makers besides Stern.

    python scripts/shot_pad2429.py <repo to run> <out dir> <maker key> <project A> <project B> --prefix before|after
        [--name totan] [--merge] [--tabs "Pictures,Audio"]

Serves <repo> on scratch settings with COPIES of two extracted projects of one game, opens Compare projects and shoots
one list of each kind the window has.  A version that refuses the project is shot with its message instead.  --merge
ticks every row and merges them into project A, and shoots the message.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot  # noqa: E402
from shot_pr101 import LAUNCHER  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo, out, maker = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    here, there = (os.path.abspath(a) for a in sys.argv[4:6])
    prefix, name = _arg("--prefix", "after"), _arg("--name", maker)
    tabs = _arg("--tabs", "Pictures,Text,Videos,Audio,Service menu,Modes").split(",")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2429-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "compare_projects": {"there": there},
                   "manufacturers": {maker: {"extract_output": here, "write_assets": here}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright

    def shoot(page, what):
        page.screenshot(path=os.path.join(out, "%s_compare_%s_%s.png" % (prefix, name, what)))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.set_default_timeout(15000)
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            time.sleep(3)
            page.locator('[aria-label="Project menu"]').first.click()
            page.get_by_text("Compare projects…").first.click()
            win = page.locator(".sx-compare").first
            try:
                win.wait_for(timeout=30000)
            except Exception:                            # noqa: BLE001 - this version refuses the project
                shoot(page, "refused")
                print("refused:", page.locator("body").inner_text()[-400:], flush=True)
                return
            time.sleep(2)
            shoot(page, "window")
            for box in win.locator(".sxc-kinds input[type=checkbox]").all():
                if box.is_enabled() and not box.is_checked():
                    box.click(force=True)
            win.get_by_role("button", name="Compare", exact=True).click()
            win.locator(".sxc-bar").first.wait_for(timeout=300000)
            time.sleep(2)
            print(win.inner_text()[:1500], flush=True)
            for label in tabs:
                tab = win.locator(".seg").get_by_text(label).first
                if tab.count():
                    tab.click()
                    time.sleep(1)
                    row = win.locator("tbody tr").first
                    if row.count():
                        row.click()
                    time.sleep(2)
                elif label != tabs[0]:
                    continue
                shoot(page, label.lower().replace(" ", "_"))
            if "--merge" in sys.argv:
                for tab in win.locator(".seg").first.locator("button").all():
                    tab.click()
                    time.sleep(1)
                    print(tab.inner_text(), "|", win.locator(".sxc-bar").first.inner_text().replace("\n", " "), "|", win.locator("tbody tr").count(), flush=True)
                    tick = win.locator(".sxc-bar input[type=checkbox]").first
                    if tick.count() and tick.is_enabled():
                        tick.click(force=True)
                    time.sleep(1)
                win.get_by_role("button", name="into (A)").first.click()
                time.sleep(2)
                shoot(page, "merge_asked")
                page.get_by_role("button", name="Yes", exact=True).last.click()
                time.sleep(6)
                shoot(page, "merged")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
