"""PAD-2454 proof: what the JJP Multi-boot dialog offers after a game or the menu changed.

    python scripts/shot_pad2454.py <repo> <out dir> <before|after> --work DIR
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

#: the app of argv[1], with a JJP multi-boot ISO stood in for (names only, no game files)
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
    self.set_platform("jjp")
    for p in SPEC["isos"]:
        self.add_image(p)
    self._out_var.set(SPEC["iso"])

    def loaded():
        self._loaded_card, self._loaded_form = SPEC["iso"], self.form()
        self._loaded_info, self._loaded_trees = {}, SPEC["trees"]
        if SPEC["change"] == "images":
            self._loaded_form.images[1].path = SPEC["isos"][0]
        else:
            self._loaded_form.heading = "ANOTHER HEADING"
        self._schedule_probe(refresh=True)
        print("PLAN", json.dumps(self._write_plan()), flush=True)
    threading.Timer(3.0, loaded).start()
    return r


plan = mp.WebMultibootPanel._write_plan


def write_plan(self):
    if SPEC["change"] == "images" and self._loaded_card:
        self._update_info = mt.parse_update(SPEC["dry"])
    return plan(self)


mp.WebMultibootPanel._write_plan = write_plan
mp.WebMultibootPanel._maybe_plan = lambda self: False     # the ISOs are empty stand-ins: nothing to measure
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[2:]))
'''


#: what `mkjjpmulti.py update --dry-run` said for the real GNR + LOTLJ ISO with its second game changed
DRY = "update-files 0 img0 0 0 keep img0\nupdate-files 1 img1 7 6518261539 replace img1\nupdate-inject yes\n" \
      "update-size %d\nupdate-fits YES\n"


def shoot(a, change):
    work = os.path.join(a.work, change)
    os.makedirs(work)
    isos = [os.path.join(work, n) for n in ("GunsNRoses-v03.03.iso", "GunsNRoses-LOTLJ.iso", "GunsNRoses.multi.iso")]
    for i in isos:
        open(i, "wb").close()
    spec, settings = os.path.join(work, "spec.json"), os.path.join(work, "settings.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"repo": a.repo, "change": change, "isos": isos[:2], "iso": isos[2], "dry": DRY % a.bytes,
                   "trees": {"free": 10 ** 11, "dirty": [], "synced": [], "changed": {}}}, f)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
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
            webui_shot.api(url, "ui.pick_manufacturer", "jjp")
            webui_shot.api(url, "ui.select_tab", "multiboot")
            time.sleep(6)
            got_it()
            page.get_by_role("button", name="Build / make stick").first.click()
            time.sleep(1.5)
            shot("jjp-%s-change" % change)
    finally:
        proc.terminate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--work", required=True)
    ap.add_argument("--bytes", type=int, default=7100000000, help="the dry run's update-size")
    a = ap.parse_args()
    a.repo, a.out, a.work = (os.path.abspath(x) for x in (a.repo, a.out, a.work))
    shutil.rmtree(a.work, ignore_errors=True)
    for change in ("images", "menu"):
        shoot(a, change)


if __name__ == "__main__":
    main()
