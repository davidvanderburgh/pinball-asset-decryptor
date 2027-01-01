"""PAD-2758 proof shots: the EQ window's curve, and how it moves.

    python scripts/shot_pad2758.py <repo to run> <out dir> --prefix before|after [--mfr jjp] [--light] [--motion]
                                   [--extra] [--size WxH]

Serves <repo> on scratch settings with a scratch project: one made-up stock sound with a boomy replacement, and a
sound for the flipper buttons (--extra opens that one, on the Attract tab). --motion records the GIFs (a preset, Match
the stock sound, Play). Nothing is built, nothing talks to a machine and the page's sound is muted.
"""
import json
import os
import re
import site
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot  # noqa: E402
from shot_pr107 import Film as _Film  # noqa: E402

REL = "audio/idx0001 - Main theme.wav"
RATE = 44100


class Film(_Film):
    """The same, with one palette of 255 colours for all its frames: the faint shapes keep theirs."""
    def save(self, path, width=900):
        import io
        from PIL import Image
        ims = [Image.open(io.BytesIO(x)).convert("RGB") for _t, x in self.frames]
        k = min(1, width / ims[0].width)
        ims = [i.resize((int(i.width * k), int(i.height * k)), Image.LANCZOS) for i in ims]
        both = Image.new("RGB", (ims[0].width, ims[0].height * 3))
        for n, i in enumerate((0, len(ims) // 2, -1)):
            both.paste(ims[i], (0, ims[0].height * n))
        pal = both.quantize(255, method=Image.Quantize.MAXCOVERAGE)
        ims = [i.quantize(palette=pal, dither=0) for i in ims]
        ts = [t for t, _x in self.frames]
        ms = [max(20, int((q - p) * 1000)) for p, q in zip(ts, ts[1:])] + [1200]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=ms, loop=0)
        print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", sum(ms), "ms", flush=True)


def sound(path, seconds, boom, top, hiss, seed):
    """A little tune: *boom* dB more in the bass, nothing much above *top* Hz."""
    import numpy as np
    rng = np.random.default_rng(seed)
    n = int(RATE * seconds)
    t = np.arange(n) / RATE
    x = np.zeros(n)
    for i in range(int(seconds * 4)):
        root = (110, 131, 98, 147)[i // 4 % 4]
        s = np.clip(t - i / 4, 0, None)
        env = np.where(t >= i / 4, np.exp(-s * (3 + i % 3)), 0)
        for k in range(1, 50):
            x += env * np.sin(2 * np.pi * root * (1, 1.25, 1.5, 2)[i % 4] * k * s) / k ** 1.1
    F = np.fft.rfft(x / x.std() + hiss * rng.standard_normal(n) * (np.sin(2 * np.pi * 2 * t) > .6))
    f = np.fft.rfftfreq(n, 1 / RATE)
    F *= 10 ** (boom / 20 / (1 + (f / 220) ** 2)) / (1 + (f / top) ** 2)
    x = np.fft.irfft(F, n)
    x *= .5 / abs(x).max()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes((x * 32767).astype("<i2").tobytes())


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix, mfr, motion = arg("--prefix", "after"), arg("--mfr", "stern"), "--motion" in sys.argv
    w, h = (int(v) for v in arg("--size", "1400x900").split("x"))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2758-")
    project = os.path.join(scratch, "proj")
    sound(os.path.join(project, REL), 6, 0, 9000, .25, 1)
    for i in (2, 3):
        sound(os.path.join(project, "audio/idx%04d.wav" % i), 1, 0, 9000, .2, i)
    mine = os.path.join(scratch, "mine", "My theme.wav")
    sound(mine, 6, 9, 5000, .15, 7)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {REL: mine}, "sound_modes": {"attract": [mine]}}, f)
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
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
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
            api("ui.select_tab", "attract" if "--extra" in sys.argv else "audio")
            if "--extra" not in sys.argv:
                page.get_by_text("Main theme").first.wait_for(timeout=20000)
                time.sleep(3)
                api("audio.select", [REL])
            time.sleep(2)
            if "--extra" in sys.argv:       # that tab lists its sounds only with the game's card on the PC: its button alone
                page.evaluate("""async () => {
                  const js = performance.getEntriesByType("resource").map((e) => e.name).find((n) => n.includes("/tabs/audio.js"));
                  const { html, render } = await import(js.replace("/tabs/audio.js", "/vendor/preact-htm.js"));
                  const { FileEq } = await import(js);
                  const box = document.createElement("div"); document.body.append(box);
                  box.style.cssText = "position:fixed;left:45%;top:60%";
                  render(html`<${FileEq} target="@attract:1" own />`, box); }""")
            page.get_by_role("button", name=re.compile(r"^EQ")).first.click(timeout=15000)
            modal = page.locator(".modal").last
            modal.wait_for()
            time.sleep(2)
            preset = lambda name: modal.locator("select").select_option(label=name)     # noqa: E731
            shot = lambda name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
            if not motion:
                preset("Small cabinet speakers")
                time.sleep(2)
                shot(arg("--name", "eq-window"))
                if "--more" in sys.argv:
                    preset("Radio or phone voice")
                    time.sleep(2)
                    shot("eq-heavy")
                    preset("Clear callouts")
                    time.sleep(2)
                    shot("eq-deess")
            else:
                box = modal.bounding_box()
                clip = {"x": box["x"], "y": box["y"], "width": box["width"], "height": min(box["height"], 460)}

                def film(name):
                    f = Film(page, clip)
                    f.out = os.path.join(out, "after_%s-motion.gif" % name)
                    return f
                f = film("eq-preset")
                f.roll(.6)
                for name in ("Small cabinet speakers", "Less boom", "Radio or phone voice"):
                    preset(name)
                    f.roll(1.3)
                modal.get_by_role("button", name="Reset").click()
                f.roll(1.2)
                f.save(f.out, 700)
                time.sleep(1)
                f = film("eq-match")
                f.roll(.8)
                modal.get_by_role("button", name="Match the stock sound").click()
                f.roll(4)
                f.save(f.out, 700)
                time.sleep(1.5)
                f = film("eq-play")
                modal.get_by_role("button", name="Play", exact=True).click()
                f.roll(6)
                f.save(f.out, 700)
            print("page errors:", errors, "window", modal.bounding_box(), flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
