"""PAD-2363 screenshots: a JJP (Wonka) project's Mod Pack tab with its modes, then a pack made by the app loaded on a
PC that has its own version of one of them: the question, and what came in.

    python scripts/shot_pad2363.py <repo to serve> <out dir>

Serves the app on scratch settings and a scratch mode folder; the project and the game file are stand-ins, so nothing
of the maker's is needed and nothing real is written to.
"""
import hashlib
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

LABEL = "Wonka-v03.03"


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def reply(url, mid, answer):
    """Answer dialog *mid* as the page does."""
    token = url.split("t=")[1].split("&")[0]
    req = urllib.request.Request(url.split("/?")[0] + "/api/reply", data=json.dumps({"id": mid, "v": answer}).encode(),
                                 headers={"Content-Type": "application/json", "X-PAD-Token": token})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode()).get("ok")


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    scratch = tempfile.mkdtemp(prefix="pad2363-shot-", dir=r"C:\tmp")
    project, modes = os.path.join(scratch, "Wonka project"), os.path.join(scratch, "jjp_modes")
    card, pack = os.path.join(scratch, LABEL + ".iso"), os.path.join(scratch, "Wonka modes.zip")
    put(card, b"card")
    put(os.path.join(project, "graphics", "logo.png"), b"stand-in")
    put(os.path.join(project, ".checksums.md5"),
        "%s  graphics/logo.png\n" % hashlib.md5(b"stand-in").hexdigest())
    folder = os.path.join(modes, LABEL)
    shutil.copytree(os.path.join(repo, "tools", "jjp_emu", "modes", "examples", LABEL), folder)
    first = sorted(f for f in os.listdir(folder) if f.endswith(".mode"))[0]
    with open(os.path.join(folder, first), encoding="utf-8") as f:
        text = f.read()

    def mode(name, seconds):
        return re.sub(r"(?m)^seconds\s*=.*$", "seconds = %d" % seconds,
                      re.sub(r"(?m)^name\s*=.*$", "name = " + name, text, count=1))
    rush, dash = os.path.join(folder, "3_rush.mode"), os.path.join(folder, "4_dash.mode")
    put(rush, mode("Chocolate Rush", 30))
    put(dash, mode("Golden Ticket Dash", 25))
    settings = os.path.join(scratch, "settings.json")
    put(settings, json.dumps({
        "disclaimer_accepted": True, "last_manufacturer": "jjp",
        "manufacturers": {"jjp": {"extract_output": project, "write_assets": project, "write_original": card,
                                  "extract_input": card}}}))
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"), "PAD_JJP_MODES_DIR": modes,
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright

    def shot(page, name):
        page.mouse.move(5, 890)
        time.sleep(1)
        page.screenshot(path=os.path.join(out, name))
        print("shot", name, flush=True)

    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.set", "write", "assets", project)
        webui_shot.api(url, "ui.set", "write", "original", card)
        webui_shot.api(url, "ui.select_tab", "modpack")
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            shot(page, "after_modpack_jjp.png")

            dialog = {"id": 0}

            def picker(path):
                """Answer the file picker the last click opened."""
                dialog["id"] += 1
                time.sleep(2)
                assert reply(url, "m%d" % dialog["id"], path), "no file picker"

            def box(name, button):
                """Wait for the message box, take its picture, press *button*."""
                dialog["id"] += 1
                page.get_by_role("button", name=button, exact=True).last.wait_for(timeout=15000)
                if name:
                    shot(page, name)
                page.get_by_role("button", name=button, exact=True).last.click(timeout=5000)

            page.get_by_role("button", name="Export Mod Pack").click(timeout=5000)
            picker(pack)
            box(None, "OK")
            # the other PC: its own Chocolate Rush, and no Golden Ticket Dash
            put(rush, mode("Chocolate Rush", 45))
            os.remove(dash)
            page.get_by_role("button", name="Import Mod Pack").click(timeout=5000)
            picker(pack)
            box("after_modes-question.png", "Yes")
            box("after_modes-imported.png", "OK")
            with open(rush, encoding="utf-8") as f:
                print("the pack's version is in:", "seconds = 30" in f.read(), "| new mode in:", os.path.isfile(dash))
            browser.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
