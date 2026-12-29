"""PAD-2676 proof shots: expression light shows saved to a .json file and loaded into another project.

    python scripts/shot_pad2676.py <repo> <out_dir> before|after

Serves <repo> on a scratch Led Zeppelin LE 1.22 project (its card read in place, PAD2676_CARD; one made-up song) with
three shows: one with left and right apart, one of the game's own, one playing a recording. After: "Save to file"
saves every show (the last edit made just before the press, so not yet saved), then a second, empty project of the same
game loads the file through New show, and the shows of the two are compared.
Needs Playwright (the user site-packages one) and the installed Edge. The native file windows are stood in for.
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
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD2676_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
                                          r"\led_zeppelin_le-1_22_0.Release.8G.sdcard.raw")
SONG = "idx0415 - music.wav"
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
from pinball_decryptor.webui import compat
compat.filedialog.asksaveasfilename = lambda **k: %r
compat.filedialog.askopenfilename = lambda **k: %r
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _tune(path, secs, hz=220):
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


def _project(repo, scratch, name, full):
    dst = os.path.join(scratch, name)
    os.makedirs(os.path.join(dst, "audio"))
    _tune(os.path.join(dst, "audio", SONG), 40)
    if repo not in sys.path:
        sys.path.insert(0, repo)
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.core.extract_source import write_extract_source
    from pinball_decryptor.plugins.stern import cab_rec as CR
    from pinball_decryptor.plugins.stern import cab_shows as CS
    write_extract_source(dst, CARD)
    if full:
        ring = [{"name": "SPEAKER %d" % i, "lane": 1, "side": 0, "u": i * 1000 // 12} for i in range(12)]
        CR.save(dst, "Bond ring", "James Bond Pro 1.06", ring,
                CR.pack(25, 12, [bytes((f * 6 + k * 20) % 256 for k in range(36)) for f in range(400)]))
        shows = [
            {"name": "Circles", "slot": 415, "loop": True,
             "blades": [CS.step("sweep_up", 5000, "#ffb000", "#201000"), CS.step("sweep_down", 5000, "#ffb000", "#201000")],
             "speakers": [CS.step("chase_up", 10000, "#00a0ff", "#000018", 120)],
             "speakers_r": [CS.step("chase_down", 10000, "#ff4000", "#180000", 120)]},
            {"name": "Kashmir", "slot": 415, "loop": False, "blades": [CS.game_step(66, 20000)],
             "speakers": [CS.game_step(66, 20000)]},
            {"name": "Bond ring", "slot": None, "loop": True, "blades": [],
             "speakers": [{"fx": "rec", "ms": 10000, "rec": "Bond ring"}]}]
        staged_changes.save(dst, {CS.STAGED_KEY: {"shows": [CS.norm_show(s) for s in shows]}})
    return dst


class App:
    """The app served on *project*, the Expression lights tab read; :meth:`open` shows its page."""
    def __init__(self, repo, scratch, project, file):
        self.dir = tempfile.mkdtemp(prefix="app-", dir=scratch)
        launcher, settings = os.path.join(self.dir, "launch.py"), os.path.join(self.dir, "settings.json")
        with open(launcher, "w", encoding="utf-8") as f:
            f.write(LAUNCHER % (repo, file, file))
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
                "extract_input": CARD, "extract_output": project, "write_assets": project}}}, f)
        self.proc, self.url = webui_shot.start_server(settings, self.dir, app_cmd=[sys.executable, launcher],
                                                      extra_env={"PYTHONPATH": site.getusersitepackages()})
        webui_shot.api(self.url, "ui.pick_manufacturer", "stern")
        time.sleep(1)
        webui_shot.api(self.url, "ui.select_tab", "lights")
        deadline = time.time() + 240
        while time.time() < deadline:
            x = self.lights()
            if not x.get("reading") and x.get("lights") and x.get("songs"):
                break
            time.sleep(1)

    def open(self, p):
        self.browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
        self.page = page = self.browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
        page.goto(self.url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.locator(".xl-list").wait_for()
        time.sleep(1.5)
        for b in page.get_by_role("button", name="Got it").all():
            b.click()
        return self

    def lights(self):
        return webui_shot.state(self.url).get("lights") or {}

    def close(self):
        if hasattr(self, "browser"):
            print("page errors:", self.errors, flush=True)
            self.browser.close()
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except Exception:                                   # noqa: BLE001
            self.proc.kill()


def main():
    repo, out_dir, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    base = r"C:\tmp\PAD-2676"
    os.makedirs(base, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    file = os.path.join(scratch, "Led Zeppelin light shows.json")
    shot = lambda n: os.path.join(out_dir, "%s_%s.png" % (when, n))    # noqa: E731
    from playwright.sync_api import sync_playwright
    first = _project(repo, scratch, "Led Zeppelin", True)
    second = _project(repo, scratch, "Led Zeppelin 2", False)
    from pinball_decryptor.plugins.stern import cab_rec as CR
    from pinball_decryptor.plugins.stern import cab_shows as CS
    apps = []
    try:
        # both copies of the app read the card at the same time: that is most of the wait
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(App, repo, scratch, f, file) for f in ([first, second] if when == "after" else [first])]
        apps = [j.result() for j in jobs]
        with sync_playwright() as p:
            app = apps[0].open(p)
            try:
                page = app.page
                page.get_by_role("button", name="New show").click()
                time.sleep(1)
                page.screenshot(path=shot("expression-lights-new-menu"))
                page.keyboard.press("Escape")
                time.sleep(0.5)
                if when == "after":
                    page.locator(".xl-tl-row").last.locator(".xl-bar").first.click()
                    time.sleep(1)
                    page.locator(".xl-step select").first.select_option(label="Chase up")   # not saved for 350 ms
                    page.get_by_role("button", name="Save to file").click()
                    page.get_by_text("Every show (3)").wait_for()
                    time.sleep(0.6)                                         # the menu fades in
                    page.screenshot(path=shot("expression-lights-list"))
                    page.get_by_text("Every show (3)").click()
                    time.sleep(2)
                    print("file", os.path.getsize(file), flush=True)
                else:
                    page.screenshot(path=shot("expression-lights-list"))
            finally:
                app.close()
            if when == "after":
                app = apps[1].open(p)
                try:
                    app.page.get_by_role("button", name="New show").click()
                    app.page.get_by_text("From a file").click()
                    time.sleep(3)
                    app.page.screenshot(path=shot("expression-lights-loaded"))
                finally:
                    app.close()
                a, b = CS.load(first), CS.load(second)
                print("edit in", a[0]["speakers_r"][0]["fx"], "shows", len(b), "same", a == b, "card text same",
                      CS.cfg_text(a, {415: [77]}, True) == CS.cfg_text(b, {415: [77]}, True), flush=True)
                ra, rb = CR.find(first, "Bond ring"), CR.find(second, "Bond ring")
                print("recording same", open(ra["file"], "rb").read() == open(rb["file"], "rb").read()
                      and ra["places"] == rb["places"], flush=True)
    finally:
        for app in apps:
            app.proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
