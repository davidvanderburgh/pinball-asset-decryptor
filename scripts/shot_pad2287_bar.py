"""PAD-2287 proof shots: the top bar, its fit at several widths, its switcher's menu, and its names sliding out.

    python scripts/shot_pad2287_bar.py <out dir> <before|after>

A made-up project and game; muted, headless, its own settings.
"""
import io
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2311 import FIT  # noqa: E402

CURSOR = """() => { const c = document.createElement('div'); c.id = 'fakeptr';
  c.style.cssText = 'position:fixed;left:-40px;top:0;z-index:99999;pointer-events:none;width:16px;height:22px;background:#fff;'
    + 'clip-path:polygon(0 0,0 78%,28% 62%,46% 100%,64% 92%,46% 56%,80% 54%);filter:drop-shadow(0 0 1px #000)';
  document.body.appendChild(c); addEventListener('mousemove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true); }"""
MOVES = """() => new Promise((ok) => { const b = document.querySelector('.topbar'), seen = []; let n = 0;
  const go = () => { const v = b.dataset.tight + '|' + b.dataset.room + '|' + [...b.children].map((c) => Math.round(c.getBoundingClientRect().left)).join();
    if (seen[seen.length - 1] !== v) seen.push(v); if (++n < 30) requestAnimationFrame(go); else ok(seen.length < 2 ? 0 : seen.slice(0, 3)); };
  go(); })"""
SLOW = 2
NAMES = "Always show button names in the top bar"


