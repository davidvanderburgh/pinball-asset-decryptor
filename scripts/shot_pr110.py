"""PR #110 (PAD-2416) proof shots: Compare projects with text, videos, sounds, options and modes, and packs.

    python scripts/shot_pr110.py <repo to run> <out dir> <project A> <project B> --prefix before|after

Serves <repo> on scratch settings with COPIES of two extracted projects of one Spike 2 game (its caches are rewritten),
compares them and shoots the window: one list of each kind the window has. Nothing is merged, built or sent.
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


def main():
    repo, out, here, there = (os.path.abspath(a) for a in sys.argv[1:5])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pr110-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "compare_projects": {"there": there},
                   "manufacturers": {"stern": {"extract_output": here, "write_assets": here}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.set_default_timeout(15000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.set_era", "spike2")
            time.sleep(2)
            page.locator('[aria-label="Project menu"]').first.click()
            page.get_by_text("Compare projects…").first.click()
            win = page.locator(".sx-compare").first
            win.wait_for(timeout=30000)
            time.sleep(2)
            for box in win.locator(".sxc-kinds input[type=checkbox]").all():
                if box.is_enabled() and not box.is_checked():
                    box.click(force=True)
            win.get_by_role("button", name="Compare", exact=True).click()
            win.locator(".sxc-bar").first.wait_for(timeout=120000)
            time.sleep(2)
            print(win.inner_text()[:1500], flush=True)
            for label, name in (("Pictures", "pictures"), ("Videos", "videos"), ("Audio", "audio"),
                                ("Service menu", "service_menu"), ("Modes", "modes")):
                tab = win.locator(".seg").get_by_text(label).first
                if tab.count():
                    tab.click()
                    time.sleep(1)
                    row = win.locator("tbody tr").first
                    if row.count():
                        row.click()
                    time.sleep(2)
                elif name != "pictures":
                    continue
                page.screenshot(path=os.path.join(out, "%s_compare_%s.png" % (prefix, name)))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
