"""PAD-2607 proof shots: New mode > Blocks, with the box that takes a sentence.

    python scripts/shot_pad2607.py <repo> <out_dir> <prefix> [sentence]

<repo> is the source tree to serve. Writes <prefix>_new_blocks.png, the wizard's Blocks step. In a tree that has the
box it also types the sentence in and presses Write it: <prefix>_writing.png, <prefix>_made.png, <prefix>_blocks.png
(the mode it made, open) and, for a sentence it cannot do, <prefix>_missing.png. The model has to be on the PC
(PAD_PAYLOAD_DIR); nothing is downloaded (PAD_NO_TOOL_DOWNLOAD).
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import shot_pad652 as W  # noqa: E402

GOOD = "a 30 second hurry-up on the left ramp worth 5 million"
BAD = "30 second mode where the upside down ramp scores 5 million and the lights in my living room go red"


def main():
    repo, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    good = sys.argv[4] if len(sys.argv) > 4 else GOOD
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    scratch = tempfile.mkdtemp(prefix="PAD-2607-shot-")
    project = W._project(scratch)
    BM.new_blocks_mode(project, "KAIJU RAMPS", example="ramps")
    proc, url = S._serve(repo, scratch, project)

    def run(page):
        def shot(name):
            out = os.path.join(out_dir, "%s_%s.png" % (prefix, name))
            page.screenshot(path=out)
            print("shot", out, flush=True)

        def open_step():
            page.locator(".modes-list .hd button", has_text="New").first.click()
            time.sleep(1)
            page.locator('.nmw-tile[data-kind="blocks"]').first.click()
            time.sleep(1.5)
        time.sleep(4)
        W._hide_log(page)
        open_step()
        shot("new_blocks")
        box = page.locator("#nmw-words")
        if not box.count():
            return
        box.fill(BAD)
        page.locator(".nmw button", has_text="Write it").first.click()
        page.locator(".nmw-missing").wait_for(timeout=400000)
        time.sleep(0.5)
        shot("missing")
        box.fill(good)
        page.locator(".nmw button", has_text="Write it").first.click()
        page.locator(".nmw-lines", has_text="START").wait_for(timeout=400000)
        shot("writing")
        page.locator(".nmw-made").wait_for(timeout=400000)
        time.sleep(0.5)
        shot("made")
        page.locator(".nmw button", has_text="Show its blocks").first.click()
        time.sleep(3)
        tip = page.locator("button", has_text="Got it")
        if tip.count():
            tip.first.click()
        page.locator(".bk-scripts").first.evaluate("e => e.scrollIntoView({block: 'start'})")
        time.sleep(1)
        shot("blocks")
    try:
        S._shoot(url, run)
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
