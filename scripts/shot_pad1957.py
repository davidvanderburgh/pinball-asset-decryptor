"""PAD-1957 proof shots (a copy of shot_pad1916.py): Audio balancing (the report and auto loudness balancing) on the Audio tab.

    python scripts/shot_pad1916.py <repo to run> <out dir> --prefix before|after

Serves <repo> on the PAD-1916 scratch project, with two song slots whose stock sounds are
only 0.3 dB apart (as on a Pro and a Premium, where the pick used to swap between near-tied
files), opens Auto loudness balancing (modes 2 and 3, Type: Music), lets PAD pick the ideal
point and shoots <prefix>_balance_window.png.

Nothing is built and nothing talks to a machine.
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
SONGS = ("audio/idx0003.wav", "audio/idx0004.wav", "audio/idx0005.wav", "audio/idx0006.wav")
SONG_NAMES = ("Main theme", "Multiball", "Wizard mode", "High score")
CALLOUTS = ("audio/idx0001 - Jackpot.wav", "audio/idx0002 - Shoot again.wav")
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import sound_modes as SMo
SMo.offer = lambda project, rels, probe=True: ("", {rel: "" for rel in rels})
import os
from pinball_decryptor.webui.tabs import audio as _A
_A.AudioTab._ask_path = lambda self, mode, key, title, **o: os.environ["PAD1957_REPORT"]
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def tone(path, seconds, db, freq=220.0, rate=22050, stereo=True):
    """A chord at *db* dBFS peak-ish level: a stand-in song."""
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
            v = (math.sin(2 * math.pi * freq * t) + 0.5 * math.sin(2 * math.pi * freq * 1.5 * t)
                 + 0.3 * math.sin(2 * math.pi * freq * 2.01 * t)) / 1.8
            s = int(max(-32767, min(32767, v * amp)))
            out += struct.pack("<hh", s, s) if stereo else struct.pack("<h", s)
        w.writeframes(bytes(out))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1957-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):                 # the stock songs: the game's own mix
        tone(os.path.join(project, rel), 40, (-16, -6, -10, -10.3)[k], 196 + 30 * k)  # two near-tied slots
    for k, rel in enumerate(CALLOUTS):
        tone(os.path.join(project, rel), 1.2, -6, 600 + 100 * k, stereo=False)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine")
    own, slots = {}, {}
    levels = {"Standard": (-3, -20, -1, -9), "Orchestral": (-12, -2, -7, -26), "Retro": (-5, -5, -18, 0)}
    for k, rel in enumerate(SONGS):
        base = SONG_NAMES[k]
        f = os.path.join(mine, "%s (remix).wav" % base)
        tone(f, 40, levels["Standard"][k], 180 + 25 * k)
        own[rel] = f
        for m, style in ((2, "Orchestral"), (3, "Retro")):
            f = os.path.join(mine, "%s %s.wav" % (style, base))
            tone(f, 40, levels[style][k], 150 + 40 * k + 7 * m)
            slots.setdefault(rel, {})[str(m)] = f
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": own, "audio_levels": {SONGS[1]: 3},
                   "sound_modes": {"names": ["Standard", "Orchestral", "Retro"], "slots": slots}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD1957_REPORT": os.path.join(out, "%s_balance_report.csv" % prefix)})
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
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            time.sleep(6)
            api("audio.set_type", "Music")
            time.sleep(1)
            api("audio.select", [SONGS[0]])
            time.sleep(2)
            page.get_by_role("button", name=re.compile(r"^Audio balancing")).first.click()
            time.sleep(1)
            page.get_by_text("Auto loudness balancing…").first.click()
            time.sleep(1.5)
            page.get_by_label(re.compile(r"^Mode 1 ")).first.uncheck()
            time.sleep(0.5)
            page.get_by_role("button", name=re.compile(r"^Set ideal balancing point")).first.click()
            time.sleep(0.7)
            page.get_by_text(re.compile(r"^Automatic")).first.click()
            page.wait_for_selector("text=/Picked because/", timeout=120000)
            time.sleep(0.5)
            shot(page, "balance_window")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
