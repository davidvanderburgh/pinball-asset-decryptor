"""PAD-2408 proof: Update on a Spike 3 multi-boot machine, and what the JJP Multi-boot dialog says after a change.

    python scripts/shot_pad2408.py <repo> <out dir> <before|after> --work DIR
"""
import argparse
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "tests"), os.path.dirname(HERE)]
import webui_shot  # noqa: E402
from test_game_update_multiboot import _image  # noqa: E402

#: the app of argv[1], with a Spike 3 multi-boot card stood in for (partition tables and names, no game files)
HOST = r'''
import json, os, sys, threading, time
SPEC = json.load(open(sys.argv[1]))
sys.path.insert(0, SPEC["repo"])
from types import SimpleNamespace as NS
from pinball_decryptor import app as A
from pinball_decryptor.core import code_watch, game_update as G, machines as M
from pinball_decryptor.webui import host, multiboot_core as mt, multiboot_panel as mp, shellx_machines as SM
CARD, NEW, OLDS = SPEC["card"], SPEC["new"], SPEC["olds"]
M.release_info = lambda m: {"title": "Pokemon", "edition": "", "build": "0.87.0", "key": "pokemon_le", "version": [0, 87, 0]}
code_watch.newest = lambda *a: (0, 88, 0)
G.spike3_multiboot = lambda c: True
G.read_build = lambda p, reader=None: ("pokemon_pro" if "pro" in os.path.basename(p) else "pokemon_le",
                                       (0, 88, 0) if p == NEW else (0, 87, 0))
G._stock_status = lambda p: "official"
SM._games = lambda c: []
A.filedialog.askopenfilename = lambda **k: NEW
SM._is_spike3 = lambda c: True


def load_card(self, path, asked=True):
    self._rows = [mt.ImageRow(path=OLDS[0], title="POKEMON LE"), mt.ImageRow(path=OLDS[1], title="POKEMON PRO")]
    self._loaded_card, self._loaded_info = path, {}
    return True


shown = mp.WebMultibootPanel.on_shown


def on_shown(self, *a, **k):
    r = shown(self, *a, **k)
    if SPEC["what"] != "jjp" or getattr(self, "_shot", False):
        return r
    self._shot = True
    self.set_platform("jjp")
    for p in SPEC["isos"]:
        self.add_image(p)
    self._out_var.set(SPEC["iso"])

    def loaded():
        self._loaded_card, self._loaded_form = SPEC["iso"], self.form()
        self._loaded_info, self._loaded_trees = {}, None
        if SPEC["change"] == "images":
            self._loaded_form.images[1].path = SPEC["isos"][0]
        else:
            self._loaded_form.heading = "ANOTHER HEADING"
        self._schedule_probe(refresh=True)
        print("PLAN", json.dumps(self._write_plan()), flush=True)
    threading.Timer(3.0, loaded).start()
    return r


if SPEC["what"] != "jjp":
    mp.WebMultibootPanel.load_card = load_card
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[2:]))
'''


def shoot(a, what, change=""):
    work = os.path.join(a.work, what + change)
    os.makedirs(work)
    names = {"card": "pokemon.multi.raw", "new": "pokemon_le-0_88_0.raw", "le": "pokemon_le-0_87_0.raw",
             "pro": "pokemon_pro-0_87_0.raw"}
    p = {k: _image(os.path.join(work, n)) for k, n in names.items()}
    isos = [os.path.join(work, n) for n in ("GunsNRoses-v03.03.iso", "GunsNRoses-LOTLJ.iso", "GunsNRoses.multi.iso")]
    for i in isos:
        open(i, "wb").close()
    spec, settings = os.path.join(work, "spec.json"), os.path.join(work, "settings.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"repo": a.repo, "what": what, "change": change, "card": p["card"], "new": p["new"],
                   "olds": [p["le"], p["pro"]], "isos": isos[:2], "iso": isos[2]}, f)
    mfr = "jjp" if what == "jjp" else "stern"
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr, "machines": [
            {"id": "m1", "name": "Basement Pokemon", "manufacturer": "stern", "card": p["card"], "label": "Pokemon"}]}, f)
    host = os.path.join(work, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST)
    proc, url = webui_shot.start_server(
        settings, work, app_cmd=[sys.executable, host, spec],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(work, "titles"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            page = pw.chromium.launch(channel="msedge").new_page(viewport={"width": 1100, "height": 760})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)

            def got_it():
                for _ in range(3):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.4)
            shot = lambda name: page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, name)))
            if what == "jjp":
                webui_shot.api(url, "ui.pick_manufacturer", "jjp")
                webui_shot.api(url, "ui.select_tab", "multiboot")
                time.sleep(6)
                got_it()
                page.get_by_role("button", name="Build / make stick").first.click()
                time.sleep(1.5)
                shot("jjp-%s-change" % change)
                return
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1.5)
            got_it()
            webui_shot.api(url, "shellx.machines_open")
            button = page.get_by_role("button", name="Update to 0.88").first
            button.wait_for(timeout=30000)
            button.hover()
            time.sleep(1.2)
            shot("spike3-update-tooltip")
            button.click()
            time.sleep(5)
            shot("spike3-update-question")
    finally:
        proc.terminate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    a.repo, a.out, a.work = (os.path.abspath(x) for x in (a.repo, a.out, a.work))
    shutil.rmtree(a.work, ignore_errors=True)
    for what, change in (("machine", ""), ("jjp", "images"), ("jjp", "menu")):
        if a.only in ("", what):
            shoot(a, what, change)


if __name__ == "__main__":
    main()
