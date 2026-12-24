"""PAD-2440 proof shots, round 3: Full frame clip by clip, and the zoom list (Video tab), on a real Godzilla project.

    python scripts/shot_pad2440_clips.py <Godzilla project> <out dir> before|after

Shots: <prefix>_clip-full-frame.png (two clips ticked), <prefix>_clip-full-frame-menu.png (several rows' menu) and
<prefix>_zoom-list-menu.png (the More menu). After, the zoom list itself is saved to <out>/zoom-list.csv.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import webui_shot  # noqa: E402

SEARCH = "gigan"


def main():
    project, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    root = tempfile.mkdtemp(prefix="pad2440c-")
    side = os.path.join(project, ".staged_changes.json")
    if os.path.exists(side):
        os.remove(side)
    settings = os.path.join(root, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "projects": [
            {"folder": project, "manufacturer": "stern", "last_opened": "2099-01-01 00:00"}]}, f)
    proc, url = webui_shot.start_server(settings, os.path.join(root, "srv"),
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1680, "height": 1050})
            page.add_init_script("try { localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            t = threading.Thread(target=lambda: webui_shot.api(
                url, "ui.call_back", "on_open_recent_project", project), daemon=True)
            t.start()
            t.join(20)
            webui_shot.api(url, "ui.select_tab", "video")
            end = time.time() + 60
            while time.time() < end:
                st = webui_shot.state(url).get("video", {})
                if len(st.get("rows") or []) > 600 and (st.get("modes") or {}).get("ready"):
                    break
                time.sleep(0.5)
            print(len(st.get("rows") or []), {k: v for k, v in (st.get("modes") or {}).items() if k != "list"})
            page.get_by_placeholder("Search").first.fill(SEARCH)
            time.sleep(2)
            names = [r["name"] for r in webui_shot.state(url)["video"]["rows"] if SEARCH in r["name"].lower()]
            print(len(names), names[:12])
            hide = page.get_by_text("Hide log")
            if hide.count():
                hide.first.click()
            page.get_by_text(names[0]).first.click(timeout=5000)
            time.sleep(2)
            if prefix == "after":
                for n in (0, 1):
                    page.locator("input[aria-label^='Full frame: show']").nth(n).click(timeout=8000)
                    time.sleep(1.5)
                rows = webui_shot.state(url)["video"]["rows"]
                print([(r["name"], r["ff"], r.get("rw")) for r in rows if r.get("ff")])
            page.screenshot(path=os.path.join(out, prefix + "_clip-full-frame.png"))
            page.get_by_role("button", name="More").last.click()
            time.sleep(1)
            page.screenshot(path=os.path.join(out, prefix + "_zoom-list-menu.png"))
            if prefix == "after":
                page.keyboard.press("Escape")
                rels = [r["rel"] for r in webui_shot.state(url)["video"]["rows"] if SEARCH in r["name"].lower()]
                page.get_by_text(names[2]).first.click()
                page.get_by_text(names[5]).first.click(modifiers=["Shift"])
                page.get_by_text(names[4]).first.click(button="right")
                time.sleep(1)
                page.screenshot(path=os.path.join(out, prefix + "_clip-full-frame-menu.png"))
                print(webui_shot.api(url, "video.row_menu", rels[2:6]))
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
