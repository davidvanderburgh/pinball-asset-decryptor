"""PAD-2593 proof: a picked shot lights up on the playfield on American, Dutch, Chicago Gaming, Pedretti and Stern Spike 1.

    python scripts/shot_pad2593.py <repo to run> <out dir> --prefix before|after [--motion] [--only ap,dp,alice,cgc,pedretti,spike1]

Serves <repo> on scratch settings and scratch mode folders, once a maker. American and Dutch: a blocks mode's Playfield page
with a shot picked (<prefix>_<maker>-playfield.png). The rest: a form's list of scoring shots with the
playfield open beside it (<prefix>_<maker>-form-picker.png). --motion records <prefix>_<maker>-...-motion.gif at real speed.
Reads the images in PAD2574_IMAGES in place; nothing is built. Chicago Gaming's and Pedretti's modes are a project's, so
those two get an empty one, with the files the app knows the game by.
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
from shot_pad2564 import film, ok, view  # noqa: E402
from shot_pad2574 import IMAGES, pick, program  # noqa: E402

#: maker: (manufacturer, its input, the calls' prefix, the shots picked: the last is one no flipper makes)
CASES = {
    "ap": ("ap", "AP/lov-gamecode_26.08.22.pkg", "apm", ("leftRampEnter", "upperLoopRight", "leftOrbit", "leftOutlane")),
    "dp": ("dp", "Dutch Pinball/TBL-v1.15.zip", "dpm", ("scoop", "saucer", "rightNihilist", "leftOutlane")),
    "alice": ("dp", "Dutch Pinball/AAIW_1.05_full_image.img", "dpm", ("captive_ball_target", "drop_target_switch", "scoop_opto")),
    "cgc": ("cgc", "", "cgm", ("left_loop_hi", "r_ramp_enter", "drop_target")),
    "pedretti": ("pedretti", "", "pgm", ("left_loop", "rgt_captive_ball", "bazaar_eject")),
    "spike1": ("stern", "Stern/spike1/GOT_LE-1_37.iso", "s1m", ("left_loop", "target_3", "right_2_bank_top"))}
H = 1240
BLOCKS = ("ap", "dp")
PROJECT = {"cgc": ("appdata/rom/mars1_1.rom",), "pedretti": ("update/pp", "update/andata/dtt.so")}


def one(repo, name, out, prefix, page, moving):
    mfr, image, ns, shots = CASES[name]
    scratch = tempfile.mkdtemp(prefix="pad2593-")
    settings = os.path.join(scratch, "settings.json")
    card = IMAGES + "/" + image
    project = ""
    if name in PROJECT:
        project = os.path.join(scratch, "Extract")
        for f in PROJECT[name]:
            os.makedirs(os.path.dirname(os.path.join(project, f)), exist_ok=True)
            open(os.path.join(project, f), "wb").close()
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: dict({"extract_output": project, "write_assets": project} if project else {"extract_input": card}, **({"era": name} if mfr == "stern" else {}))}}, f)
    for k in ("AP", "DP", "S1M", "CGM", "PGM"):
        os.environ["PAD_%s_MODES_DIR" % k] = os.path.join(scratch, k.lower() + "_modes")
    api, url = S.start(repo, settings, scratch)
    page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
    api("ui.pick_manufacturer", mfr)
    time.sleep(1)
    if mfr == "stern":
        api("ui.set_era", name)
        time.sleep(1)
    if not project:
        api("ui.set", "extract", "input", card)
    api("ui.select_tab", "modes")
    time.sleep(5)
    fn = api("modes.%s_new" % ns, "Monster Rush", "blocks" if name in BLOCKS else "form")
    fn = fn.get("fn") if isinstance(fn, dict) else fn
    time.sleep(2)
    if name in BLOCKS:
        api("modes.%s_blocks_save" % ns, fn, program(shots))
    else:
        api("modes.%s_set" % ns, "shots", shots[0])
    time.sleep(2)
    page.goto(url + (("&" if "?" in url else "?") + "motion=1" if moving else ""))
    S.ready(page)
    api("ui.select_tab", "modes")
    (blocks if name in BLOCKS else form)(name, shots, out, prefix, page, moving, api)


def blocks(name, shots, out, prefix, page, moving, _api):
    page.wait_for_selector(".bk-pal", timeout=60000)
    got_it(page)
    view(page, "Playfield")
    page.wait_for_selector(".pf-view", timeout=60000)
    time.sleep(1)
    if moving:
        box = page.locator(".pf-view").bounding_box()
        box["width"] = min(box["width"], 620)
        box["height"] = min(box["height"], H - box["y"])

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
        pick(page, shots[3])
        time.sleep(1)
        ok(name + ": an outlane has its light alone",
           page.locator(".pf-aim .pf-path").count() == 0 and page.locator(".pf-aim .pf-ring").count() > 0)


def form(name, shots, out, prefix, page, moving, api):
    row = page.locator('.jjpm-row[data-key="shots"]')
    row.wait_for(timeout=60000)
    got_it(page)
    row.evaluate("e => e.scrollIntoView({block: 'start'})")
    time.sleep(1)
    if prefix == "before":
        ok(name + ": no picker before", row.locator(".pf-pickbtn").count() == 0)
        S.shot(page, out, prefix, name + "-form-picker")
        return

    def press(n):
        """The insert of the shot, picked from its light's menu where it marks several."""
        page.locator(".pf-svg-pop .pf-ins").nth(where(n)).click()
        item = page.locator(".menu").get_by_text(re.compile("^(✓ )?%s$" % re.escape(n)))
        page.wait_for_timeout(250)
        if item.count():
            item.first.click()

    def where(n):
        field = api("modes.%s_blocks_playfield" % CASES[name][2])["inserts"]
        return next(k for k, i in enumerate(field) if n in i["shots"])

    row.locator(".pf-pickbtn").first.click()
    page.wait_for_selector(".pf-svg-pop .pf-ins")
    if moving:
        a, b = row.bounding_box(), page.locator(".pf-pop").bounding_box()
        x, y = max(0, a["x"] - 8), max(0, min(a["y"], b["y"]) - 8)
        box = {"x": x, "y": y, "width": min(760, S.W - x), "height": min(H, b["y"] + b["height"] + 8) - y}

        def act():
            page.wait_for_timeout(700)
            for n in shots[1:] + shots[1:2]:
                press(n)
                page.wait_for_timeout(2500)
        film(page, box, os.path.join(out, "%s_%s-form-picker-motion.gif" % (prefix, name)), 760, act)
        return
    for n in shots[1:]:
        press(n)
        time.sleep(0.5)
    names = row.locator(".jjpm-name .mono").all_inner_texts()
    ok(name + ": each press adds its shot", names == list(shots), names)
    time.sleep(1.5)
    S.shot(page, out, prefix, name + "-form-picker")
    press(shots[1])
    time.sleep(0.7)
    names = row.locator(".jjpm-name .mono").all_inner_texts()
    ok(name + ": a second press takes it out", names == [shots[0]] + list(shots[2:]), names)
    page.keyboard.press("Escape")
    time.sleep(0.4)
    ok(name + ": Escape shuts it", page.locator(".pf-pop").count() == 0)


def got_it(page):
    time.sleep(1)
    for g in page.get_by_role("button", name=re.compile("Got it")).all():
        g.click()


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
            page = browser.new_page(viewport={"width": S.W, "height": H}, device_scale_factor=2 if moving else 1)
            page.set_default_timeout(20000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            try:
                one(repo, name, out, prefix, page, moving)
            except Exception as e:      # noqa: BLE001 - the other makers still get theirs
                ok(name, False, repr(e)[:500])
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2593_%s_%s.png" % (prefix, name)))
            page.close()
        browser.close()
    from shot_pad2564 import BAD
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
