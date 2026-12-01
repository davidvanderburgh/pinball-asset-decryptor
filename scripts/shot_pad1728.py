"""PAD-1728 proof shots: a video mode in a project for a rig-proven Spike 3 build.

    python scripts/shot_pad1728.py <out dir> --tag before|after [--card <name>] [--title <words>]

shot_pad1672.py's rig on a Spike 3 card: a scratch project holding Night Harbour (scripts/vm_demo_art.py, original
placeholder art) for Star Wars ELG 1.10 (Spike 3), the card a stand-in named as that build (no file) (nothing of the
library is read). Shoots the Modes tab's list and the Write tab: before, both said video modes do not play on Spike 3;
after, the row is a plain video mode and Write takes it. --card transformers_mtmte_le-0_96_0_spike3 --title
Transformers shoots the one library build the rig has not proven (still refused, with its reason).
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import vm_demo_art  # noqa: E402

STEM = "star_wars_elg-1_10_0_spike3"


def main():
    out = os.path.abspath(sys.argv[1])
    tag = sys.argv[sys.argv.index("--tag") + 1]
    os.makedirs(out, exist_ok=True)
    stem = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else STEM
    scratch = tempfile.mkdtemp(prefix="pad1728shot-")
    CARD = os.path.join(scratch, stem + ".Release.8G.sdcard.raw")
    # no file at CARD: a card that is not on this computer is told Spike 3 by Stern's name for it (card_arch), as an
    # empty stand-in would be read as a Spike 2 card by its (missing) partition table
    ver = "%d.%d" % tuple(int(v) for v in stem.split("-")[1].split("_")[:2])
    title = sys.argv[sys.argv.index("--title") + 1] if "--title" in sys.argv else "Star Wars ELG"
    project = os.path.join(scratch, "%s %s Extract" % (title, ver))
    md = os.path.join(project, "modes", "night_harbour")
    os.makedirs(md)
    vm_demo_art.make_mode(md)
    vm_demo_art.make_media(md)
    open(os.path.join(project, ".checksums.md5"), "w").close()      # an Extract folder with nothing changed in it
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": ver}, f)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    # settings of its own (never David's: they would open his own project), as the rig proofs make them
    settings = {"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                "manufacturers": {"stern": {"extract_output": project, "write_assets": project, "write_input": CARD,
                                            "write_output": os.path.join(scratch, "out.raw")}}}
    src = os.path.join(scratch, "settings.json")
    with open(src, "w", encoding="utf-8") as f:
        json.dump(settings, f)
    proc, url = webui_shot.start_server(src, os.path.join(scratch, "srv"),
                                        extra_env={"PYTHONUSERBASE": os.path.expandvars(os.path.join(r"%APPDATA%", "Python")),
                                                   "PAD_UI_NO_PREREQS": "1"})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            pg = b.new_page(viewport={"width": 1440, "height": 900})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1.5)
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(12)                       # the change scan
            try:
                pg.get_by_text("NIGHT HARBOUR (video mode)").first.hover(timeout=5000)
                time.sleep(1.2)                  # the row's whole line
            except Exception as e:               # noqa: BLE001 - the shot without it then
                print("no write row to hover:", e)
            pg.screenshot(path=os.path.join(out, "%s_write.png" % tag))
            st = webui_shot.state(url).get("write") or {}
            with open(os.path.join(out, "%s_write.json" % tag), "w", encoding="utf-8") as f:
                json.dump(st, f, indent=1, default=str)
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(4)
            row = pg.locator("button.li", has_text="NIGHT HARBOUR").first
            try:
                row.hover(timeout=5000)
                time.sleep(1.2)                  # the row's tooltip (the reason)
            except Exception as e:               # noqa: BLE001 - the shot without it then
                print("no row to hover:", e)
            pg.screenshot(path=os.path.join(out, "%s_modes.png" % tag))
            st = webui_shot.state(url).get("modes") or {}
            with open(os.path.join(out, "%s_modes.json" % tag), "w", encoding="utf-8") as f:
                json.dump({k: st.get(k) for k in ("rows", "title_text", "title_note")}, f, indent=1, default=str)
            b.close()
    finally:
        proc.terminate()
    if "--keep" in sys.argv:
        print("kept", project)
    else:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
