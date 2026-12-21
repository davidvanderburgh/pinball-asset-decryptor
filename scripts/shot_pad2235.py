"""PAD-2235 proof shots: the Change block's add / take away / multiply / divide pick.

    python scripts/shot_pad2235.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16 card, makes one
blocks mode holding a Change block and shoots the script:
  <prefix>_change_block.png   the Change block (after: its pick open)
Before PAD-2235 the block only said "Change x by 1", which could only add. Nothing is built.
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

CARD = os.environ.get("PAD2235_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

PROGRAM = {"name": "MONSTER RUSH", "seconds": 30, "vars": [{"name": "target_fab_state", "reset": "mode"}],
           "scripts": [{"hat": {"kind": "mode_start"}, "do": [
               {"op": "set", "var": "target_fab_state", "value": {"k": "num", "v": 7}},
               {"op": "change", "var": "target_fab_state", "by": {"k": "num", "v": 2}, "how": "div"}]}]}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2235-")
    project = os.path.join(scratch, "Godzilla Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                                 "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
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
            slug = api("modes.new_blocks_mode", "MONSTER RUSH")
            print("new mode:", slug)
            time.sleep(2)
            print("saved:", api("modes.blocks_save", slug, PROGRAM))
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            page.wait_for_selector(".bk-pal", timeout=180000)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            time.sleep(2)
            blk = page.locator(".bk-w", has_text="Change").first
            blk.scroll_into_view_if_needed()
            time.sleep(1)
            sel = page.locator("select[title*='divid'], select:has(option[value=div])")
            if sel.count():                     # after: show the pick's choices
                sel.first.focus()
            page.screenshot(path=os.path.join(out, "%s_change_block.png" % prefix))
            print("change row:", blk.evaluate("e => e.parentElement.innerText"))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
