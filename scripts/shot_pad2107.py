"""PAD-2107 proof shot: the "Starts on" choices of an Iron Maiden LE 1.18 mode on the Modes tab.

    python scripts/shot_pad2107.py <repo to run> <out dir> --prefix before|after [--select]

Serves <repo> on scratch settings with a scratch project recorded as made from the Iron Maiden LE
1.18 card, makes one new mode and shoots the Modes tab scrolled to its Starts on rows:
<prefix>_modes_starts.png. With --select the mode is set to start on Mode Select first. Nothing is built.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD2107_CARD", r"D:\Pinball\images\Stern\spike2\iron_maiden_le-1_18_0.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2107-")
    project = os.path.join(scratch, "Maiden Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.18.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "modes")
            time.sleep(4)
            print("new mode:", api("modes.new"))
            time.sleep(3)
            if "--select" in sys.argv:
                page.locator('input[name="m-starts"][value="select"]').first.check()
                time.sleep(1)
                page.locator('input[placeholder="CHOOSE A MODE"]').first.fill("PICK YOUR BATTLE")
                page.locator('input[placeholder="CHOOSE A MODE"]').first.blur()
                time.sleep(2)
            page.evaluate("""() => { const e = [...document.querySelectorAll('*')].find(x => x.children.length === 0
                && x.textContent.trim() === 'Starts on'); if (e) e.scrollIntoView({block: 'start'}); }""")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_modes_starts.png" % prefix))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
