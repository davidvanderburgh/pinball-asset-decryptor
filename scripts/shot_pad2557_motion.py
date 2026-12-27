"""PAD-2557: a Translate run as a looping GIF, with a still from the middle of it and one of the finished list.

    python scripts/shot_pad2557_motion.py <out-dir> <prefix> [text audio]

The real window works on a made-up game (shot_pad2557_lines.py).  A batch of lines comes about every 0.4 s, as in a real run,
and the page's clock and animations are stepped by hand (shot_pad2294_motion.py), so the GIF runs at the app's real speed.
PAD_SHOT_THEME=light changes the look; PAD_SHOT_STILL=1 films with reduced motion; PAD_SHOT_SHEET=<png> also saves the frames of
one batch side by side.
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["PAD_UI_CAPTURE"] = "1"                       # nothing asks the real network

import shot_pad2294 as S  # noqa: E402
import shot_pad2294_motion as M  # noqa: E402
import shot_pad2471_motion as P  # noqa: E402
import webui_shot  # noqa: E402
from shot_pad2557_lines import LINES  # noqa: E402
from tests import test_webui_audio as A  # noqa: E402
from tests import test_webui_text as TT  # noqa: E402

S.HOST = os.path.join(REPO, "scripts", "shot_pad2557_host.py")
BATCHES = (3, 5, 4, 6, 4, 5, 3, 5, 5)                    # 40 lines
FILLED = "[...document.querySelectorAll('.tr-words')].filter((e) => e.value).length"


def make_project(folder, kind):
    if kind == "text":
        TT._manifest(folder, [{"path": "/g/aaaaaaaaaaaaaaaaaaaa/scene.radium", "original": en.upper(), "replacement": ""} for en, _ in LINES])
        return
    names = ["audio/idx%04d.wav" % (i + 1) for i in range(len(LINES))]
    A._project(Path(folder).parent, names)               # writes into <parent>/proj
    shutil.copytree(os.path.join(os.path.dirname(folder), "proj"), folder, dirs_exist_ok=True)
    with open(os.path.join(folder, "callouts.csv"), "w", encoding="utf-8", newline="") as f:
        f.write("folder,file,seconds,classification,text\r\n")
        for rel, (en, _) in zip(names, LINES):
            f.write('audio,%s,0.3,speech,"%s"\r\n' % (os.path.basename(rel), en + "."))


def step(film, ms):
    film.page.evaluate("(ms) => __step(ms)", M.STEP)
    film.page.clock.run_for(M.STEP)
    film.grab(M.STEP, True)
    return ms - M.STEP


def film_one(p, kind, out_dir, prefix):
    scratch = tempfile.mkdtemp(prefix="PAD-2557-")
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(project)
    make_project(project, kind)
    proc, url = S.serve(scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        page = S.open_page(p, url, "" if P.STILL else "1", **({"reduced_motion": "reduce"} if P.STILL else {}))
        page.set_default_timeout(15000)
        P.go(page, url, kind)
        time.sleep(2)
        webui_shot.api(url, kind + ".tr_open")
        page.wait_for_selector(".tr-words")
        time.sleep(1)
        b = page.locator(".tr-modal").bounding_box()
        film = M.Film(page, {"x": b["x"], "y": b["y"] - 26, "width": b["width"], "height": b["height"] + 52}, 0.8)
        film.start()
        film.still(700)
        webui_shot.api(url, kind + ".tr_start")
        for i, n in enumerate(BATCHES):
            was = page.evaluate("document.querySelector('.tr-body').textContent.match(/[0-9]+ of 40/)?.[0] || ''")
            webui_shot.api(url, "ui.shot_lines", n)
            end = time.time() + 15
            while page.evaluate("document.querySelector('.tr-body').textContent.match(/[0-9]+ of 40/)?.[0] || ''") == was:
                if time.time() > end:
                    raise SystemExit("batch %d never came" % i)
                step(film, 0)
            mark = len(film.frames)
            left = 380
            while left > 0:
                left = step(film, left)
                if i == 3 and left == 200:
                    page.screenshot(path=os.path.join(out_dir, "%s_%s-translate.png" % (prefix, kind)), animations="allow",
                                    clip=film.clip)
            if i == 3:
                first = mark
        for _ in range(110):
            step(film, 0)
        film.still(1500)
        page.screenshot(path=os.path.join(out_dir, "%s_%s-translate-done.png" % (prefix, kind)), animations="allow", clip=film.clip)
        print(kind, "frames that move:", P.between(film), "| filled in view:", page.evaluate(FILLED))
        film.save(os.path.join(out_dir, "%s_%s-translate-motion.gif" % (prefix, kind)), False)
        if os.environ.get("PAD_SHOT_SHEET"):
            shots = [film.frames[first + k][0] for k in (0, 5, 10, 14, 18, 22)]
            w, h = shots[0].size
            sheet = Image.new("RGB", (w * 2, h * 3))
            for k, im in enumerate(shots):
                sheet.paste(im, (w * (k % 2), h * (k // 2)))
            sheet.save(os.environ["PAD_SHOT_SHEET"].replace(".png", "_%s.png" % kind))
        page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    from playwright.sync_api import sync_playwright
    for kind in sys.argv[3:] or ("text", "audio"):
        with sync_playwright() as p:
            film_one(p, kind, out_dir, prefix)


if __name__ == "__main__":
    main()
