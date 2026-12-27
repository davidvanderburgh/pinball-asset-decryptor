"""PAD-2574 proof: a picked shot lights up on the playfield on the makers after Spike 2.

    python scripts/shot_pad2574.py <repo to run> <out dir> --prefix before|after [--motion] [--only jjp,pb,bof,spooky,spike3]

Serves <repo> on scratch settings and scratch mode folders, once a maker, with one blocks mode of two lit shots. Shoots
<prefix>_<maker>-playfield.png (a shot picked on the Playfield page), and on Jersey Jack <prefix>_jjp-picker.png (the
picker beside a block's shot). --motion records <prefix>_<maker>-playfield-motion.gif at real speed instead.
Reads the images in PAD2574_IMAGES in place; nothing is built.
"""
import json
import os
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2268 as S  # noqa: E402
from shot_pad2564 import film, ok, view, _lit  # noqa: E402

IMAGES = os.environ.get("PAD2574_IMAGES", "E:/D-drive backup 2026-12-23/Pinball/images")
#: maker: (manufacturer, its input, the calls' prefix, the shots picked)
CASES = {
    "jjp": ("jjp", "JJP/Godfather-v02.03.iso", "jjp",
            ("switch_l_ramp_enter", "switch_r_orbit_spinner", "switch_drop_target", "switch_l_outlane")),
    "pb": ("pb", "Pinball Brothers/pbq0210G.upd", "pb", ("left_ramp_enter", "right_ramp_enter", "bass_e", "left_inlane")),
    "bof": ("bof", "BOF/dune.fun", "bof", ("ramp_left_enter", "ramp_right_made_bottom", "worm_mouth", "outlane_right")),
    "spooky": ("spooky", "Spooky/code_H78.pkg", "spk", ("left_orbit", "right_orbit", "middle_ramp", "outlaneLeft")),
    "spike3": ("stern", "Stern/spike3/pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw", "",
               ("Left orbit", "Right ramp made opto", "Left ramp made 1 opto", "Right orbit"))}


def program(shots):
    num = S._num
    return {"name": "MONSTER RUSH", "seconds": 30, "hud": {"on": False}, "vars": [], "timers": [], "menus": [], "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [_lit(shots[0], "#ff5a2a"), _lit(shots[1], "#38b6ff")]},
        {"hat": {"kind": "shot", "shot": shots[0], "when": "running"}, "do": [{"op": "score", "points": num(5000000)}]},
        {"hat": {"kind": "shot", "shot": shots[1], "when": "running"}, "do": [{"op": "score", "points": num(3000000)}]}] + [
        {"hat": {"kind": "shot", "shot": s, "when": "running"}, "do": [{"op": "score", "points": num(1000000)}]} for s in shots[2:]]}


def pick(page, name):
    page.locator(".pf-shot").get_by_text(name, exact=True).first.click()


def one(repo, name, out, prefix, page, moving):
    mfr, image, api_name, shots = CASES[name]
    scratch = tempfile.mkdtemp(prefix="pad2574-")
    settings = os.path.join(scratch, "settings.json")
    data = {"disclaimer_accepted": True, "last_manufacturer": mfr}
    card = IMAGES + "/" + image
    if mfr == "stern":
        project = os.path.join(scratch, "Extract")
        os.makedirs(os.path.join(project, "modes"))
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": "0.88.0"}, f)
        data["manufacturers"] = {"stern": {"extract_output": project, "write_assets": project, "write_original": card,
                                           "extract_input": "", "era": "spike3"}}
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(data, f)
    for k in ("SPOOKY", "PB", "BOF"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(scratch, k.lower() + "_modes")
    api, url = S.start(repo, settings, scratch)          # api keeps the plain address
    if moving:
        url += ("&" if "?" in url else "?") + "motion=1"
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
    if mfr == "stern":
        page.goto(url)
        S.ready(page)
    api("ui.pick_manufacturer", mfr)
    time.sleep(1)
    if mfr == "stern":
        api("ui.set_era", "spike3")
    else:
        api("ui.set", "extract", "input", card)
    api("ui.select_tab", "modes")
    time.sleep(6)
    if mfr == "stern":
        fn = api("modes.new_blocks_mode", "MONSTER RUSH")
        time.sleep(2)
        api("modes.blocks_save", fn, program(shots))
    else:
        fn = api("modes.%s_new" % api_name, "Monster Rush", "blocks")
        fn = fn.get("fn") if isinstance(fn, dict) else fn
        time.sleep(2)
        api("modes.%s_blocks_save" % api_name, fn, program(shots))
    time.sleep(2)
    page.goto(url)
    S.ready(page)
    api("ui.select_tab", "modes")
    page.wait_for_selector(".bk-pal", timeout=180000)
    time.sleep(1)
    for g in page.get_by_role("button", name=re.compile("Got it")).all():
        g.click()
    view(page, "Playfield")
    page.wait_for_selector(".pf-view", timeout=120000)
    time.sleep(1)
    if moving:
        box = page.locator(".pf-view").bounding_box()
        box["width"] = min(box["width"], 620)
        box["height"] = min(box["height"], S.H - box["y"])

        def act():
            page.wait_for_timeout(300)
            for n in shots:
                pick(page, n)
                page.wait_for_timeout(2700)
        film(page, box, os.path.join(out, "%s_%s-playfield-motion.gif" % (prefix, name)), 760, act)
        return
    pick(page, shots[0])
    time.sleep(1.5)
    S.shot(page, out, prefix, name + "-playfield")
    if prefix == "after":
        ok(name + ": a picked shot has its path", page.locator(".pf-aim .pf-path").count() == 1)
        pick(page, shots[3] if name != "spike3" else shots[2])
        time.sleep(1)
        ok(name + ": what no flipper makes has its light alone",
           page.locator(".pf-aim .pf-path").count() == (1 if name == "spike3" else 0) and page.locator(".pf-aim .pf-ring").count() > 0)
    if name == "jjp":
        view(page, "Blocks")
        page.wait_for_selector(".bk-ws")
        time.sleep(1)
        if page.locator(".pf-pickbtn").count():
            page.locator(".pf-pickbtn").last.click()
            page.wait_for_selector(".pf-svg-pop .pf-ins")
            time.sleep(1)
        S.shot(page, out, prefix, name + "-picker")


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    moving = "--motion" in sys.argv
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else list(CASES)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        for name in only:
            page = browser.new_page(viewport={"width": S.W, "height": S.H}, device_scale_factor=2 if moving else 1)
            page.set_default_timeout(20000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            try:
                one(repo, name, out, prefix, page, moving)
            except Exception as e:      # noqa: BLE001 - the other makers still get theirs
                ok(name, False, repr(e)[:700])
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2574_%s_%s.png" % (prefix, name)))
            page.close()
        browser.close()
    from shot_pad2564 import BAD
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
