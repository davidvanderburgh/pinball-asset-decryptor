"""PAD-2500 proof: Update on My machines run for real on a multi-boot install ISO or update file.

    python scripts/shot_pad2500.py <repo to run> <out dir> <prefix> <case.json> [ask]

``case.json``: ``{"key", "name", "manufacturer", "card", "new", "newest": [..], "projects": {file: folder}}``.  The
only thing stood in for is what the maker's page says is the newest version, and the file picker's answer.  ``ask``
stops at the question.  Settings, temp folder and page state are scratch; the result is built beside the old file.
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
import shot_pad2443 as base  # noqa: E402
import webui_shot  # noqa: E402

HOST = r'''
import json, sys
SPEC = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor import app as A
from pinball_decryptor.core import code_watch
from pinball_decryptor.webui import host
code_watch.newest = lambda *a: tuple(SPEC["newest"])
A.filedialog.askopenfilename = lambda **k: SPEC["new"]
sys.exit(host.main(sys.argv[2:]))
'''


def main():
    repo, out, prefix, case = sys.argv[1:5]
    with open(case, encoding="utf-8") as f:
        c = json.load(f)
    c["repo"] = os.path.abspath(repo)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2500-")
    temp = os.path.join(scratch, "temp")
    os.makedirs(temp)
    settings, spec, host = (os.path.join(scratch, n) for n in ("settings.json", "spec.json", "host.py"))
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": c["manufacturer"], "machine_code_watch": False}, f)
    with open(spec, "w", encoding="utf-8") as f:
        json.dump(c, f)
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST)
    proc = None
    try:
        proc, url = webui_shot.start_server(
            settings, scratch, extra_env={"PYTHONPATH": os.pathsep.join([c["repo"], site.getusersitepackages()]),
                                          "TEMP": temp, "TMP": temp, "PAD_UI_NO_RIG": "", "PAD_HIDDEN": "1"},
            app_cmd=[sys.executable, "-P", host, spec])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=240000)
            page.wait_for_timeout(1500)
            print("added", webui_shot.api(url, "shellx.machines_add", os.path.abspath(c["card"]), c["name"]), flush=True)
            row = lambda: (webui_shot.state(url)["shellx"]["machines"]["rows"] or [{}])[0]
            shot = lambda n: page.screenshot(path=os.path.join(out, "%s_%s-%s.png" % (prefix, c["key"], n)))
            page.locator(".sx-mach-open").first.click()
            page.wait_for_selector("[aria-label='My machines']", timeout=20000)
            end = time.time() + 200
            while time.time() < end and not row().get("games"):
                page.wait_for_timeout(500)
            page.wait_for_timeout(2500)
            base.clear_toasts(page)
            r = row()
            mid = r.get("id")
            print({k: r.get(k) for k in ("title", "build", "newer", "multi", "games", "update_why", "lineage")}, flush=True)
            button = page.get_by_role("button", name="Update to").first
            if button.count():
                button.hover()
                page.wait_for_timeout(1300)
            shot("row")
            if not r.get("newer") or prefix == "before":
                return
            webui_shot.api(url, "shellx.machines_update", mid)
            yes = page.get_by_role("button", name="Yes")
            t = time.time()
            while time.time() - t < 400 and not yes.count():
                page.wait_for_timeout(500)
                box = page.locator("[role=dialog], [role=alertdialog]")
                words = box.last.inner_text() if box.count() else ""
                if words and not yes.count() and page.get_by_role("button", name="OK").count():
                    break
            if not yes.count():
                shot("refused")
                print("no question after %.0f s:\n%s" % (time.time() - t, words), flush=True)
                return
            page.wait_for_timeout(700)
            print("asked after %.0f s" % (time.time() - t), flush=True)
            shot("question")
            print(page.locator("[role=dialog], [role=alertdialog]").last.inner_text(), flush=True)
            if "ask" in sys.argv[5:]:
                return
            t = time.time()
            yes.first.click()
            seen, end = "", time.time() + 3000
            while time.time() < end:
                page.wait_for_timeout(2000)
                box = page.locator("[role=dialog], [role=alertdialog]")
                now = box.last.inner_text() if box.count() else ""
                if now != seen and now:
                    print("%.0f s: %s" % (time.time() - t, now), flush=True)
                seen = now
                if any(w in seen for w in ("updated", "could not", "Couldn't", "failed", "Nothing was changed", "stopped", "Error")):
                    break
            print("ended after %.0f s:\n%s" % (time.time() - t, seen), flush=True)
            shot("done")
            print("row now:", {k: row().get(k) for k in ("card", "build", "newer", "games")}, flush=True)
    finally:
        if proc is not None:
            proc.terminate()
        time.sleep(1)
        with open(os.path.join(scratch, "server.log"), encoding="utf-8", errors="replace") as f:
            print("LOG\n" + "".join(f.readlines()[-25:]), flush=True)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
