"""PAD-2180 proof shot: the Video tab's clip notes fold away so the players get the room.

    python scripts/shot_pad2180.py <repo> <out_dir> [--after]

Serves <repo> on PAD-1989's scratch Godzilla LE 1.16 project (see shot_pad1989.py), selects the
Planet X row so its notes (the modes that play it, its sounds) show above the players, and snaps
the Video tab. Before (main) the notes always fill that space; after (--after) the "Clip notes" bar
is clicked once, folding them into one line. Writes <before_|after_>video.png, and with --after
also after_video_open.png (the notes opened again from the bar).
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad1989 as B  # noqa: E402
import webui_shot  # noqa: E402


def main():
    repo, out_dir = sys.argv[1:3]
    after = "--after" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2180-")
    project = B._project(repo, scratch)
    proc, url = B._serve(repo, scratch, project)
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    state = lambda: webui_shot.state(url)                    # noqa: E731
    out = os.path.join(out_dir, ("after_" if after else "before_") + "video.png")
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1800, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.removeItem('pad.video.notes'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "video")
            deadline = time.time() + 300
            while time.time() < deadline:
                v = state().get("video") or {}
                if v.get("rows") and not v.get("scanning") and not v.get("reading"):
                    break
                time.sleep(1)
            time.sleep(int(os.environ.get("PAD2180_READ_WAIT", "8")))
            api("video.select", "video/" + B.ROW, False)
            time.sleep(3)
            pv = (state().get("video") or {}).get("preview") or {}
            print("notes:", json.dumps({k: bool(pv.get(k)) for k in ("note", "modes", "sounds", "seen")}))
            if after:
                page.click(".vid-notes-bar")
                time.sleep(1)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            if after:
                page.click(".vid-notes-bar")
                time.sleep(1)
                page.screenshot(path=os.path.join(out_dir, "after_video_open.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
