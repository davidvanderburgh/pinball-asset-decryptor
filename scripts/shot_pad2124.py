"""PAD-2124 proof shots: the Audio tab's loudness controls on a maker other than Stern (JJP).

    python scripts/shot_pad2124.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (JJP) with a scratch project: three stock sounds and a
replacement for each, mixed at clearly different levels. Picks the first sound and shoots
<prefix>_audio_tab.png (after: the Level column, the Loudness row with Audio balancing... and
the Audio profile strip) and, after only, after_advanced.png (the Advanced dialog with only its
Replacement loudness row). Nothing is built and nothing talks to a machine.
"""
import json
import math
import os
import re
import site
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1400, 900
SOUNDS = ("sound/music/main_theme.wav", "sound/speech/jackpot.wav", "sound/sfx/pop_bumper.wav")
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def tone(path, seconds, db, freq=220.0, rate=44100, stereo=True):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    amp = 32767 * 10 ** (db / 20.0)
    n = int(seconds * rate)
    with wave.open(path, "wb") as w:
        w.setnchannels(2 if stereo else 1)
        w.setsampwidth(2)
        w.setframerate(rate)
        out = bytearray()
        for i in range(n):
            t = i / rate
            v = (math.sin(2 * math.pi * freq * t) + 0.5 * math.sin(2 * math.pi * freq * 1.5 * t)) / 1.5
            s = int(max(-32767, min(32767, v * amp)))
            out += struct.pack("<hh", s, s) if stereo else struct.pack("<h", s)
        w.writeframes(bytes(out))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2124-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SOUNDS):
        tone(os.path.join(project, rel), (20, 1.5, 0.8)[k], (-10, -6, -12)[k], 200 + 90 * k, stereo=k == 0)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine")
    own = {}
    for k, rel in enumerate(SOUNDS):
        f = os.path.join(mine, "%s (mine).wav" % os.path.splitext(os.path.basename(rel))[0])
        tone(f, (20, 1.5, 0.8)[k], (-24, -2, -18)[k], 180 + 70 * k)
        own[rel] = f
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": own, "audio_levels": {SOUNDS[1]: -3}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {"jjp": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    shot = lambda page, name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "jjp")
            time.sleep(1)
            api("ui.select_tab", "audio")
            time.sleep(6)
            api("audio.select", [SOUNDS[1]])
            time.sleep(2)
            shot(page, "audio_tab")
            if prefix == "after":
                page.get_by_role("button", name=re.compile(r"^Advanced")).first.click()
                time.sleep(1.5)
                shot(page, "advanced")
            if errors:
                print("PAGE ERRORS:", errors)
                return 1
    finally:
        proc.terminate()
    print("shots in", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
