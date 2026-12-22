"""PAD-2265 proof shots: the Blocks editor's dropdowns and the Modes list, in the order a person can follow.

    python scripts/shot_pad2265.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch Godzilla LE 1.16 project, makes five blocks modes and renames them (the
folder keeps its first name), then shoots:
  <prefix>_modes_dropdown.png   the Modes list and the Start block's list of modes, laid open
  <prefix>_shots_dropdown.png   the When a shot is hit list, laid open
A native dropdown is not in a page screenshot, so each is shown as a list box (its size attribute) for the shot.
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

CARD = os.environ.get("PAD2265_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

NAMES = [("aaa", "drop_targets_2"), ("bbb", "drop_targets_10"), ("ccc", "drop_targets_1"), ("ddd", "UserMode1"),
         ("eee", "Bonus round")]
PROGRAM = {"name": "MAIN", "seconds": 30, "vars": [{"name": "zeta", "reset": "game"}, {"name": "alpha", "reset": "game"}],
           "scripts": [{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [
               {"op": "start_mode"}, {"op": "change", "var": "zeta", "by": {"k": "num", "v": 1}}]}]}

OPEN = """(e) => { e.size = Math.min(e.options.length, 26); e.style.height = 'auto'; e.style.appearance = 'none';
  e.style.position = 'relative'; e.style.zIndex = 50; e.style.overflowY = 'auto';
  e.scrollIntoView({ block: 'center' });
  return [...e.options].map((o) => o.textContent); }"""


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2265-")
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
            for first, name in NAMES:
                slug = api("modes.new_blocks_mode", first)
                time.sleep(1)
                print(slug, api("modes.blocks_save", slug, {"name": name, "seconds": 30, "vars": [], "scripts": []}))
            slug = api("modes.new_blocks_mode", "MAIN")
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
            print("list:", page.locator(".modes-list [role=option]").all_inner_texts()[:8])
            sel = page.locator("select")
            state = [(i, x.evaluate("e => [...e.options].map(o => o.textContent)")) for i, x in enumerate(sel.all())]
            for shot, want in (("modes_dropdown", "this mode"), ("shots_dropdown", "Left ramp")):
                i = next(n for n, o in state if want in o)
                print(shot, ascii(sel.nth(i).evaluate(OPEN)))
                time.sleep(0.5)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, shot)))
                sel.nth(i).evaluate("e => { e.size = 0; e.removeAttribute('style'); }")
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
