"""PAD-1673 GUI shot: the Video modes tab's "Pack for the machine" card with Stern Spike 3 picked and its cost checked.

    python scripts/shot_pad1673.py <project with modes/night_harbour> <out.png> [pack|inspector]

pack: the "Pack for the machine" card with Spike 3 picked; inspector: the boat picture's inspector (its sharper art).

Served headless from THIS tree (scripts/webui_shot.py) on a scratch copy of the project, muted, no rig; the card is
shot with Playwright (Edge). Run from a main export for the before shot.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402

from proof_pad1030_rig import LAUNCHER  # noqa: E402  (the web host, as every rig serves it)

def main():
    src, png = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    scratch = tempfile.mkdtemp(prefix="pad1673shot-")
    project = os.path.join(scratch, os.path.basename(src))
    shutil.copytree(src, project)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "1",
           "PAD_UI_NO_PREREQS": "1", "PAD_LABEL": "PAD-1673", "PAD_HIDDEN": "1", "PAD_AUDIO": "0",
           "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1500, "height": 1100})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "vmodes")
            t0 = time.time()
            while time.time() - t0 < 60 and not (webui_shot.state(url).get("vmodes") or {}).get("modes"):
                time.sleep(0.5)
            webui_shot.api(url, "vmodes.select", "night_harbour")
            time.sleep(2)
            if len(sys.argv) > 3 and sys.argv[3] == "inspector":
                pg.locator(".vm-grid >> text=boat").first.click()
                pg.mouse.move(2, 2)                  # no tooltip over the shot
                time.sleep(2)
                card = pg.locator(".vm-insp").first
                card.scroll_into_view_if_needed()
                time.sleep(1)
                card.screenshot(path=png)
                b.close()
                print("shot", png)
                return
            webui_shot.api(url, "vmodes.set_machine", "spike3")
            time.sleep(1)
            webui_shot.api(url, "vmodes.pack", False)
            t0 = time.time()
            while time.time() - t0 < 120 and not (webui_shot.state(url).get("vmodes") or {}).get("report"):
                time.sleep(0.5)
            time.sleep(2)
            card = pg.locator(".vm-pack").first
            card.scroll_into_view_if_needed()
            time.sleep(1)
            card.screenshot(path=png)
            b.close()
    finally:
        proc.terminate()
    print("shot", png)


if __name__ == "__main__":
    main()
