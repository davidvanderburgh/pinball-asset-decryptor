"""PAD-2669 screenshots: the Topper screen card on the Network tab, and the page it serves, fed by real posts.

    python scripts/shot_pad2669.py <repo> <out-dir> <before|after> [app] [topper] [motion]

The app runs on scratch settings and a throwaway project (shot_pad2608's); the clips are drawn here with ffmpeg."""
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as base  # noqa: E402
from shot_pad2608 import GODZILLA, Feed, app_page, film, screen, serve, webui_shot  # noqa: E402

MODE = "KAIJU RUSH"
#: what each moment's clip says, its colours and its seconds
CLIPS = {"wait": ("INSERT COIN", "0x16324f", "0x2b9bd6", 6), "start": ("GAME ON", "0x0f5132", "0x3ddc84", 2),
         "mode": (MODE, "0x5a1a00", "0xff7a1a", 3), "over": ("GAME OVER", "0x2a2a33", "0x8d8da0", 2),
         "high": ("NEW HIGH SCORE", "0x4a1259", "0xffd23f", 3)}


def clips(folder, w=1920, h=1080):
    """One made-up moving clip for each moment."""
    import subprocess
    sys.path.insert(0, os.path.dirname(HERE))
    from pinball_decryptor.core.audio import find_ffmpeg
    font = "C\\:/Windows/Fonts/ariblk.ttf" if sys.platform == "win32" else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    out, runs = {}, []
    for what, (words, dark, light, seconds) in CLIPS.items():
        out[what] = os.path.join(folder, words.title().replace(" ", "-") + ".mp4")
        runs.append(subprocess.Popen([find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                        "gradients=s=%dx%d:c0=%s:c1=%s:d=%d:speed=0.08:r=30" % (w, h, dark, light, seconds), "-vf",
                        "drawtext=fontfile='%s':text='%s':fontcolor=white:fontsize=h/6+h/60*sin(6*t):x=(w-tw)/2:y=(h-th)/2" % (font, words),
                        "-pix_fmt", "yuv420p", out[what]]))
    assert not any(r.wait(60) for r in runs)
    return out


def network(page, api, path):
    api("ui.select_tab", "network")
    page.wait_for_selector(".sub-tile")
    api("network.open_sub", "live")
    page.wait_for_selector(".goto-net-live")
    page.wait_for_timeout(1200)
    page.screenshot(path=path)


def pick(url, api, clips):
    """Every moment's clip, dropped on its row as a person would."""
    api("network.live_do", "topper_game", "")
    for what, path in clips.items():
        with open(os.environ["PAD_SHOT_PICK"], "w", encoding="utf-8") as f:
            f.write(path)
        api("network.live_do", "topper_pick", what, MODE if what == "mode" else "")
        end = time.time() + 60
        while time.time() < end:
            t = webui_shot.state(url)["network"]["live"]["topper"]
            row = next((r for r in t["rows"] if r["what"] == what), None)
            if row and row["clip"] and not row["busy"]:
                break
            time.sleep(0.2)
        else:
            raise SystemExit("no clip for " + what)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what = sys.argv[4:] or ["app", "topper", "motion"]
    scratch = tempfile.mkdtemp(prefix="PAD-2669-shot-")
    os.environ["PAD_SHOT_PICK"] = os.path.join(scratch, "pick.txt")
    from playwright.sync_api import sync_playwright
    proc, url, api = serve(repo, scratch)
    to = lambda name: os.path.join(out, "%s_%s.png" % (prefix, name))       # noqa: E731
    try:
        with sync_playwright() as p:
            api("network.live_do", "turn", True)
            end = time.time() + 30
            while not (webui_shot.state(url)["network"].get("live") or {}).get("tv"):
                if time.time() > end:
                    raise SystemExit("no link")
                time.sleep(0.3)
            if prefix == "before":
                network(app_page(p, url, 1400), api, to("network-topper"))
                return
            port = int(re.search(r":(\d+)/", webui_shot.state(url)["network"]["live"]["tv"]).group(1))
            at, feed = "http://127.0.0.1:%d" % port, Feed(port)
            if "app" in what:
                page = app_page(p, url, 1400)
                network(page, api, to("network-topper-empty"))
            pick(url, api, clips(scratch))
            feed.live(2, GODZILLA, "game_start", [0, 0], 1, 1)
            feed.live(2, GODZILLA, "mode_start", [0, 0], 1, 1, mode=MODE, kind="mode")
            feed.over(2, GODZILLA, [612400180, 288150020])
            if "app" in what:
                page.wait_for_timeout(1500)
                page.screenshot(path=to("network-topper"))
                page.set_viewport_size({"width": 760, "height": 1800})
                page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "PAD-2669_narrow.png"), full_page=True)
                page.context.browser.close()
            time.sleep(6)
            if "topper" in what:
                for name, w, h in (("topper-16x9", 1920, 1080), ("topper-strip", 1920, 480)):
                    page = screen(p, at + "/topper", w, h)
                    page.wait_for_timeout(2500)
                    feed.live(2, GODZILLA, "mode_start", [0, 0], 1, 1, mode=MODE, kind="mode")
                    page.wait_for_timeout(1300)
                    page.screenshot(path=to(name))
                    page.context.browser.close()
            if "motion" in what:
                feed.numbers[2] = 77
                page = screen(p, at + "/topper", 1280, 720)
                page.wait_for_timeout(2500)
                todo = [(1500, lambda: feed.live(2, GODZILLA, "game_start", [0], 1, 1)),
                        (5000, lambda: feed.live(2, GODZILLA, "mode_start", [5000], 1, 1, mode=MODE, kind="mode")),
                        (9500, lambda: feed.over(2, GODZILLA, [99612400180], initials="DAV"))]

                def act(t):
                    while todo and t >= todo[0][0]:
                        todo.pop(0)[1]()
                film(page, 15500, act, os.path.join(out, "after_topper-motion.gif"), 0.35, 60, 128)
                page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
