"""PAD-2658 proof: a mode from a sentence puts itself together in the New mode window.

    python scripts/shot_pad2658.py <repo> <out dir> <prefix> [shots|film|skip|still ...]

<repo> is the source tree to serve. The language model's answers are typed in here, so nothing is downloaded or run; the
rest is the app itself, on a scratch Stern project. ``shots``: <prefix>_made.png and <prefix>_missing.png. ``film``:
<prefix>_build-motion.gif at real speed, and what was measured on the way. ``skip``: a click, Escape and a space each show
the finished mode, and Escape leaves the window open. ``still``: with reduced motion the finished mode is there at once.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import shot_pad652 as W  # noqa: E402
from shot_pad2306 import Film  # noqa: E402

GOOD = "40 seconds, every shot scores 500,000, the left ramp scores 5 million and the right ramp adds 10 seconds"
BAD = "30 seconds, the left ramp scores 5 million and the lights in my living room go red"
SAID = {GOOD: "NAME RAMP RUSH\nTIME 40\nSTART Left ramp x1\nON every shot: score 500000\nON Left ramp: score 5000000\n"
              "ON Right ramp: add 10 seconds",
        BAD: "NAME RED ROOM\nTIME 30\nSTART Left ramp x1\nON Left ramp: score 5000000\nCANNOT the lights in my living room go red"}
FAKE = """from pinball_decryptor.core import mode_writer as M
SAID = %s
M.problem, M.ensure, M.download_size = lambda: "", lambda *a, **k: None, lambda: 0
M._run = lambda static, asked, on_text, cancel: next(v for k, v in SAID.items() if k in asked)
sys.argv =""" % json.dumps(SAID).replace("%", "%%")
S.LAUNCHER = S.LAUNCHER.replace("sys.argv =", FAKE)

#: every frame: how many blocks stand there, whether it still runs, and what is lit
WATCH = """() => { window.__seen = []; const t0 = performance.now(); (function look() {
  const box = document.querySelector('.nmw-arrive');
  if (box) window.__seen.push([Math.round(performance.now() - t0), box.querySelectorAll('[data-bk-path]').length,
    box.classList.contains('running'), [...document.querySelectorAll('.nmw-lit')].map((e) => e.textContent).join('|')]);
  requestAnimationFrame(look); })(); }"""


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    todo = sys.argv[4:] or ["shots", "film", "skip", "still"]
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    scratch = tempfile.mkdtemp(prefix="PAD-2658-shot-")
    project = W._project(scratch)
    BM.new_blocks_mode(project, "KAIJU RAMPS", example="ramps")
    proc, url = S._serve(repo, scratch, project)
    moving = url + ("&" if "?" in url else "?") + "motion=1"

    def run(page):
        def shot(name):
            p = os.path.join(out, "%s_%s.png" % (prefix, name))
            page.screenshot(path=p)
            print("shot", p, flush=True)

        def load(address):
            page.goto(address)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(1.5)
            W._hide_log(page)
            for got in page.locator("button", has_text="Got it").all():
                got.click()

        def write(text):
            page.locator(".modes-list .hd button", has_text="New").first.click()
            page.locator('.nmw-tile[data-kind="blocks"]').first.click()
            page.locator("#nmw-words").wait_for()
            page.locator("#nmw-words").fill(text)
            page.locator(".nmw button", has_text="Write it").first.click()

        def close():
            page.locator(".nmw button", has_text=re.compile("Show its blocks|Cancel")).first.click()
            page.locator(".nmw").wait_for(state="detached")

        def settled():
            page.wait_for_function("() => { const b = document.querySelector('.nmw-arrive'); return b && !b.classList.contains('running'); }")
        blocks = lambda: page.locator(".nmw-arrive [data-bk-path]").count()  # noqa: E731
        if "still" in todo:
            load(url)
            page.evaluate(WATCH)
            write(GOOD)
            page.locator(".nmw-made").wait_for()
            seen = page.evaluate("window.__seen")
            print("still: frames that were not the finished mode:", sum(1 for f in seen if f[2] or f[1] != seen[-1][1]),
                  "of", len(seen), "blocks", blocks(), flush=True)
            close()
        if "shots" in todo:
            load(moving)
            write(BAD)
            page.locator(".nmw-missing").wait_for()
            time.sleep(0.6)
            shot("missing")
            close()
            write(GOOD)
            page.locator(".nmw-made").wait_for()
            if page.locator(".nmw-arrive").count():
                settled()
            time.sleep(0.6)
            shot("made")
            close()
        if "film" in todo:
            load(moving)
            page.evaluate(WATCH)
            write(GOOD)
            page.locator(".nmw-made").wait_for()
            film = Film.__new__(Film)
            film.page, film.box, film.frames = page, page.locator(".nmw").first.bounding_box(), []
            film.roll(7)
            film.save(os.path.join(out, prefix + "_build-motion.gif"))
            seen = page.evaluate("window.__seen")
            going = [f for f in seen if f[2]]
            print("film: %d ms from the empty box to the finished mode, blocks %s" % (
                going[-1][0] - going[0][0], sorted({f[1] for f in seen})), flush=True)
            last = None
            for f in seen:
                if (f[1], f[3]) != last:
                    last = (f[1], f[3])
                    print("   %5d ms %2d blocks  lit: %s" % (f[0] - going[0][0], f[1], f[3]), flush=True)
            close()
        if "skip" in todo:
            load(moving)
            for how in ("click", "Escape", "Space"):
                write(GOOD)
                page.locator(".nmw-arrive").wait_for()
                time.sleep(1.2)
                was, t = blocks(), time.time()
                page.locator(".nmw-arrive").click() if how == "click" else page.keyboard.press(how)
                settled()
                print("skip by %s: %d blocks -> %d in %d ms, window open: %s" % (
                    how, was, blocks(), 1000 * (time.time() - t), page.locator(".nmw").count() == 1), flush=True)
                close()
            folder = os.path.join(project, "modes")
            print("modes:", sorted(os.listdir(folder)), flush=True)
    try:
        S._shoot(url, run)
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
