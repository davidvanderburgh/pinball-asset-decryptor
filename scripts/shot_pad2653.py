r"""PAD-2653 proof shots: Search by content and "Find sounds like this one" on Replace Audio.

    python scripts/shot_pad2653.py <app tree> <project> <out_dir> <prefix>

Serves <app tree> on scratch settings and opens <project> (a copy: its index is written there).  PAD_PAYLOAD_DIR may
name a folder that has the sound model already.  A tree without the feature shows the same steps without it.
"""
import atexit
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, project, out, prefix = (*map(os.path.abspath, sys.argv[1:4]), sys.argv[4])
    scratch = tempfile.mkdtemp(prefix="PAD-2653-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": "dark", "auto_backup": False,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    atexit.register(webui_shot.stop_all)
    from playwright.sync_api import sync_playwright

    def audio():
        return webui_shot.state(url).get("audio") or {}

    def wait(cond, most=60):
        end = time.time() + most
        while time.time() < end and not cond(audio()):
            time.sleep(0.2)
        time.sleep(0.6)
        return audio()

    with sync_playwright() as p:
        page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1300, "height": 860},
                                                          device_scale_factor=1.5)
        page.set_default_timeout(8000)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=120000)
        time.sleep(1.5)
        if page.locator(".sx-gs-close").count():
            page.locator(".sx-gs-close").click()
            time.sleep(0.6)
        page.locator(".mfrcard", has_text="Stern").first.click()
        time.sleep(4)
        got = page.get_by_role("button", name="Got it")
        if got.count() and got.first.is_visible():
            got.first.click()
            time.sleep(0.4)
        webui_shot.api(url, "ui.select_tab", "audio")
        s = wait(lambda s: s.get("rows") and not s.get("scanning"))
        page.get_by_text("Hide log").first.click()
        time.sleep(0.5)
        print("listed", len(s.get("rows") or []), s.get("status"))
        tick = page.locator(".aud-tools").get_by_text("Search by content")
        if tick.count():
            tick.click()
            wait(lambda s: s["content"]["on"] and not s["content"]["busy"])
        page.locator(".aud-tools input[type=text], .aud-tools .search input").first.fill("explosion")
        s = wait(lambda s: s.get("search") == "explosion" and (not tick.count() or "content" in s["status"]), 20)
        print(s.get("status"))
        page.screenshot(path=os.path.join(out, prefix + "_replace-audio-search.png"))
        page.locator(".aud-tools input[type=text], .aud-tools .search input").first.fill("roar 2")
        time.sleep(1.5)
        page.locator(".aud-tbl").get_by_text("GODZILLA ROAR 2").first.click(button="right")
        time.sleep(0.6)
        page.screenshot(path=os.path.join(out, prefix + "_replace-audio-like-menu.png"))
        like = page.get_by_text("Find sounds like this one")
        if like.count():
            like.first.click()
            s = wait(lambda s: s.get("like") and s.get("rows"), 20)
            print(s.get("status"), [r["k"] for r in s["rows"][:10]])
        page.screenshot(path=os.path.join(out, prefix + "_replace-audio-like.png"))
        page.set_viewport_size({"width": 1000, "height": 700})
        time.sleep(1)
        page.screenshot(path=os.path.join(out, prefix + "_narrow.png"))


if __name__ == "__main__":
    main()
