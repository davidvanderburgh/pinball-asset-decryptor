"""PAD-2195 proof shots: the Blocks palette's tooltips, each saying what its block does.

    python scripts/shot_pad2195.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16 card, makes one
blocks mode and shoots, hovering each in turn:
  <prefix>_palette_when.png   the palette's When the ball drains block
  <prefix>_palette_block.png  the palette's Take the extra balls away block
  <prefix>_rules_menu.png     the Rule cards tab's Add a rule menu, on its When a ball goes into the trough item
Before PAD-2195 the palette's blocks all said the same "drag it into a script" line, and the menu said nothing.
Nothing is built.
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

CARD = os.environ.get("PAD2195_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

PROGRAM = {"name": "MONSTER RUSH", "seconds": 30,
           "scripts": [{"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": {"k": "num", "v": 1000000}}]},
                       {"hat": {"kind": "ball_end"}, "do": [{"op": "log", "text": "the ball ended"}]}]}


def _hover_palette(page, label):
    blk = page.locator(".bk-pal", has_text=label).first
    blk.scroll_into_view_if_needed()
    time.sleep(0.5)
    blk.hover()
    time.sleep(1.5)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2195-")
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
            print("palette:", page.locator(".bk-pal").count(), page.locator(".bk-pal").all_inner_texts()[:12])
            _hover_palette(page, "When the ball drains")
            page.screenshot(path=os.path.join(out, "%s_palette_when.png" % prefix))
            _hover_palette(page, "Take the extra balls away")
            page.screenshot(path=os.path.join(out, "%s_palette_block.png" % prefix))
            # the Rule cards view's Add a rule menu
            page.mouse.move(5, 5)
            page.get_by_text("Rule cards", exact=True).first.click()
            time.sleep(2)
            page.get_by_role("button", name="Add a rule").first.click()
            time.sleep(1)
            item = page.locator("[role=menuitem]", has_text="When a ball goes into the trough").first
            item.hover()
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, "%s_rules_menu.png" % prefix))
            print("tooltips:", page.locator("[role=tooltip], .tooltip, .tip").all_inner_texts()[:3])
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
