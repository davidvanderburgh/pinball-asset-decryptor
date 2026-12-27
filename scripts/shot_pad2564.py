"""PAD-2564 proof: a picked shot pulses its light on the playfield picture and draws the ball's path to it.

    python scripts/shot_pad2564.py <repo to run> <out dir> --prefix before|after [--motion]

Serves <repo> on scratch settings with one Godzilla LE blocks mode. Shoots <prefix>_playfield-tab.png (Left ramp
picked), <prefix>_playfield-light.png (the light theme) and <prefix>_shot-picker.png (the picker beside a block's shot).
--motion records after_playfield-tab-motion.gif and after_shot-picker-motion.gif instead, at real speed, and checks
(ok / FAIL lines) that the picker closes by itself. Needs PAD2195_CARD, read in place; nothing is built.
"""
import base64
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2268 as S  # noqa: E402
import webui_shot  # noqa: E402

BAD = []


def ok(what, good, got=""):
    print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
    if not good:
        BAD.append(what)


def _lit(shot, colour, pattern="solid"):
    return {"op": "light_shot", "shot": shot, "color": colour, "pattern": pattern, "rate": None}


PROGRAM = {"name": "MONSTER RUSH", "seconds": 30, "hud": {"on": False}, "vars": [], "timers": [], "menus": [], "scripts": [
    {"hat": {"kind": "mode_start"}, "do": [_lit("Left ramp", "#ff5a2a"), _lit("Right ramp", "#38b6ff")]},
    {"hat": {"kind": "shot", "shot": "Left ramp", "when": "running"}, "do": [{"op": "score", "points": S._num(5000000)}]},
    {"hat": {"kind": "shot", "shot": "Right ramp", "when": "running"}, "do": [{"op": "score", "points": S._num(3000000)}]}]}


def pick(page, name):
    page.locator(".pf-shot").get_by_text(name, exact=True).click()


def open_picker(page):
    page.locator(".pf-pickbtn").last.click()
    page.wait_for_selector(".pf-svg-pop .pf-ins")


def insert(page, shot):
    """The first insert of a shot in the picker, by the place the page's own data gives it."""
    x, y = page.evaluate("""async (s) => { const m = await import('/static/js/core/ui.js').catch(() => null);
        const r = await m.call('modes.blocks_playfield'); const i = r.inserts.find((k) => k.shots.includes(s)); return [i.x, i.y]; }""", shot)
    return page.locator('.pf-svg-pop .pf-ins[cx="%s"][cy="%s"]' % (x, y)).first


def view(page, name):
    page.get_by_role("tab", name=name, exact=True).or_(page.get_by_role("button", name=name, exact=True)).first.click()


