"""PAD-2500 proof: the Multi-boot tab with two real games on it, and the second one's Edit window.

    python scripts/shot_pad2500_form.py <repo to run> <out dir> <prefix> <case.json>

``case.json``: ``{"key", "manufacturer", "games": [[file, title], ..]}``.  Only the file picker's answer is stood in
for.  Where the Edit window offers its own settings and scores, both are ticked.  Settings and temp are scratch.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

HOST = r'''
import json, sys
SPEC = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor import app as A
from pinball_decryptor.webui import host
files = [g[0] for g in SPEC["games"]]
A.filedialog.askopenfilename = lambda **k: files.pop(0)
sys.exit(host.main(sys.argv[2:]))
'''


def main():
    repo, out, prefix, case = sys.argv[1:5]
    with open(case, encoding="utf-8") as f:
        c = json.load(f)
    c["repo"] = os.path.abspath(repo)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2500f-")
    settings, spec, host = (os.path.join(scratch, n) for n in ("settings.json", "spec.json", "host.py"))
    for path, text in ((settings, json.dumps({"disclaimer_accepted": True, "last_manufacturer": c["manufacturer"]})),
                       (spec, json.dumps(c)), (host, HOST)):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    proc, url = webui_shot.start_server(
        settings, scratch, extra_env={"PYTHONPATH": os.pathsep.join([c["repo"], site.getusersitepackages()]),
                                      "TEMP": scratch, "TMP": scratch, "PAD_UI_NO_RIG": "1", "PAD_HIDDEN": "1"},
        app_cmd=[sys.executable, "-P", host, spec])
    try:
        api = lambda *a: webui_shot.api(url, *a)
        st = lambda: webui_shot.state(url)["multiboot"]
        api("ui.pick_manufacturer", c["manufacturer"])
        api("ui.select_tab", "multiboot")
        for i, (_, title) in enumerate(c["games"]):
            api("multiboot.add_choice", "_add_image")
            end = time.time() + 120
            while time.time() < end and len(st()["rows"]) <= i:
                time.sleep(0.5)
            api("multiboot.edit", i)
            api("ui.set", "multiboot", "ed_title", title)
            if i:
                time.sleep(1)
                ed = st()["ed"]
                print("offered:", {k: ed.get(k) for k in ("scores", "scores_label", "settings_label")}, flush=True)
                if ed.get("scores"):
                    api("ui.set", "multiboot", "ed_own_settings", True)
                    api("ui.set", "multiboot", "ed_own_scores", True)
                break
            api("multiboot.edit_ok")
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=120000)
            page.wait_for_timeout(5000)
            page.screenshot(path=os.path.join(out, "%s_%s-edit.png" % (prefix, c["key"])))
            api("multiboot.edit_ok")
            page.wait_for_timeout(2000)
            page.screenshot(path=os.path.join(out, "%s_%s-list.png" % (prefix, c["key"])))
            print("rows:", [(r.get("title"), r.get("scores"), r.get("scores_tip")) for r in st()["rows"]], flush=True)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
