"""PAD-2240 proof shots: Start the mode / End the mode can name another mode of the project.

    python scripts/shot_pad2240.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16 card, makes two
blocks modes (VILLAIN and VILLAIN TWO) and shoots VILLAIN's script, which starts VILLAIN TWO once the villain is beaten:
  <prefix>_start_block.png   the Start the mode / End the mode blocks (after: set to VILLAIN TWO)
Before PAD-2240 the blocks only said "Start the mode" / "End the mode" and could act on their own mode only.
"""
import json
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD2240_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

PROGRAM = {"name": "VILLAIN", "seconds": 30, "vars": [{"name": "beaten", "reset": "game"}],
           "scripts": [{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [
               {"op": "if", "cond": {"k": "cmp", "op": ">", "a": {"k": "var", "name": "beaten"}, "b": {"k": "num", "v": 0}},
                "then": [{"op": "start_mode", "mode": "@TWO@"}],
                "else": [{"op": "start_mode"}]}]},
                       {"hat": {"kind": "mode_end"}, "do": [
               {"op": "change", "var": "beaten", "by": {"k": "num", "v": 1}},
               {"op": "end_mode", "mode": "@TWO@"}]}]}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2240-")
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
            two = api("modes.new_blocks_mode", "VILLAIN TWO")
            print("new mode:", two)
            time.sleep(2)
            slug = api("modes.new_blocks_mode", "VILLAIN")
            print("new mode:", slug)
            time.sleep(2)
            prog = json.loads(json.dumps(PROGRAM).replace("@TWO@", two))
            print("saved:", api("modes.blocks_save", slug, prog))
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            page.wait_for_selector(".bk-pal", timeout=180000)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            time.sleep(2)
            blk = page.locator(".bk-w", has_text=re.compile(r"^Start( the mode)?$")).first
            blk.scroll_into_view_if_needed()
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_start_block.png" % prefix))
            for b in page.locator(".bk-w", has_text=re.compile(r"^(Start|End)( the mode)?$")).all():
                print("row:", ascii(b.evaluate("e => e.parentElement.innerText")))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
