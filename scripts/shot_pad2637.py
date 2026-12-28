"""PAD-2637 proof shots: a light show for each song added to a music mode, on the Expression lights tab.
    python scripts/shot_pad2637.py <repo> <out_dir> before|after
Serves <repo> on a scratch project of a Fallout LE 0.83 extract (PAD2637_PROJECT, its audio/ hard-linked, never
written) whose card is read in place (PAD2637_CARD). music_cat03_0001 plays its own file in music mode 1, others in
modes 2 (an MP3) and 3 (a FLAC), and a second file in turn (an M4A). The shots: the song picker open, and the show list.
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

PROJECT = os.environ.get("PAD2637_PROJECT") or r"E:\PAD-2508-cards\fallout"
CARD = os.environ.get("PAD2637_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike3"
                                          r"\fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw")
SLOT = "audio/music_cat03_0001.wav"
KEY = -((3 << 16 | 1) + 1)
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _tune(path, secs, hz):
    """A made-up song: a beat under a note, so the waveform shows something."""
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        out = bytearray()
        for i in range(int(secs * 22050)):
            t = i / 22050.0
            env = (0.25 + 0.75 * math.exp(-6 * (t % 0.5))) * min(1.0, 0.3 + t / secs)
            out += struct.pack("<h", int(20000 * env * math.sin(2 * math.pi * hz * t)))
        w.writeframes(bytes(out))


def _project(repo, scratch):
    dst = os.path.join(scratch, "Fallout")
    os.makedirs(os.path.join(dst, "audio"))
    for name in os.listdir(os.path.join(PROJECT, "audio")):
        if name.startswith("music_cat") or name.startswith("idx000"):
            os.link(os.path.join(PROJECT, "audio", name), os.path.join(dst, "audio", name))
    for name in ("sound_keys.tsv", "sound_requests.tsv"):
        shutil.copy2(os.path.join(PROJECT, name), os.path.join(dst, name))
    mus = os.path.join(scratch, "My music")
    os.makedirs(mus)
    files = {}
    sys.path.insert(0, repo)
    from pinball_decryptor.core.audio import find_ffmpeg
    for name, ext, secs, hz in (("New Vegas", ".mp3", 64, 220), ("Fallout 4", ".flac", 71, 262),
                                ("The TV show", ".m4a", 58, 330)):
        files[name] = os.path.join(mus, name + ext)
        wav = os.path.join(scratch, "tune.wav")
        _tune(wav, secs, hz)
        subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-i", wav, files[name]], check=True)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(dst, CARD)
    from pinball_decryptor.plugins.stern import cab_shows as CS
    shows = [{"name": "The game's song", "slot": KEY, "loop": True, "blades": [CS.step("sweep_up", 1000, "ffb000", "201000")],
              "speakers": [CS.step("pulse", 1000, "ffb000", "201000", rate=500)]}]
    with open(os.path.join(dst, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"sound_modes": {"names": ["The original", "New Vegas", "Fallout 4"],
                                   "slots": {SLOT: {"2": files["New Vegas"], "3": files["Fallout 4"]}},
                                   "turns": {SLOT: [files["The TV show"]]}},
                   "cab_shows": {"shows": shows}}, f)
    return dst


def main():
    repo, out_dir, when = sys.argv[1:4]
    base = os.path.splitdrive(PROJECT)[0] + os.sep + "PAD-2637"
    os.makedirs(base, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    project = _project(repo, scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_input": CARD, "extract_output": project, "write_assets": project}}}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    lights = lambda: webui_shot.state(url).get("lights") or {}  # noqa: E731
    shot = lambda n: os.path.join(out_dir, n)               # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport={"width": 1600, "height": 950}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "lights")
            deadline = time.time() + 60
            while time.time() < deadline:
                x = lights()
                if not x.get("reading") and x.get("lights") and x.get("songs") and x.get("peaks"):
                    break
                time.sleep(1)
            time.sleep(2)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            x = lights()
            print("lights", len(x.get("lights") or []), "why", x.get("why"), flush=True)
            for s in (x.get("songs") or [])[:6]:
                print({k: s[k] for k in s if k not in ("path", "rel")}, flush=True)
            if when == "after":
                for sid, preset in (("%d|2" % KEY, "rainbow"), ("%d|3" % KEY, "fire")):
                    print("new show", api("lights.new_show", preset, sid), flush=True)
                time.sleep(2)
            page.locator(".xl-edit .field.pick").first.click(timeout=8000)
            time.sleep(1)
            page.keyboard.type("cat03_0001")
            time.sleep(1)
            page.screenshot(path=shot("%s_lights-songs-formats.png" % when))
            print("page errors:", errors, flush=True)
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
