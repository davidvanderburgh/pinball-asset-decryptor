"""PAD-2697 proof: a shot with a number in its name, named in the sentence box as the app's own note says it.

    python scripts/shot_pad2697.py <repo> <out dir> <prefix>

The New mode window of an Avengers project (its drop target grid is numbered 1 to 3) -> <prefix>_numbered-shot.png. The
language model's answer is typed in, as in shot_pad2658.py; <repo> is the source tree to serve.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2658 as P  # noqa: E402

S, W = P.S, P.W
TEXT = "30 seconds, the drop target grid 2 scores 5 million"
SAID = "NAME GRID LOCK\nTIME 30\nSTART Left ramp x1\nON Drop target grid 2: score 5000000"


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    S.LAUNCHER = S.LAUNCHER.replace("SAID = {", "SAID = {%r: %r, " % (TEXT, SAID))
    W.CARD = os.environ["PAD_SHOT_CARD"]
    sys.path.insert(0, repo)
    scratch = tempfile.mkdtemp(prefix="PAD-2697-shot-")
    project = W._project(scratch)
    from pinball_decryptor.plugins.stern import block_modes as BM
    BM.new_blocks_mode(project, "KAIJU RAMPS", example="ramps")
    proc, url = S._serve(repo, scratch, project)

    def run(page):
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(1.5)
        W._hide_log(page)
        for got in page.locator("button", has_text="Got it").all():
            got.click()
        page.locator(".modes-list .hd button", has_text="New").first.click()
        page.locator('.nmw-tile[data-kind="blocks"]').first.click()
        page.locator("#nmw-words").fill(TEXT)
        page.locator(".nmw button", has_text="Write it").first.click()
        page.locator(".nmw-made, .nmw-missing").first.wait_for(timeout=20000)
        time.sleep(1)
        page.screenshot(path=os.path.join(out, prefix + "_numbered-shot.png"))
    try:
        S._shoot(url, run)
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
