"""PAD-2693 proof shots: a song with two files in the project, one of them replaced, on the Expression lights tab.

    python scripts/shot_pad2693.py <repo> <out_dir> before|after

Serves <repo> on a scratch project of a Fallout LE 0.83 extract (PAD2643_PROJECT, its audio/ hard-linked, never
written): music_cat38_0000 is there twice, and the bare one has a replacement (a made-up beat). Opens a show for it
and prints which file the page plays. Writes <when>_lights-song.png and <when>_lights-song-list.png.
"""
import json
import math
import os
import shutil
import site
import struct
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2643 as S  # noqa: E402
import webui_shot  # noqa: E402

SONG = "music_cat38_0000"
SLOT = -((38 << 16) + 1)


def _beat(path, secs=150, rate=22050):
    """A two-a-second beat whose loudness climbs in blocks, so its waveform is plainly not the game's song."""
    bar = [[int(24000 * g * math.exp(-t / 1800.0) * math.sin(t * 0.03)) for t in range(rate // 2)]
           for g in (0.15, 0.4, 0.7, 1.0)]
    packed = [struct.pack("<%dh" % len(b), *b) for b in bar]
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        for i in range(secs * 2):
            w.writeframes(packed[i // 20 % 4])


def main():
    repo, out_dir, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    base = os.path.splitdrive(S.PROJECT)[0] + os.sep + "PAD-2693"
    os.makedirs(base, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    project = os.path.join(scratch, "Fallout")
    os.makedirs(os.path.join(project, "audio"))
    for name in os.listdir(os.path.join(S.PROJECT, "audio")):       # the music banks' songs are enough
        if name.startswith("music_cat"):
            os.link(os.path.join(S.PROJECT, "audio", name), os.path.join(project, "audio", name))
    sys.path.insert(0, repo)
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(project, S.CARD)
    bare = os.path.join(project, "audio", SONG + ".wav")
    os.link(bare, os.path.join(project, "audio", SONG + " - Yellow Rose of Texas.wav"))
    mine = os.path.join(scratch, "Working for the Man.wav")
    _beat(mine)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S.LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_input": S.CARD, "extract_output": project, "write_assets": project}}}, f)
    staged_changes.save(project, {"audio": {"audio/" + SONG + ".wav": mine}})
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    lights = lambda: webui_shot.state(url).get("lights") or {}  # noqa: E731
    from playwright.sync_api import sync_playwright

    def until(ok, secs):
        end = time.time() + secs
        while time.time() < end and not ok():
            time.sleep(0.5)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport={"width": 1600, "height": 950}).new_page()
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "audio")
            until(lambda: (webui_shot.state(url).get("audio") or {}).get("rows"), 60)
            api("ui.select_tab", "lights")
            until(lambda: not lights().get("reading") and any(x["slot"] == SLOT for x in lights().get("songs") or []),
                  90)
            print("new show", api("lights.new_show", "blank", SLOT), flush=True)
            time.sleep(4)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            rows = [x for x in lights().get("songs") or [] if x["slot"] == SLOT]
            for x in rows:
                print("row", x["rel"], "| replaced", x["replaced"], "| plays", os.path.basename(x["path"]), flush=True)
            page.screenshot(path=os.path.join(out_dir, "%s_lights-song.png" % when))
            page.get_by_label("Plays with").first.click()
            page.keyboard.type("cat38_0000")
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out_dir, "%s_lights-song-list.png" % when))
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
