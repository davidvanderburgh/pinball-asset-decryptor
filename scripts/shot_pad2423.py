"""PAD-2423 proof: the Multi-boot size bar and preview moving on Spike 3, JJP, Spooky and BoF.

    python scripts/shot_pad2423.py <repo> <out dir> <before|after> --work DIR [--makers s3,jjp]

The games are empty stand-in files and the size check answers with each planner's own printed rows, so no card image
is needed.  The page, the bar and the menu program that draws the preview are the real ones.
Writes <prefix>_<maker>_bar_NNN.png / _prev_NNN.png frames and <prefix>_<maker>.json (when each was taken).
"""
import argparse
import json
import os
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import webui_shot  # noqa: E402

HOST = r'''
import json, os, sys, threading, time
SPEC = json.load(open(sys.argv[1]))
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.webui import host, multiboot_core as mt, multiboot_panel as mp
P = mp.WebMultibootPanel


def plan_now(self):
    self._plan_job = None
    key = "|".join(os.path.basename(r.path) for r in self._rows)
    self._plan_step("plan", 0, SPEC["plans"][key])
    self._draw_size()
    self._draw_ahead()
    return True


P._plan_now = plan_now
shown = P.on_shown


def on_shown(self, *a, **k):
    r = shown(self, *a, **k)
    if not getattr(self, "_shot", False):
        self._shot = True
        threading.Thread(target=listen, args=(self,), daemon=True).start()
    return r


def listen(panel):
    done = 0
    while True:
        lines = open(SPEC["ctl"]).read().splitlines() if os.path.exists(SPEC["ctl"]) else []
        for ln in lines[done:]:
            panel._timer().after(0, lambda c=json.loads(ln): do(panel, *c))
        done = len(lines)
        time.sleep(0.02)


def do(panel, what, arg):
    if what == "maker":
        panel.set_platform(arg)
        panel._move_var.set("none")         # the stand-in files have no sounds to read
        panel._confirm_var.set("none")
    elif what == "add":
        panel.add_image(arg[0])
        row = panel._rows[-1]
        row.title, row.art, row.anim, row.music = arg[1], "none", "none", "none"
        panel._refresh_tree(select=0)
    elif what == "remove":
        panel.remove_image(arg)
    elif what == "out":
        panel._out_var.set(arg)


P.on_shown = on_shown
sys.exit(host.main(sys.argv[2:]))
'''

GAMES = {
    "s3": [("fallout_le-0_81_0_spike3.raw", "FALLOUT 0.81"), ("fallout_le-0_82_0_spike3.raw", "FALLOUT 0.82"),
           ("pokemon_le-0_88_0_spike3.raw", "POKEMON 0.88")],
    "jjp": [("GunsNRoses-v03.03.iso", "GUNS N' ROSES 3.03"), ("GunsNRoses-LOTLJ.iso", "GNR LOTLJ")],
    "spooky": [("v2025.12.01.09.scooby.pkg", "SCOOBY 12.01"), ("v2025.10.03.scooby.pkg", "SCOOBY 10.03"),
               ("v2025.06.20.scooby.pkg", "SCOOBY 06.20")],
    "bof": [("lab.fun", "LABYRINTH"), ("lab-sarah.fun", "LABYRINTH SARAH"), ("lab-old.fun", "LABYRINTH OLD")],
}
EXT = {"s3": "multi.raw", "jjp": "multi.iso", "spooky": "multi.pkg", "bof": "multi.fun"}


