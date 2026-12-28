"""PAD-2661: the Video tab's sounds panel and the "Use my clips' own sound" box, shot from any checkout.

    python scripts/shot_pad2661.py <repo> <project> <stock clip rel> <my clip> <out.png> [own]

The project is a real extract (its card must be on disk); a copy of it is used, so nothing is changed.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_getting_started_videos as M  # noqa: E402


def main():
    from playwright.sync_api import sync_playwright
    repo, project, rel, mine, out = sys.argv[1:6]
    M.REPO = os.path.abspath(repo)
    work = tempfile.mkdtemp(prefix="PAD-2661-shot-")
    proj = os.path.join(work, os.path.basename(os.path.abspath(project)))
    shutil.copytree(project, proj)
    with open(os.path.join(proj, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"video": {rel: os.path.abspath(mine)}}, f)
    try:
        with sync_playwright() as pw:
            app = M.App(pw, work, {"theme": "dark", "ui_language": "en"})
            try:
                M.to_spike2(app)
                app.api("extract.use_recent", "output", proj)
                app.api("ui.select_tab", "video")
                app.wait(lambda: app.state("video").get("rows"), 60)
                app.wait(lambda: app.state("video")["modes"]["ready"], 120)
                app.api("video.select", rel)
                if "own" in sys.argv:
                    app.api("video.set_own_sound", True)
                app.wait(lambda: ((app.state("video").get("preview") or {}).get("sounds") or {}).get("items"), 60)
                app.page.set_viewport_size({"width": 1500, "height": 1500})
                for b in app.page.query_selector_all("button:has-text('Dismiss')"):
                    b.click()
                app.page.fill("input[placeholder='Search']", os.path.basename(rel).split("_")[0])
                time.sleep(5)
                panel = app.page.query_selector(".vid-sounds, .vid-own")
                if panel:
                    panel.scroll_into_view_if_needed()
                time.sleep(1)
                app.page.screenshot(path=out)
                print("shot", out, "errors:", app.errors, json.dumps(
                    app.state("video")["preview"]["sounds"].get("own"), ensure_ascii=False))
            finally:
                app.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
