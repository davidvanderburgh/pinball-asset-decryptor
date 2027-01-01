"""PAD-2759 proof shots: the Auto loudness balancing window, and how its bars move.

    python scripts/shot_pad2759.py <repo to run> <out dir> --prefix before|after [--mfr jjp] [--light] [--motion]
                                   [--many N] [--name balance-window] [--size WxH]

Serves <repo> on scratch settings with a scratch project of made-up sounds, each with a replacement: one stock sound is so
quiet that its file stops short, one file is silent.  Everything is really measured.  --motion records the GIF (measure,
Auto balance loudness, Undo balancing).  Nothing is built and nothing talks to a machine.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot  # noqa: E402
from shot_pad2758 import Film, arg  # noqa: E402

#: (the sound, its replacement, the stock sound's peak in dBFS)
SOUNDS = (("Main theme", "City at night.wav", -9), ("Shop music", "Neon market.wav", -14), ("Jackpot", "orch jack.wav", -4),
          ("Multiball", "Rooftop chase.wav", -6), ("Super jackpot", "brass hit.wav", -3), ("Attract loop", "Slow rain.wav", -32),
          ("Ball saved", "nice save.wav", -11), ("Skill shot", "ping.wav", -16), ("Mode start", "Here we go.wav", -7),
          ("Mode total", "tally.wav", -12), ("Bonus count", "Coins.wav", -19), ("Extra ball", "one more.wav", -5),
          ("Tilt", "nothing.wav", -10), ("High score", "Crown.wav", -8), ("Match", "drum roll.wav", -15),
          ("Game over", "Last train.wav", -21))


def sound(path, db, seed, seconds=3.0):
    import numpy as np
    rng = np.random.default_rng(seed)
    t = np.arange(int(44100 * seconds)) / 44100
    f = 110 * 2 ** (seed % 24 / 12)
    x = (np.sin(2 * np.pi * f * t) + .5 * np.sin(3 * np.pi * f * t) + .2 * rng.standard_normal(len(t))) * (
        .5 + .5 * np.sin(np.pi * t) ** 2)
    x = x * 0 if db is None else x / abs(x).max() * 10 ** (db / 20)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, 44100, 0, "NONE", ""))
        w.writeframes((x * 32767).astype("<i2").tobytes())


def main():
    import random
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, mfr, motion, many = arg("--prefix", "after"), arg("--mfr", "stern"), "--motion" in sys.argv, int(arg("--many", 0))
    name = arg("--name", "balance-window")
    w, h = (int(v) for v in arg("--size", "1400x1000").split("x"))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2759-", dir="C:/tmp/PAD-2759" if os.path.isdir("C:/tmp/PAD-2759") else None)
    project = os.path.join(scratch, "proj")
    sounds = list(SOUNDS)
    if many:
        r = random.Random(4)
        sounds = [("Sound %d" % i, "take %03d.wav" % i, -34 if i == 40 else -31 if i == 133 else -r.randint(3, 22)) for i in range(1, many + 1)]
    staged = {}
    for i, (what, mine, db) in enumerate(sounds, 1):
        rel = "audio/idx%04d - %s.wav" % (i, what)
        sound(os.path.join(project, rel), db, i, 1.0 if many else 3.0)
        staged[rel] = os.path.join(scratch, "mine", mine)
        sound(staged[rel], None if mine == "nothing.wav" else -3 - i % 9, i + 7, 1.0 if many else 3.0)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": staged}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: {"extract_output": project, "write_assets": project}}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.path.insert(0, %r)\nfrom pinball_decryptor.webui import host\n"
                "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n" % repo)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": w, "height": h}, reduced_motion="no-preference")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1" if motion else url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            if "--light" in sys.argv:
                api("ui.set_theme", "light")
            api("ui.pick_manufacturer", mfr)
            time.sleep(1)
            if mfr == "stern":
                api("ui.set_era", "spike2")
                time.sleep(1)
            api("ui.select_tab", "audio")
            page.get_by_text(sounds[0][0]).first.wait_for(timeout=20000)
            time.sleep(3)
            page.get_by_role("button", name="Audio balancing…").click()
            page.get_by_text("Auto loudness balancing…").click()
            modal = page.locator(".modal").last
            modal.wait_for()
            time.sleep(1)
            press = lambda n: modal.get_by_role("button", name=n).click()       # noqa: E731
            go = modal.get_by_role("button", name="Auto balance loudness")

            def pick():
                press("Set ideal balancing point")
                page.get_by_text("Automatic: PAD picks the file").click()

            if not motion:
                pick()
                page.wait_for_function("() => [...document.querySelectorAll('.modal button')].some((b) => "
                                       "b.textContent.includes('Auto balance loudness') && !b.disabled)", timeout=120000)
                time.sleep(1)
                if "--measured" in sys.argv:
                    page.screenshot(path=os.path.join(out, "%s_%s-measured.png" % (prefix, name)))
                go.click()
                modal.get_by_text("Balanced ").wait_for(timeout=60000)
                time.sleep(1.5)
                if "--point" in sys.argv:
                    page.locator(".lb-col").nth(int(arg("--point"))).hover()
                    time.sleep(.3)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
            else:
                box = modal.bounding_box()
                f = Film(page, {"x": box["x"] - 4, "y": max(0, box["y"] - 130), "width": box["width"] + 8,
                                "height": min(h - max(0, box["y"] - 130), box["height"] + 260)})
                f.roll(.5)
                pick()
                end = time.time() + 60
                while go.is_disabled() and time.time() < end:
                    f.snap()
                f.roll(1.5)
                go.click()
                while not modal.get_by_text("Balanced ").count() and time.time() < end:
                    f.snap()
                f.roll(2.6)
                press("Undo balancing")
                f.roll(2)
                f.save(os.path.join(out, "after_%s-motion.gif" % name), 760)
            print("page errors:", errors, "window", modal.bounding_box(), flush=True)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
