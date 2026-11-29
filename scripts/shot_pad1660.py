"""PAD-1660 proof shots: Write's change list for a project holding a video mode.

    python scripts/shot_pad1660.py <out dir> --tag before|after

Serves THIS tree's app (webui_shot.REPO) on a scratch project of Godzilla LE 1.16's card holding the worked example,
Night Harbour (scripts/vm_demo_art.py, original placeholder art), and shoots the Write tab: before, a video mode was not
put on the card and the list did not name it; after, it is named with what goes on the card. Also the Modes tab's list
(the video mode once, not a second time as a code mode).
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

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    out = os.path.abspath(sys.argv[1])
    tag = sys.argv[sys.argv.index("--tag") + 1]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1660shot-")
    project = os.path.join(scratch, "Godzilla LE 1.16 Extract")
    md = os.path.join(project, "modes", "night_harbour")
    os.makedirs(md)
    vm_demo_art.make_mode(md)
    vm_demo_art.make_media(md)
    open(os.path.join(project, ".checksums.md5"), "w").close()      # an Extract folder with nothing changed in it
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16"}, f)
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
            pg.screenshot(path=os.path.join(out, "%s_write.png" % tag))
            st = webui_shot.state(url).get("write") or {}
            with open(os.path.join(out, "%s_write.json" % tag), "w", encoding="utf-8") as f:
                json.dump(st, f, indent=1, default=str)
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(4)
            pg.screenshot(path=os.path.join(out, "%s_modes.png" % tag))
            b.close()
    finally:
        proc.terminate()
    if "--keep" in sys.argv:
        print("kept", project)
    else:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
