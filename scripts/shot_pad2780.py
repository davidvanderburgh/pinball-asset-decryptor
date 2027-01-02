"""PAD-2780 proof shots: the Mix desk, with a medley of three songs and a spoken line over the first join.

    python scripts/shot_pad2780.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project.  Both: the Replace Audio tab with a sound's right-click menu open.
After: the window, and <out>/after_mix-desk-motion.gif at real speed: the play head, a part and the line over it being dragged.
"""
import io
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1916 import SONGS, tone  # noqa: E402
from shot_pad2286 import LAUNCHER, W  # noqa: E402

NAMES = ("Night drive.wav", "Slow burn.wav", "Last ball.wav")
LINE = "Ladies and gentlemen, the jackpot is lit!"


def tune(path, seconds, beat, notes, level, rate=44100, seed=1):
    """A little song of its own: a bass drum, a bass line and a lead, *beat* beats a minute."""
    import numpy as np
    rng, n = np.random.default_rng(seed), int(seconds * rate)
    t, out, step = np.arange(n) / rate, np.zeros((n, 2)), 60.0 / beat
    for k in range(int(seconds / step) + 1):
        a = int(k * step * rate)
        u = t[:max(0, min(n - a, int(step * rate)))]
        if not len(u):
            break
        drum = np.sin(2 * np.pi * (50 * u + 9 * (1 - np.exp(-u * 30)))) * np.exp(-u * 9)
        snare = rng.normal(0, .35, len(u)) * np.exp(-u * 22) * (k % 2)
        f = notes[(k // 4) % len(notes)]
        bass = np.sign(np.sin(2 * np.pi * f / 2 * u)) * .25 * np.exp(-u * 3)
        g = f * (2, 2.5, 3, 4)[(k * 7 + k // 3) % 4]
        lead = (np.sin(2 * np.pi * g * u) + .4 * np.sin(4 * np.pi * g * u)) * .3 * np.exp(-u * 4)
        out[a:a + len(u), 0] += drum + snare + bass + lead * .6
        out[a:a + len(u), 1] += drum + snare * .8 + bass + lead
    out *= 10 ** (level / 20.0) / np.abs(out).max()
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((out * 32767).astype("<i2").tobytes())


def sounds(folder):
    """Three songs of different loudness and rate, and a line spoken by this PC: their paths."""
    os.makedirs(folder, exist_ok=True)
    paths = [os.path.join(folder, n) for n in NAMES] + [os.path.join(folder, "Jackpot line.wav")]
    tune(paths[0], 62, 124, (110, 110, 82.4, 98), -3, 44100, 1)
    tune(paths[1], 48, 84, (73.4, 98, 110, 82.4), -14, 48000, 2)
    tune(paths[2], 55, 150, (130.8, 98, 110, 87.3), -7, 44100, 3)
    subprocess.run(["powershell", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Speech; $s = New-Object "
                    "System.Speech.Synthesis.SpeechSynthesizer; $s.SetOutputToWaveFile('%s'); $s.Speak('%s'); $s.Dispose()"
                    % (paths[3], LINE)], check=True)
    return paths


def medley(paths):
    """The recipe of the ticket: three songs with crossfades, and the line over the first join."""
    with wave.open(paths[3]) as w:
        line = w.getnframes() / w.getframerate()
    return {"v": 1, "parts": [
        {"id": 1, "source": paths[0], "start": 8.0, "end": 24.0, "gain": 0, "fade_in": 1.0, "fade_out": 0, "join": "cut", "fade": 2},
        {"id": 2, "source": paths[1], "start": 4.0, "end": 20.0, "gain": 9, "fade_in": 0, "fade_out": 0, "join": "fade", "fade": 2},
        {"id": 3, "source": paths[2], "start": 12.0, "end": 27.0, "gain": 2, "fade_in": 0, "fade_out": 3.0, "join": "fade", "fade": 3}],
        "over": [{"id": 4, "source": paths[3], "start": 0, "end": line, "at": 13.5, "gain": 3, "fade_in": 0, "fade_out": 0, "duck": 12}]}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2780-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):
        tone(os.path.join(project, rel), 45 if not k else 6, -10, 196 + 30 * k)
    checksums.generate_checksums(project)
    mine = sounds(os.path.join(scratch, "mine"))
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {SONGS[0]: mine[0]}}, f)
    if prefix == "after":
        from pinball_decryptor.core import mix_desk
        mix_desk.save_draft(project, SONGS[0], medley(mine))
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
                                     ).new_page(viewport={"width": W, "height": 1040})
            page.set_default_timeout(15000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: m.type == "error" and errors.append(m.text))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            page.wait_for_selector("text=idx0003.wav", timeout=30000)
            time.sleep(2)
            row = page.locator(".aud-tbl").get_by_text("idx0003.wav").first
            row.click()
            time.sleep(1.5)
            row.click(button="right")
            time.sleep(.6)
            page.screenshot(path=os.path.join(out, "%s_replace-audio.png" % prefix))
            if prefix == "after":
                page.get_by_text("Mix desk…").last.click()
                page.wait_for_selector(".mxd-block >> nth=3", timeout=30000)
                time.sleep(2.5)
                modal = page.locator(".mxd-modal")
                page.locator(".mxd-block.on-top").click()
                modal.get_by_role("button", name="Play", exact=True).wait_for()
                page.locator(".mxd-ruler").click(position={"x": page.locator(".mxd-ruler").bounding_box()["width"] * 12 / 45, "y": 8})
                modal.get_by_role("button", name="Play", exact=True).click()
                time.sleep(3)
                page.screenshot(path=os.path.join(out, "after_mix-desk.png"))
                film(page, modal, out)
                modal.get_by_role("button", name="Use in this slot").click()
                page.wait_for_selector("text=(mix).wav")
                time.sleep(1.5)
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    made = json.load(f)["audio"][SONGS[0]]
                with wave.open(made) as w:
                    print(made, w.getnframes() / w.getframerate(), "s", w.getframerate())
                row.click(button="right")
                page.get_by_text("Mix desk…").last.click()
                page.wait_for_selector(".mxd-block >> nth=3")
                time.sleep(2)
                print("opened again on", page.locator(".mxd-block .mxd-name").all_inner_texts())
                page.screenshot(path=os.path.join(out, "again.png"))
                modal.get_by_role("button", name="Start over").click()
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "empty.png"))
            print("page errors:", errors)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def film(page, modal, out):
    box = modal.bounding_box()
    clip = {"x": box["x"] - 12, "y": box["y"] - 12, "width": box["width"] + 24, "height": box["height"] + 24}
    frames, t0 = [], time.time()

    def grab(seconds=0):
        end = time.time() + seconds
        while True:
            frames.append((time.time() - t0, page.screenshot(clip=clip)))
            if time.time() >= end:
                return

    def drag(what, by, steps=22):
        b = what.bounding_box()
        x, y = b["x"] + min(40, b["width"] / 2), b["y"] + b["height"] * .7
        page.mouse.move(x, y)
        page.mouse.down()
        for i in range(1, steps + 1):
            page.mouse.move(x + by * i / steps, y)
            grab()
        page.mouse.up()
    wide = page.locator(".mxd-time").bounding_box()["width"]
    grab(2)
    drag(page.locator(".mxd-block.on-top"), wide * .12)
    grab(1.5)
    drag(page.locator(".mxd-block.on-top"), -wide * .12)
    grab(1.2)
    drag(page.locator(".mxd-block.in-row").nth(2), -wide * .45)
    grab(2)
    modal.get_by_role("button", name="Undo").click()
    grab(1.5)
    from PIL import Image
    pics = [Image.open(io.BytesIO(b)).convert("RGB") for _t, b in frames]
    small = [im.resize((960, round(im.height * 960 / im.width)), Image.LANCZOS).quantize(128) for im in pics]
    times = [t for t, _b in frames] + [frames[-1][0] + .1]
    small[0].save(os.path.join(out, "after_mix-desk-motion.gif"), save_all=True, append_images=small[1:], loop=0, optimize=True,
                  duration=[max(20, round((b - a) * 1000)) for a, b in zip(times, times[1:])])
    print("gif", len(frames), "frames", os.path.getsize(os.path.join(out, "after_mix-desk-motion.gif")) >> 10, "KB")


if __name__ == "__main__":
    main()
