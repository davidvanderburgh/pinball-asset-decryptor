r"""PAD-2376 proof shots: the Replay a machine game card on every maker's Emulate tab, while a game plays.

    python scripts/shot_pad2376.py <app tree> <out dir> <prefix> <spec.json> [maker ...]

Serves <app tree> on scratch settings (PAD_UI_NO_RIG). The rig is stood in for: a process that writes the state a
replay writes. The spec: {"<maker>": {"logs": zip or folder, "card": file name}}, none of it in the repo. Makers: ap,
bof, dp, pb, jjp, spooky. A tree without the card on that tab is shot as its tab opens.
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

RIG = r'''
import json, os, sys, time
state, a, b, total = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
print("[replay 1 ms] rig 1 (x)\n[replay 2 ms] handing the game the record", flush=True)
t0 = time.time()
while time.time() < t0 + 60:
    at = a + int((b - a) * (0.35 + 0.01 * (time.time() - t0)))
    st = dict(phase="feeding", at=at, at_s=(at - a) / 1000, speed=2.0, paused=False, jump=None, speeds=True,
              fed=int(total * 0.4), edges=total, total=total)
    with open(state + ".t", "w") as f:
        json.dump(st, f)
    os.replace(state + ".t", state)
    time.sleep(0.3)
'''

LAUNCHER = r'''
import importlib, json, os, subprocess, sys
SPEC = json.load(open(%(spec)r, encoding="utf-8"))
sys.path.insert(0, SPEC["tree"])
from pinball_decryptor.core import machine_replay as MRP
from pinball_decryptor.webui import emulate_jjp_replay as JR, emulate_replay as ER, host, window

def rig(self, paths):
    g = self._mr_game()
    os.makedirs(paths["out"], exist_ok=True)
    return subprocess.Popen([sys.executable, SPEC["rig"], paths["state"], str(g.start_ms), str(g.end_ms),
                             str(g.edges)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

ER.replay_dir = JR.replay_dir = lambda: SPEC["replays"]
MRP.card_candidates = MRP.jjp_iso_candidates = lambda *a, **k: [SPEC["card"]]
mod = importlib.import_module("pinball_decryptor.webui.tabs.emulate_" + SPEC["maker"])
Tab = next(c for c in vars(mod).values()
           if isinstance(c, type) and getattr(c, "ns", "") == "emulate_" + SPEC["maker"])
if SPEC["maker"] == "jjp":
    Tab._mr_runtime = lambda self, iso: "C:/runtime.so"
    Tab._attach_dongle = lambda self: True
    Tab._mr_popen = rig
elif hasattr(Tab, "_mr_init"):
    Tab._mr_ask = lambda self: SPEC["logs"]
    Tab._mr_stage = lambda self, g, dest: (None, [])
    Tab._mr_command = lambda self, *a: []
    Tab._mr_boots = lambda self, card: card
    Tab._popen = lambda self, cmd, **kw: rig(self, self._mr_paths)
window.WebWindow.ask_open = lambda self, *a, **k: SPEC["logs"]
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def shoot(tree, out, prefix, maker, one):
    ns = "emulate_" + maker
    scratch = os.path.join(out, "_scratch_%s_%s" % (prefix, maker))
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    card = os.path.join(scratch, one["card"])
    open(card, "wb").close()
    paths = {n: os.path.join(scratch, n) for n in ("rig.py", "launch.py", "spec.json", "settings.json")}
    with open(paths["rig.py"], "w", encoding="utf-8") as f:
        f.write(RIG)
    with open(paths["launch.py"], "w", encoding="utf-8") as f:
        f.write(LAUNCHER % dict(spec=paths["spec.json"]))
    with open(paths["spec.json"], "w", encoding="utf-8") as f:
        json.dump(dict(tree=tree, maker=maker, rig=paths["rig.py"], logs=one["logs"], card=card,
                       replays=os.path.join(scratch, "replays")), f)
    with open(paths["settings.json"], "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    _proc, url = webui_shot.start_server(paths["settings.json"], scratch, extra_env=env,
                                         app_cmd=[sys.executable, paths["launch.py"]])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1300, "height": 860})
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
        head = page.get_by_text("Replay a machine game", exact=True)
        if head.count():
            api(ns + ".mreplay_pick")
            start = page.get_by_role("button", name="Start replay")
            page.wait_for_function("() => [...document.querySelectorAll('button')].some("
                                   "b => b.textContent.trim() === 'Start replay' && !b.disabled)", timeout=30000)
            start.first.click()
            page.get_by_text("switch changes", exact=False).first.wait_for(timeout=30000)
            time.sleep(4)
            head.first.evaluate("e => e.scrollIntoView({block: 'start'})")
        page.mouse.move(700, 500)
        time.sleep(0.5)
        path = os.path.join(out, "%s_%s.png" % (prefix, maker))
        page.screenshot(path=path)
        print("shot", path, flush=True)
        browser.close()


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    with open(sys.argv[4], encoding="utf-8") as f:
        spec = json.load(f)
    os.makedirs(out, exist_ok=True)
    try:
        for maker in sys.argv[5:] or list(spec):
            shoot(tree, out, prefix, maker, spec[maker])
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
