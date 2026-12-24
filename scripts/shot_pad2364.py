"""PAD-2364 screenshots: a JJP (Wonka) machine whose maker has newer code out: its My machines row, the update's
question, what it says can't be carried, and the Mod Pack tab's transfer card.

    python scripts/shot_pad2364.py <repo to serve> <out dir> <before|after> --work DIR

The project, the two game files and the mode folder are stand-ins, on scratch settings: nothing of the maker's is
needed and nothing real is written to.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

OLD, NEW = "Wonka-v03.02", "Wonka-v03.03"

#: the app of argv[1], told what the two stand-in files are (a real one is a 10 GB install ISO)
HOST = r'''
import json, os, sys
SPEC = json.load(open(sys.argv[1]))
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor import app as A
from pinball_decryptor.core import code_watch, lineage, machines as M
from pinball_decryptor.webui import host
OLD, NEW = SPEC["card"], SPEC["new"]
real = lineage.card_print


def card_print(path, measure=False):
    n = os.path.normcase(os.path.normpath(path or ""))
    for p, v in ((OLD, "3.02"), (NEW, "3.03")):
        if n == os.path.normcase(os.path.normpath(p)):
            return {"print": "p" + v, "sidx": "wonka-" + v, "label": "Wonka " + v, "official": True,
                    "manufacturer": "jjp"}
    return real(path, measure)


lineage.card_print = card_print
from pinball_decryptor.core import registry
registry.load_plugins()
M._kinds["jjp"]["release"] = lambda sidx: {
    "key": "wonka", "version": [3, 30000 if sidx.endswith("3.03") else 20000, 2], "build": sidx.split("-")[1],
    "title": "Willy Wonka", "edition": ""}
code_watch.newest = lambda *a: SPEC["newest"]
A.filedialog.askopenfilename = lambda **k: NEW
sys.exit(host.main(sys.argv[2:]))
'''


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def extract(folder, files):
    for rel, data in files.items():
        put(os.path.join(folder, *rel.split("/")), data)
    put(os.path.join(folder, ".checksums.md5"),
        "".join("%s  %s\n" % (hashlib.md5(d).hexdigest(), r) for r, d in sorted(files.items())))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    repo, out, work = (os.path.abspath(x) for x in (a.repo, a.out, a.work))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    project, modes = os.path.join(work, "Wonka project"), os.path.join(work, "jjp_modes")
    card, new = os.path.join(work, OLD + ".iso"), os.path.join(work, NEW + ".iso")
    put(card, b"old")
    put(new, b"new")
    stock = {"sounds/callout_%02d.wav" % i: b"RIFF callout %d" % i for i in range(6)}
    stock.update({"graphics/logo.png": b"logo", "graphics/title.png": b"title", "graphics/old_topper.png": b"topper"})
    extract(project, stock)
    put(os.path.join(work, "mine.wav"), b"RIFF mine")
    put(os.path.join(work, "mine.png"), b"mine")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import extract_source, staged_changes
    staged_changes.save(project, {
        "audio": {"sounds/callout_01.wav": os.path.join(work, "mine.wav")},
        "image": {"graphics/logo.png": os.path.join(work, "mine.png"),
                  "graphics/old_topper.png": os.path.join(work, "mine.png")}})
    extract_source.write_extract_source(project, card)
    # the new version, extracted before: one picture gone, one sound renamed
    fresh = dict(stock)
    del fresh["graphics/old_topper.png"]
    fresh["sounds/v3/callout_01.wav"] = fresh.pop("sounds/callout_01.wav")
    from pinball_decryptor.core import game_update
    ws = game_update.workspace_for(project, "Willy Wonka & the Chocolate Factory 3.03")
    extract(ws, fresh)
    extract_source.write_extract_source(ws, new)
    folder = os.path.join(modes, OLD)
    shutil.copytree(os.path.join(repo, "tools", "jjp_emu", "modes", "examples", NEW), folder)
    first = sorted(f for f in os.listdir(folder) if f.endswith(".mode"))[0]
    with open(os.path.join(folder, first), encoding="utf-8") as f:
        text = f.read()
    put(os.path.join(folder, "3_rush.mode"), re.sub(r"(?m)^name\s*=.*$", "name = Chocolate Rush", text, count=1))
    spec, settings = os.path.join(work, "spec.json"), os.path.join(work, "settings.json")
    put(spec, json.dumps({"repo": repo, "card": card, "new": new, "newest": [3, 30000, 2]}))
    put(settings, json.dumps({
        "disclaimer_accepted": True, "last_manufacturer": "jjp",
        "machines": [{"id": "m1", "name": "Basement Wonka", "manufacturer": "jjp", "card": card, "sidx": "wonka-3.02",
                      "print": "p3.02", "label": "Willy Wonka", "project": project}],
        "manufacturers": {"jjp": {"extract_output": project, "write_assets": project, "write_original": card,
                                  "extract_input": card}}}))
    host = os.path.join(work, "host.py")
    put(host, HOST)
    proc, url = webui_shot.start_server(
        settings, work, app_cmd=[sys.executable, host, spec],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(work, "titles"), "PAD_JJP_MODES_DIR": modes,
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            page = pw.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, name)))
                print("shot", name, flush=True)
            webui_shot.api(url, "ui.pick_manufacturer", "jjp")
            time.sleep(2)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if got.count() and got.first.is_visible():
                    got.first.click()
                    time.sleep(0.4)
            webui_shot.api(url, "ui.select_tab", "modpack")
            time.sleep(3)
            page.mouse.move(5, 890)
            shot("jjp-modpack")
            webui_shot.api(url, "shellx.machines_open")
            page.get_by_text("Basement Wonka").first.wait_for(timeout=30000)
            time.sleep(2)
            shot("jjp-machine-row")
            button = page.get_by_role("button", name="Update to 3.03")
            if not button.count():
                print("no Update button", flush=True)
                return
            button.first.hover()
            time.sleep(1.2)
            shot("jjp-machine-update")
            button.first.click()
            time.sleep(5)
            shot("jjp-update-question")
            page.get_by_role("button", name="No", exact=True).last.click()
            time.sleep(8)
            shot("jjp-update-left")
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
