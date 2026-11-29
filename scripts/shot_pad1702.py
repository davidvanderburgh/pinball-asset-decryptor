"""PAD-1702 proof shots: deleting a video mode on the Video modes tab.

    python scripts/shot_pad1702.py <repo> <out dir> <prefix>

Serves <repo> on a scratch Godzilla project with two video modes and shoots (1500 x 1000, Edge):

  <prefix>_vmodes.png         the Video modes tab on the second mode (after: its Delete button beside New)
  <prefix>_delete_ask.png     after only: Delete asked, the question naming the mode
  <prefix>_deleted.png        after only: Yes answered, only the first mode left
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
import webui_shot  # noqa: E402


def main():
    repo = os.path.abspath(sys.argv[1])
    out_dir = os.path.abspath(sys.argv[2])
    prefix = sys.argv[3]
    after = prefix == "after"
    os.makedirs(out_dir, exist_ok=True)

    def shot(page, name):
        out = os.path.join(out_dir, "%s_%s.png" % (prefix, name))
        page.screenshot(path=out)
        print("shot", out, flush=True)

    scratch = tempfile.mkdtemp(prefix="pad1702-")
    project = P._project(scratch)
    proc, url = S._serve(repo, scratch, project)
    try:
        def run(page):
            time.sleep(3)
            P._hide_log(page)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            time.sleep(1.5)
            webui_shot.api(url, "vmodes.new_mode", "Kaiju Dodge", None, "night-harbour")
            webui_shot.api(url, "vmodes.new_mode", "Test Mode", None, None)
            time.sleep(2.5)
            P._hide_log(page)
            shot(page, "vmodes")
            if not after:
                return
            page.locator(".vm-page .pagehead button", has_text="Delete").first.click()
            time.sleep(1.5)
            shot(page, "delete_ask")
            page.get_by_role("button", name="Yes").last.click()
            P._wait(url, "vmodes", lambda s: len(s.get("modes") or []) == 1, "the mode gone")
            time.sleep(2)
            shot(page, "deleted")
            left = sorted(os.listdir(os.path.join(project, "modes")))
            print("modes folder now:", left, flush=True)
        S._shoot(url, run)
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
