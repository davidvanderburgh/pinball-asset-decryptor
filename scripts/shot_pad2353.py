"""PAD-2353's pictures: a recorded game on the Game timeline page, still and playing.

    python scripts/shot_pad2353.py <repo> <game> <out> [--prefix before] [--name timeline] [--at seconds] [--motion]
                                [--pick words]

<game> is a logs zip, a folder of history files (--file says which one), or "emulator": the newest game the emulator
recorded on this computer, by the page's own button (--pick: the newest whose label has those words). A folder of history files is COPIED to a scratch profile first:
never this computer's own machine history. --motion films the game playing from --at at 1x, then at 8x, as one real
speed GIF."""

import contextlib
import io
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot                                              # noqa: E402
from shot_pr101 import LAUNCHER                                # noqa: E402
from shot_pr107 import Film                                    # noqa: E402

VIEW = {"width": 1500, "height": 1000}


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


@contextlib.contextmanager
def opened(repo, game, file=None, motion="no-preference", pick=None):
    """The timeline page with *game* open: gives (the Playwright page, the app's errors)."""
    scratch = tempfile.mkdtemp(prefix="pad2353-")
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg)
    if os.path.isdir(game):
        shutil.copytree(game, os.path.join(cfg, "machine_history", "a-machine"))
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport=VIEW, reduced_motion=motion).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + ("motion=1" if motion == "no-preference" else ""))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.select_tab", "emulate" if game == "emulator" else "network")
            time.sleep(1)
            if game == "emulator":
                page.get_by_role("button", name="Open an emulator game", exact=True).first.click(timeout=10000)
            elif os.path.isdir(game):
                first = sorted(n for n in os.listdir(game) if n.endswith((".rec", ".cut", ".part")))
                api("network.timeline_open", "a-machine", file or first[-1])
            else:
                api("network.timeline_open_zip", game)
            try:
                page.wait_for_selector(".tl-svg", timeout=20000)
            except Exception:
                tl = (webui_shot.state(url).get("network") or {}).get("tl")
                page.screenshot(path=os.path.join(scratch, "fail.png"))
                print("no timeline:", str(tl)[:300], errors, os.path.join(scratch, "fail.png"), flush=True)
                raise
            if pick:
                games = webui_shot.state(url)["network"]["tl"]["games"]
                api("network.timeline_pick", [g["key"] for g in games if pick in g["label"]][-1])
            time.sleep(1)
            page.mouse.move(2, 2)
            yield page, errors
            browser.close()
    finally:
        proc.kill()


def drag_to(page, seconds):
    """Take the playhead by its handle and drag it to *seconds* (the whole game is shown)."""
    knob = page.locator(".tl-knob")
    lo, hi = (float(knob.get_attribute(a)) for a in ("aria-valuemin", "aria-valuemax"))
    k, svg = knob.bounding_box(), page.locator(".tl-svg").bounding_box()
    y = k["y"] + k["height"] / 2
    page.mouse.move(k["x"] + k["width"] / 2, y)
    page.mouse.down()
    page.mouse.move(svg["x"] + svg["width"] * (seconds - lo) / (hi - lo), y, steps=12)
    page.mouse.up()
    page.mouse.move(2, 2)


class TrueFilm(Film):
    """A Film whose frames share one palette that keeps the lanes' small bright colours."""
    def snap(self):
        self.frames.append((time.time(), self.page.screenshot(clip=self.clip, type="png")))

    def save(self, path, width=1000):
        from PIL import Image
        ims = [Image.open(io.BytesIO(x)).convert("RGB") for _t, x in self.frames]
        k = min(1, width / ims[0].width)
        ims = [i.resize((int(i.width * k), int(i.height * k)), Image.LANCZOS) for i in ims]
        some = ims[::max(1, len(ims) // 12)]
        sheet = Image.new("RGB", (some[0].width, some[0].height * len(some)))
        for n, i in enumerate(some):
            sheet.paste(i, (0, n * i.height))
        # half for the page's greys (by how much of the page they are), half for its small bright things
        both = [sheet.quantize(128, method=m).getpalette()[:384]
                for m in (Image.Quantize.MEDIANCUT, Image.Quantize.MAXCOVERAGE)]
        pal = Image.new("P", (1, 1))
        pal.putpalette(both[0].copy() + both[1])
        ims = [i.quantize(palette=pal, dither=0) for i in ims]
        ts = [t for t, _x in self.frames]
        ms = [max(20, int((q - p) * 1000)) for p, q in zip(ts, ts[1:])] + [1200]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=ms, loop=0)
        print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", sum(ms), "ms", flush=True)


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[3])
    game = sys.argv[2] if sys.argv[2] == "emulator" else os.path.abspath(sys.argv[2])
    prefix, name, at = arg("--prefix", "after"), arg("--name", "timeline"), float(arg("--at", "60"))
    os.makedirs(out, exist_ok=True)
    with opened(repo, game, arg("--file", None), pick=arg("--pick", None)) as (page, errors):
        if prefix != "before":
            drag_to(page, at)
            time.sleep(0.8)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print("shot", name, flush=True)
        if "--motion" in sys.argv:
            film = TrueFilm(page, page.locator(".mh-sheet").bounding_box())

            def roll(secs):
                end = time.time() + secs
                while time.time() < end:
                    film.snap()
                    time.sleep(0.04)
            roll(0.6)
            page.get_by_role("button", name="Play", exact=True).click()
            roll(6)
            page.get_by_role("radio", name="8x", exact=True).click()
            roll(7)
            page.get_by_role("button", name="Pause", exact=True).click()
            roll(0.6)
            film.save(os.path.join(out, "%s_%s-motion.gif" % (prefix, name)), 1000)
        print("page errors:", errors or "none", flush=True)
        return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
