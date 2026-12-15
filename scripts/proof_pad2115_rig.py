r"""PAD-2115 emulator proof: a Spike 3 card run from the Emulate tab with "apply my replaced assets"
ticked - the project's edits prepared as a set and put into the rig slot's /games overlay, no card
built.

    python scripts/proof_pad2115_rig.py <out dir> <card> <project> --slot N [--secs S]

The app is served from this tree (hidden, muted) on Spike 3 rig slot N with <card> picked and
<project> as the Write folder; the box is ticked and Start pressed. Kept in <out>: session.log
(the app's [emulate] lines and s3run's), tab.png (the tab while the game runs), result.json.
"""
import json
import os
import re
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def say(*a):
    print(*a, flush=True)


def main():
    out, card, project = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                          os.path.abspath(sys.argv[3]))
    slot = sys.argv[sys.argv.index("--slot") + 1]
    secs = int(sys.argv[sys.argv.index("--secs") + 1]) if "--secs" in sys.argv else 150
    os.makedirs(out, exist_ok=True)
    scratch = rig_scratch.make("pad2115rig-")
    launcher = os.path.join(scratch, "launch2115.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card,
                   "manufacturers": {"stern": {"write_assets": project, "extract_output": project,
                                               "extract_input": card}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2115",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env=env)
    slog = os.path.join(scratch, "cfg", "pinball_decryptor", "logs", "session.log")   # the app's log
    result = {"card": card, "slot": slot}

    def log_text():
        try:
            with open(slog, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1250})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "emulate")
            webui_shot.api(url, "ui.set", "emulate", "card", card)
            time.sleep(8)
            webui_shot.api(url, "ui.set", "emulate", "overrides", True)
            time.sleep(2)
            webui_shot.api(url, "emulate.toggle")
            say("started; waiting for the game")
            t0 = time.time()
            while time.time() - t0 < 900:
                if re.search(r"exec /games/game", log_text()):
                    break
                if re.search(r"could not be prepared|nothing was started", log_text()):
                    break
                time.sleep(5)
            time.sleep(secs)
            st = webui_shot.state(url).get("emulate", {}) or {}
            result["running"] = bool(st.get("running") or st.get("up"))
            page.screenshot(path=os.path.join(out, "tab.png"))
            browser.close()
    finally:
        try:
            st = webui_shot.state(url).get("emulate", {}) or {}
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                               # noqa: BLE001
            say("stop:", e)
        proc.terminate()
        text = log_text()
        with open(os.path.join(out, "session.log"), "w", encoding="utf-8") as f:
            f.write(text)
        result["prepared"] = re.findall(r"\[emulate\] (\d+ card file\(s\) will be applied[^\n]*)", text)
        result["put_in"] = re.findall(r"\[s3run\] (/games/[^\n]*put in[^\n]*)", text)
        result["not_put_in"] = re.findall(r"\[s3run\] (/games/[^\n]*NOT[^\n]*)", text)
        result["game_ran"] = "exec /games/game" in text
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        rig_scratch.cleanup()
    ok = result.get("game_ran") and result.get("put_in") and not result.get("not_put_in") \
        and result.get("running")
    say(json.dumps(result, indent=1))
    say("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