def shoot(a, key):
    from tests.test_pad2423_multiboot_motion_makers import SIZES, plan_text
    work = os.path.join(a.work, a.prefix + "_" + key)
    os.makedirs(work)
    games = []
    for (name, title), size in zip(GAMES[key], SIZES):
        p = os.path.join(work, name)
        with open(p, "wb") as f:
            f.write(b"\0" * 4096)
        games.append((p, title, size))
    everything = list(range(len(games)))
    plans = {}
    for order in [everything[:n] for n in range(1, len(games) + 1)] + [everything[1:], everything[1:] + [0]]:
        pick = [games[i] for i in order]
        plans["|".join(os.path.basename(g[0]) for g in pick)] = plan_text(key, [(g[0], g[2]) for g in pick])
    ctl, spec = os.path.join(work, "ctl.jsonl"), os.path.join(work, "spec.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"repo": a.repo, "ctl": ctl, "plans": plans}, f)
    settings, host = os.path.join(work, "settings.json"), os.path.join(work, "host.py")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST)

    def tell(what, arg):
        with open(ctl, "a", encoding="utf-8") as f:
            f.write(json.dumps([what, arg]) + "\n")
    proc, url = webui_shot.start_server(
        settings, work, app_cmd=[sys.executable, host, spec],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(work, "titles"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_UI_NO_RIG": "0", "PAD_MULTIBOOT_PROBE": "0"})
    from playwright.sync_api import sync_playwright
    log = {}

    def film(page, box, tag, seconds, events):
        """Frames of *box* for *seconds*; each of *events* ``[(at, fn)]`` is fired on its time."""
        t0, times, events = time.perf_counter(), [], list(events)
        while time.perf_counter() - t0 < seconds:
            if events and time.perf_counter() - t0 >= events[0][0]:
                events.pop(0)[1]()
            times.append(round(time.perf_counter() - t0, 3))
            page.screenshot(clip=box, path=os.path.join(a.out, "%s_%s_%s_%03d.png" % (a.prefix, key, tag, len(times) - 1)))
        log[tag] = times
    try:
        with sync_playwright() as pw:
            page = pw.chromium.launch(channel="msedge").new_page(viewport={"width": 1200, "height": 900},
                                                                  reduced_motion="reduce" if a.reduced else "no-preference")
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + "&motion=1")        # an automated browser is held still without it
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern" if key == "s3" else key)
            webui_shot.api(url, "ui.select_tab", "multiboot")
            time.sleep(2)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if got.count() and got.first.is_visible():
                    got.first.click()
                    time.sleep(0.4)
            tell("maker", key)
            time.sleep(0.5)
            for p, title, _n in games:
                tell("add", [p, title])
                time.sleep(0.3)
            tell("out", os.path.join(work, EXT[key]))
            page.wait_for_function("document.querySelectorAll('.mb-bar > i.b-image').length >= %d" % len(games),
                                   timeout=30000)

            def pv():
                return webui_shot.state(url)["multiboot"]["preview"]
            end = time.time() + a.wait
            while time.time() < end and len(pv().get("near") or ()) < len(games) - 1:
                time.sleep(0.5)
            log["near"] = len(pv().get("near") or ())
            log["placeholder"] = pv().get("placeholder")
            page.screenshot(path=os.path.join(a.out, "%s_%s_page.png" % (a.prefix, key)))
            page.mouse.move(5, 5)
            if log["near"]:
                box = page.locator(".mb-frame").first.bounding_box()
                flips = []

                def flip():
                    src = page.locator(".mb-frame img").first.get_attribute("src")
                    t = time.perf_counter()
                    webui_shot.api(url, "multiboot.flip", 1)
                    page.wait_for_function("s => document.querySelector('.mb-frame img').getAttribute('src') !== s",
                                           arg=src, timeout=20000)
                    flips.append(round((time.perf_counter() - t) * 1000))
                film(page, box, "prev", 4.2, [(0.6, flip), (1.6, flip), (2.6, flip), (3.4, flip)])
                log["flip_ms"] = flips
            box = page.locator(".mb-size").first.bounding_box()
            film(page, box, "bar", 6.5, [(0.5, lambda: tell("remove", 0)),
                                         (3.5, lambda: tell("add", [games[0][0], games[0][1]]))])
    finally:
        proc.terminate()
        with open(os.path.join(a.out, "%s_%s.json" % (a.prefix, key)), "w", encoding="utf-8") as f:
            json.dump(log, f)
    print(key, {k: v if k not in ("bar", "prev") else len(v) for k, v in log.items()}, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--work", required=True)
    ap.add_argument("--makers", default="s3,jjp,spooky,bof")
    ap.add_argument("--reduced", action="store_true", help="with the computer's reduced-motion setting on")
    ap.add_argument("--wait", type=float, default=90)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for key in a.makers.split(","):
        shoot(a, key)


if __name__ == "__main__":
    main()
