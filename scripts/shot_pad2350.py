"""PAD-2350's pictures: the attract preview playing on the Attract tab, and the start menu preview on the Attract menu
tab, of a COPY of a Stern Spike 2 project (never the owner's own folder: opening one can write its caches).

    python scripts/shot_pad2350.py <repo> <project copy> <out> [--prefix before] [--motion] [--still] [--round]
                                [--menu]

--motion films both previews as real speed GIFs; --still opens the page with motion turned off, waits 15 s and says
whether anything moved; --menu does the start menu alone; --round plays two whole rounds and writes when each slide came up (<out>/round.json)."""

import io
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot                                              # noqa: E402
from shot_pr101 import LAUNCHER                                # noqa: E402
from shot_pr107 import Film                                    # noqa: E402

VIEW = {"width": 1500, "height": 1000}


def main():
    repo, project, out = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    motion, still, whole = ("--motion" in sys.argv), ("--still" in sys.argv), ("--round" in sys.argv)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2350-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_START_MENU_SCHEMES": os.path.join(scratch, "schemes.json"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    bad = 0
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            ctx = browser.new_context(viewport=VIEW, reduced_motion="reduce" if still else "no-preference")
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1" if not still else url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)

            def got_it():
                for _ in range(8):
                    t = page.get_by_text("Got it", exact=True)
                    if not t.count() or not t.first.is_visible():
                        return
                    t.first.click()
                    time.sleep(0.4)

            def shot(name):
                page.mouse.move(2, 2)
                time.sleep(0.6)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name, flush=True)

            menu, s = "--menu" in sys.argv, {}
            api("ui.select_tab", "attract")
            for _ in range(0 if menu else 240):                                    # the card is read on a worker
                s = (webui_shot.state(url).get("tabs") or webui_shot.state(url)).get("attract") or {}
                if s.get("reading") is False:
                    break
                time.sleep(0.5)
            got_it()
            print("attract:", s.get("available"), s.get("why"), "screens", s.get("pages"), flush=True)
            if menu:
                pass
            elif prefix == "before":
                shot("attract")
            else:
                bad |= attract(page, shot, out, motion, still, whole)
            api("ui.select_tab", "attractmenu")
            time.sleep(6)
            got_it()
            if prefix == "before":
                to_screen(page)
                shot("startmenu")
            else:
                bad |= startmenu(page, shot, out, motion, still)
            print("page errors:", errors, flush=True)
            bad |= bool(errors)
            browser.close()
    finally:
        webui_shot.stop_all()
    return int(bad)


KEY = "() => { const e = document.querySelector('.at-stage'); return e ? e.dataset.round + '/' + e.dataset.key : ''; }"


def box(page, sel):
    b = page.locator(sel).first.bounding_box()
    return {"x": max(0, b["x"] - 8), "y": max(0, b["y"] - 8), "width": b["width"] + 16, "height": b["height"] + 16}


