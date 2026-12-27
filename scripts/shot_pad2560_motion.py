"""PAD-2560: Machine check's lamps as a looping GIF, and one still of the finished check.

    python scripts/shot_pad2560_motion.py <out-dir> <prefix>

The real check runs on two made-up logs zips: one with faults, then a clean one.  The page's clock and animations are stepped by
hand (shot_pad2294_motion.py), so the GIF runs at the app's real speed.  On code from before the lamps only the still is made.
PAD_SHOT_STILL=1 films with reduced motion and fails if anything is seen between the start and the end of a move.
"""
import os
import shutil
import sys
import tempfile
import time
import zipfile

from PIL import Image, ImageChops

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["PAD_UI_CAPTURE"] = "1"                       # nothing asks the real network

import shot_pad2294 as S  # noqa: E402
import shot_pad2294_motion as M  # noqa: E402
import shot_pad2471_motion as P  # noqa: E402
import webui_shot  # noqa: E402
from tests.test_machine_check import F, game, health, rec  # noqa: E402

S.HOST = os.path.join(REPO, "scripts", "shot_pad2560_host.py")
SETTLED, NOISE = 60, 8


def logs_zip(path, games, numbers):
    with zipfile.ZipFile(path, "w") as z:
        for name, blob in games:
            z.writestr("dump/pad_history/" + name, blob)
        for name, blob in numbers.items():
            z.writestr(name, blob)
    return path


def faulty(path):
    """A switch that stopped, a node board that answers wrong, weak Wi-Fi, and no PAD mode to compare games by."""
    bad = rec(30000, F.FAULT, 4, 0x10, 1, 0) + rec(31000, F.FAULT, 4, 0x10, 1, 0)
    return logs_zip(path, [game(i, ejects=2) for i in range(5)] + [game(5 + i, ejects=2, skip=[(2, 4)], body=bad) for i in range(3)],
                    health(wifi=-82))


def clean(path):
    return logs_zip(path, [game(i, ejects=2) for i in range(8)], health())


def settles(film):
    """The longest time (ms) in which every step still looked different: text drawn again differs by up to 4 levels, not a move."""
    longest = run = 0
    for (a, _, _), (b, _, _) in zip(film.frames, film.frames[1:]):
        moved = max(hi for _, hi in ImageChops.difference(a, b).getextrema()) > NOISE
        run = run + 20 if moved else 0
        longest = max(longest, run)
    return longest


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2560-")
    zips = [faulty(os.path.join(scratch, "machine logs.zip")), clean(os.path.join(scratch, "machine logs later.zip"))]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        proc, url = S.serve(tempfile.mkdtemp(dir=scratch))
        try:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page = S.open_page(p, url, "" if P.STILL else "1", **({"reduced_motion": "reduce"} if P.STILL else {}))
            page.set_default_timeout(8000)
            P.go(page, url, "network")
            webui_shot.api(url, "network.check_zip", zips[0])
            page.wait_for_selector(".mc-summary")
            time.sleep(2.5)
            page.screenshot(path=os.path.join(out_dir, prefix + "_machine-check.png"))
            if not page.locator(".mc-checks").count():
                print("no lamps on this code: still only")
                return
            b = page.locator(".mc-wrap .mh-sheet").bounding_box()
            f = M.Film(page, {"x": b["x"], "y": b["y"], "width": b["width"], "height": min(b["height"], 640)}, 0.8)
            f.start()
            for i, z in enumerate(zips):
                webui_shot.api(url, "network.check_zip", z)
                f.until("document.querySelectorAll('.mc-check.mc-is-wait').length === 10")
                f.still(700)
                f.until("!!document.querySelector('.mc-summary') && !document.querySelector('.mc-check.mc-is-wait')")
                if not i:
                    f.first = len(f.frames)
                f.run(600 if P.STILL else 2600)
                f.still(1600)
            print("frames that move:", P.between(f))
            f.save(os.path.join(out_dir, prefix + "_machine-check-motion.gif"), False)
            if os.environ.get("PAD_SHOT_SHEET"):             # six moments of the first run on one picture, to look over
                sheet = [f.frames[f.first + k][0] for k in (0, 12, 25, 40, 55, 100)]
                w, h = sheet[0].width, min(sheet[0].height, 330)
                all_ = Image.new("RGB", (w * 2, h * 3))
                for k, im in enumerate(sheet):
                    all_.paste(im.crop((0, 0, w, h)), (w * (k % 2), h * (k // 2)))
                all_.save(os.environ["PAD_SHOT_SHEET"])
            if P.STILL and settles(f) > SETTLED:
                raise SystemExit("moves with reduced motion: %d ms" % settles(f))
            page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
