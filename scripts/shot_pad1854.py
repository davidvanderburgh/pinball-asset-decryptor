"""PAD-1854 (PR #62) proof shots: the Service menu tab's map and the Co-op & Teams page.

    python scripts/shot_pad1854.py <repo> <out_dir> <before|after>

A scratch Godzilla LE 1.16 project with Handicap and co-op play on. Writes <out_dir>/<kind>_service_menu.png
(the Service menu tab) and <out_dir>/<kind>_coop.png: before (main) the co-op controls on the Modes tab,
after the Play options tab's Co-op & Teams page they moved to. Playwright + the installed Edge (webui_shot.py).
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

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def _wait(url, tab, ok, secs=180):
    end = time.time() + secs
    s = {}
    while time.time() < end:
        s = webui_shot.state(url).get(tab) or {}
        if ok(s):
            break
        time.sleep(1)
    return s


def main():
    repo, out_dir, kind = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    scratch = tempfile.mkdtemp(prefix="pad1854-")
    project = os.path.join(scratch, "Godzilla LE project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"handicap": {"on": True}, "coop_play": {"on": True}}, f)
    proc, url = S._serve(repo, scratch, project)
    try:
        def shots(page):
            webui_shot.api(url, "ui.select_tab", "svcmenu")
            s = _wait(url, "svcmenu", lambda s: s.get("menu") or s.get("why"))
            print("svcmenu why:", s.get("why"), flush=True)
            time.sleep(2)
            out = os.path.join(out_dir, "%s_service_menu.png" % kind)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            if kind == "after":
                webui_shot.api(url, "ui.select_tab", "playopts")
                time.sleep(2)
                webui_shot.api(url, "playopts.open_sub", "coop")
            else:
                webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(4)
            out = os.path.join(out_dir, "%s_coop.png" % kind)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
        S._shoot(url, shots, height=1100)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
