"""PAD-1764 proof shot: the Co-op Play row's help on the Service menu tab, plain wording.

    python scripts/shot_pad1764_svcmenu.py <repo> <out_dir> <before|after>

A scratch Godzilla LE 1.16 project with co-op play on and its service-menu row unticked, so the row shows its help (and HANDICAP, so the tab has a
page to draw). The Co-op Play row is clicked so its help shows. before (main): the dense help. after: the plain one.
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

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    repo, out_dir, kind = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    scratch = tempfile.mkdtemp(prefix="pad1764-")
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
            end = time.time() + 180
            s = {}
            while time.time() < end:
                s = webui_shot.state(url).get("svcmenu") or {}
                if s.get("menu") or s.get("why"):
                    break
                time.sleep(1)
            print("why:", s.get("why"), flush=True)
            for r in s.get("rows") or []:
                if r.get("key") == "coop_play":
                    print("coop where:", r.get("where"), "| note:", r.get("note"), flush=True)
            time.sleep(1.5)
            rows = page.locator(".sm-row", has_text="Co-op Play")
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