def film(page, box, path, width, act):
    """The browser's own frames of box while act() runs, kept as a GIF with their own times."""
    from PIL import Image
    cdp, frames = page.context.new_cdp_session(page), []

    def on(ev):
        frames.append((ev["metadata"]["timestamp"], ev["data"]))
        cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
    cdp.on("Page.screencastFrame", on)
    cdp.send("Page.startScreencast", {"format": "png", "everyNthFrame": 1})
    act()
    cdp.send("Page.stopScreencast")
    pics, times = [], []
    # a strip of the picks' own shades under each frame, cut off again: a thin line alone wins no palette entry
    strip = Image.new("RGB", (width, 60))
    for n, c in enumerate(((255, 90, 42), (56, 182, 255), (232, 163, 61))):
        for x in range(width):
            strip.paste(tuple(int(v * (0.2 + 0.8 * (x * 8 // width) / 7)) for v in c), (x, n * 20, x + 1, n * 20 + 20))
    for when, data in frames:
        if times and when - times[-1] < 0.035:
            continue
        im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        k = im.width / S.W
        im = im.crop([int(v * k) for v in (box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"])])
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        wide = Image.new("RGB", (width, im.height + strip.height))
        wide.paste(im, (0, 0))
        wide.paste(strip, (0, im.height))
        pics.append(wide.quantize(160, dither=Image.Dither.NONE).crop((0, 0, width, im.height)))
        times.append(when)
    ms = [max(20, round((b - a) * 100) * 10) for a, b in zip(times, times[1:])] + [1200]
    pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0)
    print("gif", path, len(pics), "frames", sum(ms) / 1000, "s", os.path.getsize(path) // 1024, "KB", flush=True)


def stills(page, out, prefix):
    pick(page, "Left ramp")
    S.shot(page, out, prefix, "playfield-tab")
    page.evaluate("document.documentElement.classList.add('light')")
    S.shot(page, out, prefix, "playfield-light")
    page.evaluate("document.documentElement.classList.remove('light')")
    view(page, "Blocks")
    page.wait_for_selector(".pf-pickbtn")
    open_picker(page)
    S.shot(page, out, prefix, "shot-picker")
    insert(page, "Left ramp").click()
    time.sleep(0.5)
    ok("a page that holds still closes the picker at once", page.locator(".pf-pop").count() == 0)


def motion(page, out, prefix):
    wait = page.wait_for_timeout
    box = page.locator(".pf-view").bounding_box()
    box["width"] = min(box["width"], 560)

    def tab():
        wait(300)
        for name in ("Left ramp", "Right ramp", "Building", "Left return lane"):
            pick(page, name)
            wait(2900)
    film(page, box, os.path.join(out, prefix + "_playfield-tab-motion.gif"), 900, tab)
    view(page, "Blocks")
    page.wait_for_selector(".pf-pickbtn")
    open_picker(page)
    wait(500)
    at = page.locator(".pf-pop").bounding_box()
    left = insert(page, "Left ramp")
    took = []

    def popup():
        wait(500)
        left.click()
        t0 = time.time()
        page.wait_for_function("!document.querySelector('.pf-pop:not(.leaving)')", timeout=5000)
        took.append(time.time() - t0)
        wait(700)
    film(page, {k: at[k] - 8 if k in "xy" else at[k] + 16 for k in at}, os.path.join(out, prefix + "_shot-picker-motion.gif"), 560, popup)
    ok("the picker closes by itself about a second after the pick", 0.9 < took[0] < 2.2, took)
    # click, then Escape at once: closed, and it stays closed; a second pick restarts the wait
    open_picker(page)
    insert(page, "Right ramp").click()
    page.keyboard.press("Escape")
    wait(100)
    ok("Escape closes it at once", page.locator(".pf-pop:not(.leaving)").count() == 0)
    open_picker(page)
    wait(1700)
    ok("an old wait does not shut a picker opened after it", page.locator(".pf-pop:not(.leaving)").count() == 1)
    one, two = insert(page, "Left ramp"), insert(page, "Building")
    one.click()
    wait(900)
    two.click()
    wait(700)
    ok("a second pick starts the wait again", page.locator(".pf-pop:not(.leaving)").count() == 1)
    wait(1200)
    ok("and it closes after that one", page.locator(".pf-pop:not(.leaving)").count() == 0)
    ok("the last pick is the block's shot", "Building" in page.locator(".bk-ws").inner_text()
       or page.locator(".bk-ws").evaluate("(e) => [...e.querySelectorAll('select')].some((s) => s.value === 'Building')"))


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    moving = "--motion" in sys.argv
    from playwright.sync_api import sync_playwright
    api, url, project, _settings = S.serve(repo)
    src = os.path.join(project, ".extract_source.json")
    with open(src, encoding="utf-8") as f:
        meta = json.load(f)
    meta["card_version"] = "1.17.0"
    with open(src, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": S.W, "height": S.H},
                                                                 device_scale_factor=2 if moving else 1)
            page.set_default_timeout(15000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            S.open_blocks(page, api, url + ("&" if "?" in url else "?") + "motion=1" if moving else url, PROGRAM)
            view(page, "Playfield")
            page.wait_for_selector(".pf-art", timeout=120000)
            (motion if moving else stills)(page, out, prefix)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
