"""PAD-2682 proof shots: the Blocks palette's Mechanisms with the pop bumper blocks, and a mode that uses them.

    python scripts/shot_pad2682.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Iron Maiden LE 1.18 card (three pop
bumpers), makes one blocks mode and shoots:
  <prefix>_mechanisms.png  the palette's Mechanisms, on Set pop bumper power (before PAD-2682: on the flippers)
  <prefix>_mode.png        the mode: all pops to 150 %, one to 50 %, all back to normal (before: no such blocks)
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

CARD = os.environ.get("PAD2682_CARD", r"C:\cards\iron_maiden_le-1_18_0.Release.8G.sdcard.raw")
ERA, NAME, VERSION, ONE = (os.environ.get("PAD2682_" + k, d) for k, d in (                 # PAD-2687: a Spike 3 title
    ("ERA", "spike2"), ("NAME", "Iron Maiden"), ("VERSION", "1.18.0"), ("ONE", "Left pop bumper")))
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

NUM = lambda v: {"k": "num", "v": v}                                # noqa: E731
POPS = lambda which, v: {"op": "pop_power", "which": which, "to": "set", "percent": NUM(v)}      # noqa: E731


def program(new):
    def do(rest, *pops):
        return (list(pops) if new else []) + rest
    return {"name": "MONSTER RUSH", "seconds": 30, "scripts": [
        {"hat": {"kind": "any_shot", "when": "idle"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": do([{"op": "score", "points": NUM(1000000)}], POPS("all", 150))},
        {"hat": {"kind": "seconds_left", "seconds": 20}, "do": do([{"op": "log", "text": "20 seconds left"}],
                                                            POPS(ONE, 50))},
        {"hat": {"kind": "seconds_left", "seconds": 10}, "do": do([{"op": "log", "text": "10 seconds left"}],
                                                            {"op": "pop_power", "which": "all", "to": "normal"})}]}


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
    scratch = tempfile.mkdtemp(prefix="pad2682-")
    project = os.path.join(scratch, NAME + " Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VERSION}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                                 "write_original": CARD, "extract_input": "", "era": ERA}}}, f)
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
            api("ui.set_era", ERA)
            time.sleep(1)
            api("ui.select_tab", "modes")
            time.sleep(4)
            slug = api("modes.new_blocks_mode", "MONSTER RUSH")
            print("new mode:", slug)
            time.sleep(2)
            print("saved:", api("modes.blocks_save", slug, program(prefix == "after")))
            page.reload()
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "modes")
            page.wait_for_selector(".bk-pal", timeout=180000)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            time.sleep(2)
            print("palette:", page.locator(".bk-pal").count(), page.locator(".bk-pal").all_inner_texts()[:12])
            _hover_palette(page, "Set pop bumper power" if prefix == "after" else "Flippers off")
            page.screenshot(path=os.path.join(out, "%s_mechanisms.png" % prefix))
            page.get_by_text("Full screen", exact=True).first.click()
            time.sleep(1)
            page.get_by_text("starts", exact=False).last.scroll_into_view_if_needed()
            page.evaluate("""() => { const h = [...document.querySelectorAll('.bk-ws *')].find(x => x.children.length === 0
                && /any shot is made/.test(x.textContent)); if (h) h.scrollIntoView({block: 'start'}); }""")
            page.mouse.move(5, 5)
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, "%s_mode.png" % prefix))
            print("problems:", api("modes.blocks_check", slug) if "--check" in sys.argv else "")
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
