"""PAD-2161 proof shot: the Audio tab with a replacement longer than the sound it replaces.

    python scripts/shot_pad2161.py <repo> <out_png> <case>

<case> is jjp, spike1, sam or pf (Chicago Gaming's Pulp Fiction).  Serves <repo> with that
maker picked and a scratch project holding one 1 s stock sound with a 3 s replacement
assigned, selects that row and shoots the tab: the Replacement pane shows whether the Write
cuts it ("trimmed" mark) and the options show the Trim / Cut boxes and the Full column.

Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""

CASES = {
    #  case: (manufacturer, era, sound path in the project, extra files)
    "jjp": ("jjp", None, "sound/sfx/stock_cue.wav", ()),
    "spike1": ("stern", "spike1", "audio/idx0042.wav", ()),
    "sam": ("stern", "sam", "audio/idx0042.wav", ()),
    "pf": ("cgc", None, "data/pfsfx/stock_cue.wav", ("data/pfsfx.bnk",)),
}


def _tone(path, secs, hz):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rate = 44100
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * hz * i / rate)
                                   * (1 - i / (secs * rate))))
            for i in range(int(secs * rate))))


def main():
    repo, out, case = sys.argv[1:4]
    mfr, era, rel, extra = CASES[case]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2161-")
    project = os.path.join(scratch, case + "_project")
    _tone(os.path.join(project, rel), 1.0, 440)
    for e in extra:
        p = os.path.join(project, e)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").close()
    rep = os.path.join(scratch, "longer_replacement.wav")
    _tone(rep, 3.0, 660)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {rel: rep}}, f)
    launcher = os.path.join(scratch, "launch2161.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    m = {"extract_output": project, "write_assets": project}
    if era:
        m["era"] = era
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: m}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1600, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", mfr)
            time.sleep(1)
            if era:
                webui_shot.api(url, "ui.set_era", era)
                time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "audio")
            time.sleep(2)
            webui_shot.api(url, "audio.scan")
            time.sleep(5)
            got_it = page.locator("button:has-text('Got it')")
            if got_it.count():
                got_it.first.click()
            webui_shot.api(url, "audio.select", [rel])
            time.sleep(10)
            page.screenshot(path=out)
            print("shot", out, "| page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