def main():
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2287bar_")
    project = os.path.join(scratch, "Godzilla Pro 1.12 my music" if prefix != "long" else
                           "Godzilla Premium 1.12 with every song from my record collection v7")
    os.makedirs(project)
    settings = os.path.join(scratch, "s.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}} if prefix != "none" else {}}, f)
    url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
        "PAD_UI_NO_UPDATE_CHECK": "1"})[1]
    from PIL import Image
    from playwright.sync_api import sync_playwright
    errors = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1300, "height": 860})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.mouse.move(400, 500)
            time.sleep(1)
            page.screenshot(path=os.path.join(out, prefix + "_topbar.png"))
            for w in (1600, 1300, 1100, 1000, 900, 760, 640):
                page.set_viewport_size({"width": w, "height": 860})
                time.sleep(.5)
                print(w, page.evaluate(FIT), "room:", page.evaluate("document.querySelector('.topbar').dataset.room"),
                      "moves:", page.evaluate(MOVES))
            if prefix == "after":
                page.set_viewport_size({"width": 1300, "height": 860})
                time.sleep(.5)
                for w in (1300, 1100, 900):          # nothing overflows with a name out
                    page.set_viewport_size({"width": w, "height": 860})
                    time.sleep(.4)
                    for sel in (".sx-mach-open", ".sx-cg-open", ".sx-rep-btn", ".sx-discord-btn", ".sx-don-btn"):
                        if not page.locator(sel).count():
                            continue
                        page.mouse.move(400, 500)
                        time.sleep(.4)
                        page.hover(sel)
                        time.sleep(.5)
                        got = page.evaluate("(s) => { const b = document.querySelector('.topbar'), e = b.querySelector(s);"
                                            " return [Math.round(e.getBoundingClientRect().width), b.scrollWidth - b.clientWidth,"
                                            " b.dataset.tight, e.matches(':hover')]; }", sel)
                        print(w, sel, "width/over/tight/still under pointer", got)
                page.set_viewport_size({"width": 1300, "height": 860})
                sw = page.locator("[aria-label='Project menu']")
                sw.hover()
                time.sleep(1.2)
                page.screenshot(path=os.path.join(out, "tip.png"), clip={"x": 0, "y": 0, "width": 700, "height": 200})
                sw.click()
                page.get_by_text("Switch manufacturer or era").hover()
                time.sleep(.7)
                page.screenshot(path=os.path.join(out, "after_topbar_menu.png"))
                page.keyboard.press("Escape")
                page.click("[aria-label='My machines']")
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "machines.png"))
                mach = """() => [!!document.querySelector('.mach-frame'),
                    Math.round(document.querySelector('.sx-mach-open').getBoundingClientRect().width)]"""
                print("My machines, panel open / button width: open", page.evaluate(mach))
                page.click("[aria-label='My machines']")
                page.mouse.move(400, 500)
                time.sleep(.8)
                print("  closed by its button", page.evaluate(mach))
                page.click("[aria-label='My machines']")
                time.sleep(.6)
                r = page.locator(".mach-drop").bounding_box()
                print("  panel", r)
                page.mouse.click(min(1296, r["x"] + r["width"] + 8), 700)
                time.sleep(.8)
                print("  closed by a click beside it", page.evaluate(mach))
                print("bar height", page.evaluate("document.querySelector('.topbar').offsetHeight"))
                page.add_style_tag(content=".tip, .tipbox, [role=tooltip] { visibility: hidden !important; }")
                page.evaluate(CURSOR)
                cdp = page.context.new_cdp_session(page)
                cdp.send("Animation.enable")
                cdp.send("Animation.setPlaybackRate", {"playbackRate": 1 / SLOW})
                frames, times = [], []
                clip = {"x": 0, "y": 0, "width": 1300, "height": 520}

                def grab(sec):
                    end = time.time() + sec * SLOW
                    while time.time() < end:
                        if times and time.time() - times[-1] < .036 * SLOW:
                            time.sleep(.004)
                            continue
                        times.append(time.time())
                        frames.append(Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB"))

                def go(sel):
                    r = page.locator(sel).bounding_box()
                    page.mouse.move(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
                grab(.4)
                go(".sx-mach-open")
                grab(.9)
                page.mouse.down()
                page.mouse.up()
                grab(1.1)
                page.mouse.down()
                page.mouse.up()
                grab(.4)
                go(".sx-proj-btn")
                grab(.4)
                page.mouse.down()
                page.mouse.up()
                grab(.6)
                r = page.get_by_text("Switch manufacturer or era").bounding_box()
                page.mouse.move(r["x"] + 60, r["y"] + 8)
                grab(1.1)
                page.keyboard.press("Escape")
                grab(.4)
                for sel in (".sx-cg-open", ".sx-don-btn", ".sx-discord-btn", ".sx-rep-btn"):
                    if page.locator(sel).count():
                        go(sel)
                        grab(.9)
                go("[aria-label='Settings']")       # the gear's tick that keeps every name out
                page.mouse.down()
                page.mouse.up()
                grab(.5)
                r = page.get_by_text("Appearance", exact=True).bounding_box()
                page.mouse.move(r["x"] + 30, r["y"] + 8)
                grab(.7)
                r = page.get_by_text(NAMES).bounding_box()
                page.mouse.move(r["x"] + 60, r["y"] + 8)
                grab(.5)
                page.screenshot(path=os.path.join(out, "after_topbar_names_menu.png"))
                page.mouse.down()
                page.mouse.up()
                grab(.3)
                page.mouse.move(650, 300)
                grab(1.3)
                times.append(times[-1] + .5 * SLOW)
                ms = [max(20, int((b2 - a) * 1000 / SLOW)) for a, b2 in zip(times, times[1:])]
                frames[0].save(os.path.join(out, "after_topbar-motion.gif"), save_all=True, append_images=frames[1:],
                               duration=ms, loop=0, optimize=False)
                print("gif frames", len(frames), "ms", sum(ms))
                pick = [frames[int(len(frames) * k / 11)] for k in range(11)]
                sheet = Image.new("RGB", (1300, 520 * 11))
                for k, im in enumerate(pick):
                    sheet.paste(im, (0, 520 * k))
                sheet.save(os.path.join(out, "sheet.png"))
                cdp.send("Animation.setPlaybackRate", {"playbackRate": 1})
                page.mouse.move(400, 500)
            if prefix == "after":        # every name out, then back to icons for the rest
                page.wait_for_timeout(500)
                page.screenshot(path=os.path.join(out, "after_topbar_names.png"))
                for w in (1600, 1300, 1100, 1000, 900, 640):
                    page.set_viewport_size({"width": w, "height": 860})
                    page.wait_for_timeout(500)
                    print("names", w, page.evaluate(FIT)["over"], "out:", page.evaluate(
                        "[...document.querySelectorAll('.topbar .sx-fold[data-out]')].map((e) => e.getAttribute('aria-label')"
                        " + ' ' + Math.round(e.getBoundingClientRect().width))"), "room/tight:", page.evaluate(
                        "[document.querySelector('.topbar').dataset.room, document.querySelector('.topbar').dataset.tight]"),
                        "moves:", page.evaluate(MOVES))
                    if w == 900:
                        page.screenshot(path=os.path.join(out, "names900.png"), clip={"x": 0, "y": 0, "width": 900, "height": 44})
                page.set_viewport_size({"width": 1300, "height": 860})
                page.click("[aria-label='Settings']")
                page.get_by_text("Appearance", exact=True).hover()
                page.get_by_text(NAMES).click()
                page.wait_for_timeout(600)
                print("off again, still out:", page.evaluate("document.querySelectorAll('.topbar .sx-fold[data-out]').length"))
            if prefix == "after":        # two machines on and new code for one; then the hint a new user gets
                page.evaluate("""async () => { const m = await import(new URL('js/core/store.js', document.querySelector('script[type=module][src]').src.replace(/js\\/.*$/, '')).href);
                    m.state.shellx.machines = { ...m.state.shellx.machines, online: { a: true, b: true }, newer_count: 1 }; }""")
                for _ in range(2):       # any change to the page's state draws the bar again
                    page.click(".sx-cg-open")
                    time.sleep(.6)
                strip = {"x": 0, "y": 0, "width": 700, "height": 150}
                page.mouse.move(400, 500)
                time.sleep(.5)
                page.screenshot(path=os.path.join(out, "lit.png"), clip=strip)
                page.hover(".sx-mach-open")
                time.sleep(.6)
                page.screenshot(path=os.path.join(out, "lit_open.png"), clip=strip)
                new = b.new_page(viewport={"width": 1300, "height": 860})
                # webui_shot marks the hint as seen; this page is a new user's
                new.add_init_script("const g = Storage.prototype.getItem; Storage.prototype.getItem = function (k) {"
                                    " return k === 'pad.hint.mymachines' ? null : g.call(this, k); };")
                new.goto(url)
                new.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(1)
                new.screenshot(path=os.path.join(out, "hint.png"), clip=strip)
            print("page errors:", errors)
            b.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
