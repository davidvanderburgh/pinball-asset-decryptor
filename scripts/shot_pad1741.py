"""PAD-1741 proof shot: the Audio tab's "Cut to the original's length" box (Stern Spike 2).

    python scripts/shot_pad1741.py <repo> <out dir> --prefix before|after [--screen row]

Serves <repo> on a scratch Stern project holding three short tone sounds (idx0100-0102) with a 12 s
replacement assigned to idx0100 (2 s), and shoots the Audio tab with that row picked:
<prefix>_audio.png.  With --prefix after the box is ticked first, so the replacement's preview shows
where it is cut.  Nothing is built.  --screen row (<prefix>_audio_row.png): idx0100 alone is cut
(the right-click tick), and the shot shows its row's mark with its right-click menu open.
"""
import json
import math
import os
import site
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _tone(path, seconds, hz):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    w = wave.open(path, "wb")
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(44100)
    n = int(seconds * 44100)
    frames = bytearray()
    for i in range(n):
        v = int(8000 * math.sin(2 * math.pi * hz * i / 44100.0))
        frames += struct.pack("<hh", v, v)
    w.writeframes(bytes(frames))
    w.close()


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    screen = sys.argv[sys.argv.index("--screen") + 1] if "--screen" in sys.argv else "audio"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1741-")
    project = os.path.join(scratch, "project")
    for i, (sec, hz) in enumerate(((2.0, 440), (1.0, 660), (3.0, 330))):
        _tone(os.path.join(project, "audio", "idx%04d.wav" % (100 + i)), sec, hz)
    song = os.path.join(scratch, "my_song.wav")
    _tone(song, 12.0, 550)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {"audio/idx0100.wav": song}}, f)
    launcher = os.path.join(scratch, "launch1741.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "audio")
            for _ in range(60):
                a = webui_shot.state(url).get("audio") or {}
                if a.get("rows") and not a.get("scanning"):
                    break
                time.sleep(1)
            if screen == "row":
                try:
                    print("cut_one:", api("audio.menu_action", "cut_one", "audio/idx0100.wav"), flush=True)
                except Exception as e:                      # noqa: BLE001 - main has no such tick
                    print("cut_one:", e, flush=True)
            elif prefix == "after":
                print("set_cut:", api("audio.set_cut", True), flush=True)
            time.sleep(1)
            page.locator("text=idx0100.wav").first.click()
            time.sleep(4)
            if screen == "row":
                page.locator("text=idx0100.wav").first.click(button="right")
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "%s_audio_row.png" % prefix))
            else:
                page.mouse.move(5, 5)
                page.screenshot(path=os.path.join(out, "%s_audio.png" % prefix))
            a = webui_shot.state(url).get("audio") or {}
            print("cut:", a.get("cut"), "cut_visible:", a.get("cut_visible"), "| page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
