"""PAD-2498 screenshots: Winchester's modes and score feed on their way to the machine (Modes, Write, Network tabs).

    python scripts/shot_pad2498.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings, a scratch project and scratch mode folders. Nothing is written.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD_SHOT_FUN") or r"E:\D-drive backup 2026-12-23\Pinball\images\BoF\winchester.fun"
LABEL = "winchester-2026.04.29"


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2498-")
    project = os.path.join(scratch, "Winchester")
    os.makedirs(os.path.join(project, "pck", "assets"))
    with open(os.path.join(project, "pck", "assets", "readme.txt"), "w") as f:
        f.write("x")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    modes = os.path.join(scratch, "bof_modes")
    src = os.path.join(repo, "tools", "bof_emu", "modes", "examples", LABEL)
    dst = os.path.join(modes, LABEL)
    os.makedirs(dst)
    for n in os.listdir(src):
        with open(os.path.join(src, n), encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(dst, n), "w", encoding="utf-8") as f:
            f.write(text + "\n# mine\n")                    # changed from the example, so it counts as staged
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "bof",
                   "manufacturers": {"bof": {"extract_input": CARD, "extract_output": project,
                                             "write_original": CARD, "write_assets": project}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"), "PAD_BOF_MODES_DIR": modes}
    from playwright.sync_api import sync_playwright
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)

    def api(name, *a):
        try:
            return webui_shot.api(url, name, *a)
        except Exception as e:                              # noqa: BLE001
            print("  api", name, "->", str(e)[:200], flush=True)

    def pic(name):
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
    try:
        with sync_playwright() as pw:
            page = pw.chromium.launch(channel="msedge").new_page(viewport={"width": 1000, "height": 800})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "bof")
            api("ui.set", "extract", "input", CARD)
            api("ui.set", "write", "original", CARD)
            api("ui.set", "write", "assets", project)
            time.sleep(2)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
            api("ui.select_tab", "modes")
            time.sleep(6)
            box = page.locator(".jjpm-build").first
            box.scroll_into_view_if_needed()
            time.sleep(1)
            print("  build box:", box.inner_text().replace("\n", " | "), flush=True)
            pic("modes")
            api("ui.select_tab", "write")
            time.sleep(8)
            row = page.get_by_text("Spirit Rush").first
            if row.count():
                row.scroll_into_view_if_needed()
            pic("write")
            api("ui.select_tab", "network")
            time.sleep(5)
            pic("network")
            if page.locator(".sub-tile", has_text="Score feed").count():
                api("network.open_sub", "feed")
                time.sleep(3)
                pic("scorefeed")
            print("  page errors:", errors, flush=True)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
