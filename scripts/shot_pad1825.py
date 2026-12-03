"""PAD-1825 proof shots: the Emulate Stern tab with Godzilla LE 1.16 picked, showing a finished replay's check.

    python scripts/shot_pad1825.py <repo> <out dir> [--prefix before|after] [--logs <pad_logs folder or zip>]
                                   [--report <replay base folder>]

Serves <repo> headless on a scratch settings.json and shoots <prefix>_replay_report.png. With --logs (the after
shot) the Replay a machine game card reads that USB stick's logs first; with --report it also shows the divergence
check of a finished replay (a folder holding rec/ and out/, as the card leaves them).
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1674 import LAUNCHER, _arg  # noqa: E402

UPDATE = "D:/Pinball/images/Stern/spike2/godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    logs = _arg("--logs", "")
    rep = _arg("--report", "")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1825shot-")
    launcher = os.path.join(scratch, "launch1825.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes, "theme": "dark",
                   "manufacturers": {"stern": {"extract_input": UPDATE, "extract_output": os.path.join(scratch, "o")}}},
                  f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp,
           "PAD_UI_NO_PREREQS": "1", "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1300})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "emulate")
            webui_shot.api(url, "ui.set", "emulate", "card", UPDATE)
            if logs:
                webui_shot.api(url, "emulate.mreplay_pick", logs)
                time.sleep(3)
            if rep:
                webui_shot.api(url, "emulate.mreplay_show_report", rep)
            time.sleep(3)
            # the card sits below the fold of the tab's scrolling panel: shoot it alone (Playwright scrolls it in)
            head = pg.locator("span.h2", has_text="Replay a machine game").first
            card = head.locator("xpath=ancestor::*[contains(@class,'card')][1]")
            card.screenshot(path=os.path.join(out, "%s_replay_report.png" % prefix))
            print("shot", prefix)
            b.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
