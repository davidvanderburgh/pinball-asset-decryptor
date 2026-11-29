"""PAD-1668 proof shot: the operator's VIDEO MODES row in the Service menu tab.

    python scripts/shot_pad1668_svcmenu.py <repo> <out_dir> <before|after>

A scratch Godzilla LE 1.16 project carrying the video mode SCOOP RAID and the blocks mode VIDEO SCOOP
(scripts/pad1668_project.py), HANDICAP ticked so the tab has a page to draw. before (main): no row for video modes.
after: the Video Modes row (Off / Short / Normal / Long, on the card because the project has a video mode), selected.
Writes <out_dir>/<kind>_service_menu.png. Playwright + the installed Edge (webui_shot.py).
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import webui_shot  # noqa: E402
import pad1668_project as P  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    repo, out_dir, kind = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    scratch = tempfile.mkdtemp(prefix="pad1668m-")
    project = os.path.join(scratch, "Godzilla LE project")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"handicap": {"on": True}}, f)
    P.make(project)
    import shutil
    shutil.rmtree(os.path.join(project, "modes", P.BLOCKS), ignore_errors=True)   # the video mode is what counts
    try:
        from pinball_decryptor.plugins.stern import video_mode_build as VMB
        VMB.refresh(project)
    except Exception as e:                        # noqa: BLE001
        print("video mode not built:", e)
    proc, url = S._serve(repo, scratch, project)
    try:
        def shots(page):
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            end = time.time() + 180
            s = {}
            while time.time() < end:
                s = webui_shot.state(url).get("svcmenu") or {}
                if s.get("menu") or s.get("why"):
                    break
                time.sleep(1)
            print("why:", s.get("why"), "refused:", (s.get("menu") or {}).get("refused"), flush=True)
            time.sleep(1.5)
            rows = page.locator(".sm-row", has_text="Video Modes")
            if rows.count():
                rows.first.scroll_into_view_if_needed()
                rows.first.click()
                time.sleep(0.5)
            out = os.path.join(out_dir, "%s_service_menu.png" % kind)
            page.screenshot(path=out)
            print("shot", out, flush=True)
        S._shoot(url, shots, height=1100)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
