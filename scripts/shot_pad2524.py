"""PAD-2524 proof: what the Multi-boot dialog offers for a finished multi-boot whose second game changed.

    python scripts/shot_pad2524.py <repo> <out dir> <before|after> --work DIR
"""
import argparse
import json
import os
import re
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "tests"), os.path.dirname(HERE)]
import webui_shot  # noqa: E402

#: the app of argv[1], with a multi-boot stood in for (names only, no game files)
HOST = r'''
import json, os, sys, threading, time
SPEC = json.load(open(sys.argv[1]))
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.webui import host, multiboot_core as mt, multiboot_panel as mp

shown = mp.WebMultibootPanel.on_shown


def on_shown(self, *a, **k):
    r = shown(self, *a, **k)
    if getattr(self, "_shot", False):
        return r
    self._shot = True
    self.set_platform(SPEC["maker"])
    for p in SPEC["isos"]:
        self.add_image(p)
    self._out_var.set(SPEC["iso"])

    def loaded():
        self._loaded_card, self._loaded_form = SPEC["iso"], self.form()
        self._loaded_info, self._loaded_trees = {}, SPEC["trees"]
        self._loaded_form.images[1].path = SPEC["isos"][0]
        self._schedule_probe(refresh=True)
        print("PLAN", json.dumps(self._write_plan()), flush=True)
    threading.Timer(3.0, loaded).start()
    return r


plan = mp.WebMultibootPanel._write_plan


def write_plan(self):
    if SPEC["dry"] and self._loaded_card:
        self._update_info = mt.parse_update(SPEC["dry"])
    return plan(self)


mp.WebMultibootPanel._write_plan = write_plan
mp.WebMultibootPanel._maybe_plan = lambda self: False     # the games are empty stand-ins: nothing to measure
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[2:]))
'''


#: maker -> the two games, the multi-boot, and what `update --dry-run` said for the real ones (games 1 and 2)
MAKERS = {
    "dp": (("TBL-v1.13.zip", "TBL-v1.15.zip"), "TBL-v9.1501.zip",
           "update-files 0 img0 0 0 keep img0\nupdate-files 1 img1 171 83651025 replace img1\nupdate-inject yes\n"
           "update-size 83651025\nupdate-fits YES\n"),
    "cgc": (("MedievalMadness300Installer.img", "MedievalMadness-mine.img"), "MedievalMadness.multi.img",
            "update-files 0 img0 0 0 keep img0\nupdate-files 1 img1 86 18717712 replace img1\nupdate-inject yes\n"
            "update-size 18717712\nupdate-fits YES\n"),
}


def shoot(a, maker):
    work = os.path.join(a.work, maker)
    os.makedirs(work)
    games, card, dry = MAKERS[maker]
    isos = [os.path.join(work, n) for n in games + (card,)]
    for i in isos:
        open(i, "wb").close()
    spec, settings = os.path.join(work, "spec.json"), os.path.join(work, "settings.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"repo": a.repo, "maker": maker, "isos": isos[:2], "iso": isos[2],
                   "dry": dry if a.prefix == "after" else "",      # the older app had no update to ask for
                   "trees": {"free": 10 ** 11, "dirty": [], "synced": [], "changed": {}}
                   if a.prefix == "after" else None}, f)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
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
            page.set_default_timeout(8000)

            def got_it():
                for _ in range(3):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.4)
            shot = lambda name: page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, name)))
            webui_shot.api(url, "ui.pick_manufacturer", maker)
            webui_shot.api(url, "ui.select_tab", "multiboot")
            time.sleep(6)
            got_it()
            shot("debug-%s" % maker) if a.debug else None
            page.get_by_role("button", name=re.compile(r"^Build .*…$")).first.click()
            time.sleep(1.5)
            shot("multiboot-%s-update" % maker)
    finally:
        proc.terminate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--work", required=True)
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    a.repo, a.out, a.work = (os.path.abspath(x) for x in (a.repo, a.out, a.work))
    shutil.rmtree(a.work, ignore_errors=True)
    for maker in MAKERS:
        shoot(a, maker)


if __name__ == "__main__":
    main()
