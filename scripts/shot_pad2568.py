"""PAD-2568 proof: Machine check's lamps on another maker's machine, as a looping GIF and one still of the finished check.

    python scripts/shot_pad2568.py <out-dir> <prefix> <maker> [history folder to write]

The real check runs on two made-up logs zips: a switch that died and a crash, then a clean one.  Filmed as
scripts/shot_pad2560_motion.py films a Stern.  With a fourth argument the faulty games are also written there as a collected
history, for scripts/shot_pad2490.py.
"""
import os
import shutil
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["PAD_UI_CAPTURE"] = "1"                       # nothing asks the real network

import shot_pad2294 as S  # noqa: E402
import shot_pad2294_motion as M  # noqa: E402
import shot_pad2471_motion as P  # noqa: E402
import webui_shot  # noqa: E402
from shot_pad2560_motion import logs_zip  # noqa: E402
from pinball_decryptor.core import trace_record as TR  # noqa: E402
from tests.test_pad2568_check_makers import CRASH, START, STATUS, games_of  # noqa: E402

S.HOST = os.path.join(REPO, "scripts", "shot_pad2560_host.py")


def recorded(maker, dead=()):
    return TR.split("".join(games_of(maker, dead=dead)).encode(), False)[0]


def main():
    out_dir, prefix, maker = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2568-")
    status = STATUS.get(maker, "disk / 9000000 30000000\n").encode()
    bad = recorded(maker, (21,))
    if len(sys.argv) > 4:
        os.makedirs(sys.argv[4], exist_ok=True)
        for name, blob in bad:
            with open(os.path.join(sys.argv[4], name), "wb") as f:
                f.write(blob)
    zips = [logs_zip(os.path.join(scratch, "machine logs.zip"), bad,
                     {"logs/pad_crash.log": (START + CRASH % "game+0x10").encode(), "report.txt": status}),
            logs_zip(os.path.join(scratch, "machine logs later.zip"), recorded(maker),
                     {"logs/pad_crash.log": START.encode(), "report.txt": status})]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        proc, url = S.serve(tempfile.mkdtemp(dir=scratch))
        try:
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            page = S.open_page(p, url, "1")
            page.set_default_timeout(8000)
            P.go(page, url, "network")
            webui_shot.api(url, "network.check_zip", zips[0])
            page.wait_for_selector(".mc-summary")
            time.sleep(2.5)
            page.screenshot(path=os.path.join(out_dir, "%s_machine-check_%s.png" % (prefix, maker)))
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
                f.run(2600)
                f.still(1600)
            print("frames that move:", P.between(f))
            f.save(os.path.join(out_dir, "%s_machine-check_%s-motion.gif" % (prefix, maker)), False)
            page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
