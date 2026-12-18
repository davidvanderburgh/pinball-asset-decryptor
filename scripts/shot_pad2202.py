"""Before/after shots for PAD-2202 (Getting started videos re-cut).

    python scripts/shot_pad2202.py <before|after> [--out DIR]

Captures the Getting started page (its video posters) and one frame from
the middle of the song, extract and build videos."""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_getting_started_videos as M  # noqa: E402

FRAMES = {"song": 30, "extract": 20, "build": 22}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("when", choices=("before", "after"))
    ap.add_argument("--out", default=r"C:\Users\david\Documents\development\pad-triage\work\artifacts\PAD-2202")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        app = M.App(pw, r"C:\tmp\Pinball", {})
        try:
            app.page.evaluate("localStorage.setItem('pad.hint.mymachines', '1')")
            app.page.reload()
            app.page.wait_for_function("window.__padReady === true", timeout=60000)
            app.api("shellx.getting_started_open")
            time.sleep(3)
            app.page.mouse.move(M.VW - 2, M.VH - 2)
            app.page.screenshot(path=os.path.join(a.out, "%s_page.png" % a.when))
        finally:
            app.close()
    for vid, t in FRAMES.items():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", M.GS.video_path(vid),
                        "-frames:v", "1", os.path.join(a.out, "%s_%s_video.png" % (a.when, vid))],
                       check=True)
    print("shots in", a.out)


if __name__ == "__main__":
    main()
