"""PAD-1675 proof shots: video modes on a Spooky game (Scooby-Doo 2025.12.01.09), the Spooky Modes page and the Video
modes editor.

    python scripts/shot_pad1675.py <repo> <out dir> <scratch data dir> [--prefix after|before]

<scratch data dir> holds what both runs open (made once by this branch, so before and after show the same files):

    spooky_modes/scooby_doo-2025.12.01.09/   1_night_harbour.mode + Night Harbour (the plan's worked example, original
                                             placeholder art), built

Serves <repo> headless (PAD_SPOOKY_MODES_DIR at the scratch folder: David's own spooky_modes is never opened) with the
Scooby-Doo update as the selected card, and shoots:

  <prefix>_spooky_modes.png   the Modes tab on Scooby-Doo, Night Harbour's row open (after: its video page and the
                              list's New video mode; before: main reads the row as a form mode and refuses its key)
  <prefix>_vmodes_spooky.png  the Video modes tab as the Modes page leaves it (after: on Scooby-Doo, its place bar;
                              before: main has no Video modes tab on a Spooky game: the page it lands on)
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
from shot_pad1674 import LAUNCHER, _arg, _wait  # noqa: E402

UPDATE = r"D:\Pinball\images\Spooky\v2025.12.01.09.scooby"
LABEL = "scooby_doo-2025.12.01.09"


def make_data(data):
    sys.path.insert(0, os.path.dirname(HERE))
    import pad1675_runs
    pad1675_runs.setup(os.path.join(data, "runs"), LABEL)
    src = os.path.join(data, "runs", "spooky_modes", LABEL)
    dst = os.path.join(data, "spooky_modes", LABEL)
    if not os.path.isdir(dst):
        shutil.copytree(src, dst)


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    data = os.path.abspath(sys.argv[3])
    prefix = _arg("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    if not os.path.isdir(os.path.join(data, "spooky_modes", LABEL)):
        make_data(data)
    scratch = tempfile.mkdtemp(prefix="pad1675shot-")
    modes = os.path.join(scratch, "spooky_modes")
    shutil.copytree(os.path.join(data, "spooky_modes"), modes)
    launcher = os.path.join(scratch, "launch1675.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky", "preview_codes": codes, "theme": "dark",
                   "manufacturers": {"spooky": {"extract_input": UPDATE, "extract_output": os.path.join(scratch, "o")}}}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPOOKY_MODES_DIR": modes, "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_PREREQS": "1", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)

    def shot(pg, name):
        pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print("shot", name)

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "spooky")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "modes")
            _wait(url, "modes", lambda s: ((s.get("spk") or {}).get("modes")), "the Spooky modes", 120)
            webui_shot.api(url, "modes.spk_open", "1_night_harbour.mode")
            time.sleep(3)
            shot(pg, "spooky_modes")
            after = prefix == "after"
            if after:
                webui_shot.api(url, "modes.spk_open_video")
                _wait(url, "vmodes", lambda s: s.get("slug") == "night_harbour" and s.get("pictures"), "Night Harbour")
            else:
                try:
                    webui_shot.api(url, "ui.select_tab", "vmodes")
                except Exception:                                   # noqa: BLE001 - main has no such tab here
                    pass
            time.sleep(3)
            shot(pg, "vmodes_spooky")
            b.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
