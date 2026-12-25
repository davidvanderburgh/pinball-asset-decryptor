r"""PAD-2469 proof shots: Save a video on the Replay a machine game cards, and the Game timeline's button.

    python scripts/shot_pad2469.py <app tree> <out dir> <prefix> <spec.json> [screen ...]

Serves <app tree> on scratch settings (PAD_UI_NO_RIG). The rig is stood in for: its process shows a replay's state for
a few seconds and then puts what a rig run really kept (the spec's "kept" folder) where the replay leaves it, so the
app draws its own video from it. The spec: {"stern"|"jjp"|"spooky": {"logs": zip or pad_logs, "kept": folder,
"card": file name}}; none of it is in the repo. Screens: stern, jjp, spooky, timeline. A tree without the feature is
only shot.
"""
import json
import os
import shutil
import site
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

NS = {"stern": "emulate", "jjp": "emulate_jjp", "spooky": "emulate_spooky", "timeline": "network"}

RIG = r'''
import json, os, shutil, sys, time
kept, out, state, a, b, start = sys.argv[1:4] + [int(x) for x in sys.argv[4:7]]
print("[replay 1 ms] rig 1 (x)\n[replay 2 ms] handing the game the record", flush=True)
end = time.time() + 7
while time.time() < end:
    at = a + int((b - a) * (0.35 + 0.3 * (1 - (end - time.time()) / 7)))
    with open(state + ".t", "w") as f:
        json.dump(dict(phase="feeding", at=at, at_s=(at - start) / 1000, speed=1.0, paused=False, fed=60, edges=106,
                       total=106), f)
    os.replace(state + ".t", state)
    time.sleep(0.3)
for n in os.listdir(kept):
    p = os.path.join(kept, n)
    if os.path.isfile(p) and n not in ("ctl", "state", "state.json", "swreplay.state"):
        shutil.copy2(p, out)
print("[replay 9 ms] done (rig 1 given back)", flush=True)
'''

LAUNCHER = r'''
import json, os, subprocess, sys
SPEC = json.load(open(%(spec)r, encoding="utf-8"))
sys.path.insert(0, SPEC["tree"])
from pinball_decryptor.core import machine_replay as MRP
from pinball_decryptor.webui import emulate_jjp_replay as JR, emulate_replay as ER, host, window
from pinball_decryptor.webui.tabs import emulate, emulate_jjp, emulate_spooky

def rig(self, paths):
    g = self._mr_game()
    cut = getattr(self, "_clip_cut", None)
    a, b = (cut.start_ms, cut.end_ms) if cut else (g.start_ms, g.end_ms)
    os.makedirs(paths["out"], exist_ok=True)
    return subprocess.Popen([sys.executable, SPEC["rig"], SPEC["kept"], paths["out"], paths["state"], str(a), str(b),
                             str(g.start_ms)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

ER.replay_dir = JR.replay_dir = lambda: SPEC["replays"]
MRP.card_candidates = lambda *a, **k: [SPEC["card"]]
MRP.jjp_iso_candidates = lambda *a, **k: [SPEC["card"]]
ER.modes_stage = lambda g, dest: ("", [])
ER.spooky_modes_stage = lambda *a: ("", [])
for cls in (emulate.EmulateTab, emulate_spooky.EmulateSpookyTab):
    cls._mr_ask = lambda self: SPEC["logs"]
    cls._mr_stage = lambda self, g, dest: (None, [])
    cls._popen = lambda self, cmd, **kw: rig(self, self._mr_paths)
J = emulate_jjp.EmulateJJPTab
J._mr_runtime = lambda self, iso: "C:/runtime.so"
J._attach_dongle = lambda self: True
J._mr_popen = rig
window.WebWindow.ask_open = lambda self, *a, **k: SPEC["logs"]
window.WebWindow.ask_save = lambda self, key, title, initialfile="", **k: os.path.join(SPEC["out"], initialfile)
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def shoot(tree, out, prefix, screen, spec):
    maker = "stern" if screen == "timeline" else screen
    one, ns = spec[maker], NS[screen]
    scratch = os.path.join(out, "_scratch_%s_%s" % (prefix, screen))
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(os.path.join(scratch, "videos"))
    card = os.path.join(scratch, one["card"])
    open(card, "wb").close()
    paths = {n: os.path.join(scratch, n) for n in ("rig.py", "launch.py", "spec.json", "settings.json")}
    with open(paths["rig.py"], "w", encoding="utf-8") as f:
        f.write(RIG)
    with open(paths["launch.py"], "w", encoding="utf-8") as f:
        f.write(LAUNCHER % dict(spec=paths["spec.json"]))
    with open(paths["spec.json"], "w", encoding="utf-8") as f:
        json.dump(dict(tree=tree, rig=paths["rig.py"], kept=one["kept"], logs=one["logs"], card=card,
                       replays=os.path.join(scratch, "replays"), out=os.path.join(scratch, "videos")), f)
    with open(paths["settings.json"], "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "emulate_card": card}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    _proc, url = webui_shot.start_server(paths["settings.json"], scratch, extra_env=env,
                                         app_cmd=[sys.executable, paths["launch.py"]])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright

    def shot(page, name):
        path = os.path.join(out, "%s_%s.png" % (prefix, name))
        page.screenshot(path=path)
        print("shot", path, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        page.on("pageerror", lambda e: print("PAGE ERROR", e))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", maker)
        api("ui.select_tab", ns)
        time.sleep(3)
        tip = page.get_by_role("button", name="Got it")
        if tip.count():
            tip.first.click()
        if screen == "timeline":
            api("network.timeline_open_zip")
            page.get_by_role("button", name="Replay", exact=False).first.wait_for(timeout=30000)
            time.sleep(2)
            shot(page, "timeline")
            btn = page.get_by_role("button", name="Save a video")
            if btn.count():
                btn.first.click()
                page.get_by_text("Best ball", exact=False).first.wait_for(timeout=20000, state="attached")
                time.sleep(1)
                print("the timeline handed the game to the Emulate card")
            browser.close()
            return
        api(ns + ".mreplay_pick")
        head = page.get_by_text("Replay a machine game", exact=True).first
        head.wait_for(timeout=20000)
        time.sleep(3)
        head.evaluate("e => e.scrollIntoView({block: 'start'})")
        page.mouse.move(700, 500)
        time.sleep(0.5)
        shot(page, screen)
        save = page.get_by_role("button", name="Save a video")
        if save.count():
            save.first.click()
            page.get_by_text("Recording:", exact=False).first.wait_for(timeout=30000)
            time.sleep(1)
            shot(page, screen + "_recording")
            page.get_by_role("button", name="Open video").first.wait_for(timeout=120000)
            time.sleep(1)
            shot(page, screen + "_done")
            print("videos:", os.listdir(os.path.join(scratch, "videos")))
        browser.close()


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    with open(sys.argv[4], encoding="utf-8") as f:
        spec = json.load(f)
    os.makedirs(out, exist_ok=True)
    try:
        for screen in sys.argv[5:] or list(NS):
            shoot(tree, out, prefix, screen, spec)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
