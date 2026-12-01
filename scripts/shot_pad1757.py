"""PAD-1757 proof shots: the New mode wizard's video starters, and the new starters playing in the app.

    python scripts/shot_pad1757.py <repo> <out dir> <prefix> <starter to pick> [--play <id,id>] [--look <look>]
                                   [--note]

Serves <repo> on a scratch Godzilla project (scripts/shot_pad1670.py's) and shoots, 1500 x 1000 in Edge:

  <prefix>_wizard_video.png     the Modes tab's New mode wizard at its Video mode step, <starter to pick> picked
  <prefix>_play_<id>.png        with --play: each starter named, made from the Video modes tab and played in the
                                app's player on its recorded winning run (tests/data/video_mode/starters), paused
                                well into it, then played out to its verdict (printed beside the native hash)
  <prefix>_vmodes_note.png      with --note: <starter to pick> made from the Video modes tab, its "make it your own"
                                note at the top of the tab (with the Example art switch since PAD-1757)

--look: the look of the example art (PAD-1757's Simple or Detailed): picked on the wizard's switch, and the look the
note and play shots' modes are made in. Left out, nothing is clicked or passed (the code before it has no looks).

Needs Playwright (the user site-packages one, or PAD_PWLIB) and the installed Edge.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad1670 as P  # noqa: E402
import shot_pad232 as S  # noqa: E402


def main():
    repo, out_dir, prefix, pick = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
    play = sys.argv[sys.argv.index("--play") + 1].split(",") if "--play" in sys.argv else []
    look = sys.argv[sys.argv.index("--look") + 1] if "--look" in sys.argv else None
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    scratch = tempfile.mkdtemp(prefix="pad1757-")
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
            page.locator('.nmw-starter[data-starter="%s"]' % pick).first.click()
            time.sleep(0.8)
            if look:
                page.locator(".nmw-looks .seg button", has_text=look.title()).first.click()
                time.sleep(0.8)
            out = os.path.join(out_dir, "%s_wizard_video.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            page.keyboard.press("Escape")
            if "--note" in sys.argv:
                from webui_shot import api
                api(url, "vmodes.new_mode", "My " + pick.replace("-", " ").title(), None, pick, *([look] if look else []))
                api(url, "ui.select_tab", "vmodes")
                time.sleep(4)
                P._hide_log(page)
                out = os.path.join(out_dir, "%s_vmodes_note.png" % prefix)
                page.screenshot(path=out)
                print("shot", out, flush=True)
        S._shoot(url, run)
        if play:
            P.STARTERS = play
            P.LOOK = look
            P._play_shots(url, repo, out_dir, prefix, "")
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
