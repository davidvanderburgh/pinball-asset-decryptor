"""PAD-2005 proof shot: a Godzilla LE 1.16 blocks mode's When the game starts its Jet Fighter Attack
script, with the Let the game's mode run block in it (the after shot hovers it for its tooltip).

    python scripts/shot_pad2005.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16
card, makes one blocks mode, gives it the script and shoots it: <prefix>_modes_blocks.png.
Before the block existed, the script is saved without it. Nothing is built.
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

CARD = os.environ.get("PAD2005_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1100
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def program(passes):
    do = [{"op": "score", "points": {"k": "num", "v": 2000000}}]
    if passes:
        do.append({"op": "place_pass"})
    return {"name": "JET WARM UP", "seconds": 30, "game_modes": "stack",
            "scripts": [{"hat": {"kind": "game_mode", "mode": 21, "name": "Jet Fighter Attack"}, "do": do}]}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2005-")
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
            slug = api("modes.new_blocks_mode", "JET WARM UP")
            print("new mode:", slug)
            time.sleep(2)
            print("saved:", api("modes.blocks_save", slug, program(prefix == "after")))
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            time.sleep(4)
            hat = page.locator(".bk-w", has_text="(in its place)").first
            for _ in range(2):
                time.sleep(1.5)
                hat.evaluate("e => { let p = e.parentElement; while (p && p.scrollHeight <= p.clientHeight) p = p.parentElement;"
                             " if (!p) return; const r = e.getBoundingClientRect(), q = p.getBoundingClientRect();"
                             " p.scrollTop += (r.top - q.top) - q.height * 0.5; }")
            print("hat at", hat.bounding_box())
            time.sleep(1)
            blk = page.locator(".bk-w", has_text="Let the game's mode run")
            if blk.count():
                blk.first.hover()
                time.sleep(1.2)
            page.screenshot(path=os.path.join(out, "%s_modes_blocks.png" % prefix))
            print("blocks on page:", page.locator(".bk-w").all_inner_texts()[:20])
            print("notes:", page.locator(".bk-note, .note").all_inner_texts()[:6])
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
