"""PAD-1759: refresh the video modes guide's two screenshots now that the starters have an Example art switch.

    python scripts/shot_pad1759.py <repo> <out dir>

Serves <repo> on a scratch Godzilla project (as scripts/shot_pad1670.py does) and writes, 1500 x 1000 in Edge:

  <out dir>/video-modes-wizard.png  the New mode wizard's Video mode step: the five starters and Empty, Lakeside
                                    Gallery picked, Example art switched to Detailed (the cards show the painted look)
  <out dir>/video-modes-page.png    the Video modes tab on a mode made from Night Harbour in the Detailed look: the
                                    note to swap its art with its Example art switch, and the Pictures grid

Point <out dir> at docs/screenshots to update the guide.
Needs Playwright (the user site-packages one, or PAD_PWLIB) and the installed Edge.
"""

import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import shot_pad1670 as P  # noqa: E402


def main():
    repo = os.path.abspath(sys.argv[1])
    out_dir = os.path.abspath(sys.argv[2])
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM

    def shot(page, name):
        out = os.path.join(out_dir, name + ".png")
        page.screenshot(path=out)
        print("shot", out, flush=True)

    scratch = tempfile.mkdtemp(prefix="pad1759-")
    project = P._project(scratch)
    BM.new_blocks_mode(project, "KAIJU RAMPS", example="ramps")
    proc, url = S._serve(repo, scratch, project)
    try:
        def run(page):
            time.sleep(4)
            P._hide_log(page)
            page.locator(".modes-list .hd button", has_text="New").first.click()
            time.sleep(1)
            page.locator('.nmw-tile[data-kind="video"]').first.click()
            time.sleep(0.8)
            page.locator(".nmw-looks button", has_text="Detailed").first.click()
            time.sleep(0.6)
            page.locator('.nmw-starter[data-starter="lakeside-gallery"]').first.click()
            time.sleep(1.5)                                   # the painted previews load
            shot(page, "video-modes-wizard")
            page.locator('.nmw-starter[data-starter="night-harbour"]').first.click()
            time.sleep(0.6)
            page.locator(".nmw-foot button, .modal-foot button, .nmw button", has_text="Make it").last.click()
            P._wait(url, "vmodes", lambda s: s.get("slug") and s.get("pictures") is not None, "the new video mode")
            time.sleep(3)
            P._hide_log(page)
            look = page.locator(".vm-starter-look").first.get_attribute("data-look")
            if look != "detailed":
                raise SystemExit("the mode was made in the %r look, not detailed" % look)
            page.mouse.move(1490, 300)                         # no hover tip over the shot
            time.sleep(0.8)
            shot(page, "video-modes-page")
        S._shoot(url, run)
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