def frozen(page, clip, what, secs=15):
    """0 when nothing in ``clip`` changes for ``secs``."""
    page.mouse.move(2, 2)
    time.sleep(2)
    from PIL import Image, ImageChops
    look = lambda: Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")      # noqa: E731
    one, moved = look(), []
    for k in range(secs // 3):
        time.sleep(3)
        d = ImageChops.difference(one, look())
        if d.getbbox():
            moved.append(((k + 1) * 3, d.getbbox(), max(hi for _lo, hi in d.getextrema())))
    print(what, "motion off:", "nothing moved" if not moved else "MOVED %s" % moved, "in", secs, "s", flush=True)
    return int(bool(moved))


def attract(page, shot, out, motion, still, whole):
    page.wait_for_function("() => { const e = document.querySelector('.at-stage'); return e && e.dataset.key; }", timeout=90000)
    page.locator(".at-both").first.evaluate("e => e.scrollIntoView({block: 'start'})")
    page.wait_for_function("() => document.querySelector('.at-stage img, .at-stage video')", timeout=60000)
    time.sleep(2)
    play = page.locator(".at-play-row button").nth(1)
    step = page.locator(".at-play-row button").nth(2)
    if still:
        shot("attract-still")
        bad = frozen(page, box(page, ".at-both"), "attract")
        was, off = page.evaluate(KEY), play.is_disabled()
        step.click()
        time.sleep(1.5)
        print("attract: Play is off:", off, "| a step by hand:", was, "->", page.evaluate(KEY), flush=True)
        return bad | (not off) | (was == page.evaluate(KEY))
    if whole:
        page.evaluate("""() => { const e = document.querySelector('.at-stage'); window.__ups = [];
            const say = () => window.__ups.push([performance.now(), e.dataset.round, e.dataset.key]);
            new MutationObserver((l) => { if (l.some((m) => m.attributeName === 'data-key')) say(); })
              .observe(e, { attributes: true });
            new MutationObserver(() => { if (e.dataset.playing && !window.__on) { window.__on = performance.now(); } })
              .observe(e, { attributes: true }); }""")
        play.click()
        end = time.time() + 1200
        while time.time() < end:
            time.sleep(2)
            r, on = page.evaluate("() => { const e = document.querySelector('.at-stage'); return [e.dataset.round, e.dataset.playing]; }")
            if r == "2" or not on:
                break
        ups = page.evaluate("() => ({ on: window.__on, ups: window.__ups })")
        with open(os.path.join(out, "round.json"), "w", encoding="utf-8") as f:
            json.dump(ups, f)
        print("round: %d screens came up, ended in round %s, playing %r" % (len(ups["ups"]), r, on), flush=True)
        return r != "2"
    play.click()
    page.wait_for_function("() => document.querySelector('.at-stage').dataset.playing", timeout=60000)
    if motion:
        film = Film(page, box(page, ".at-both"))
        end = time.time() + 26
        while time.time() < end:                                    # 7 a second: a film behind the words makes a big GIF
            film.snap()
            time.sleep(0.11)
        film.save(os.path.join(out, "after_attract-motion.gif"), 700)
    else:
        time.sleep(12)
        shot("attract")
        page.locator(".at-both").first.screenshot(path=os.path.join(out, "after_attract-preview.png"))
    was = page.evaluate(KEY)
    play.click()
    time.sleep(6)
    print("attract: at", was, "stopped at", page.evaluate(KEY), flush=True)
    return 0


def to_screen(page):
    screen = page.locator(".pm-screen-wrap").first
    screen.evaluate("e => e.scrollIntoView({block: 'center'})")
    for _ in range(12):                                             # the welcome tips, one after the other
        time.sleep(0.8)
        t = page.get_by_text("Got it", exact=True)
        if t.count() and t.first.is_visible():
            t.first.click()
    screen.evaluate("e => e.scrollIntoView({block: 'center'})")
    time.sleep(1)


def startmenu(page, shot, out, motion, still):
    to_screen(page)
    play = page.locator(".pm-play").first
    if still:
        shot("startmenu-still")
        bad = frozen(page, box(page, ".pm-screen-wrap"), "start menu")
        print("start menu: Play is off:", play.is_disabled(), flush=True)
        return bad | (not play.is_disabled())
    play.click()
    if motion:
        film = Film(page, box(page, ".pm-screen-wrap"))
        film.roll(18)
        film.save(os.path.join(out, "after_startmenu-motion.gif"), 960)
    else:
        time.sleep(5)
        shot("startmenu")
    label = play.inner_text()
    page.locator(".pm-screen").first.click(position={"x": 6, "y": 6})
    time.sleep(1)
    print("start menu: the button said", label, "and after a click on the picture says", play.inner_text(), flush=True)
    return label.strip() != "Stop" or play.inner_text().strip() != "Play"


if __name__ == "__main__":
    sys.exit(main())
