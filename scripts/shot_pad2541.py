"""PAD-2541 proof: the loading screen, the screensaver and the pinball game, on the real app.

    python scripts/shot_pad2541.py <out dir> <part> [--app DIR]

Parts: before, loading, rooms, saver, game, menus, langs, webkit.  Each starts its own app, so they can run side by side.
--app runs another checkout's app (the "before" part).  Muted, headless, its own settings.
"""
import argparse
import base64
import io
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

VIEW = {"width": 1300, "height": 860}
WORKING = 3541       # a wide table with four flippers that works all its special parts in its first seconds


def app(scratch, app_dir=None, lang="en"):
    settings = os.path.join(scratch, "s.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "ui_language": lang}, f)
    if app_dir:
        webui_shot.REPO = os.path.abspath(app_dir)
    path = os.pathsep.join([webui_shot.REPO, site.getusersitepackages()])
    return webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": path, "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"})[1]


def link(url, extra="motion=1"):
    return url + ("&" if "?" in url else "?") + extra


class Film:
    """The page as it moves, at the speed it moves: Chromium's own screencast, saved as a GIF at 25 pictures a second."""

    def __init__(self, page):
        self.cdp, self.shots = page.context.new_cdp_session(page), []
        self.cdp.on("Page.screencastFrame", self._frame)

    def _frame(self, e):
        self.shots.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def start(self):
        self.shots.clear()
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 1300, "maxHeight": 860})

    def stop(self, path, width=700, colors=255):
        from PIL import Image
        self.cdp.send("Page.stopScreencast")
        t0, end, at, out = self.shots[0][0], self.shots[-1][0], 0, []
        for n in range(int((end - t0) * 25)):
            while at + 1 < len(self.shots) and self.shots[at + 1][0] <= t0 + n / 25:
                at += 1
            im = Image.open(io.BytesIO(self.shots[at][1])).convert("RGB")
            out.append(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS))
        # a palette in which a small bright lamp counts for nearly as much as a wide dark floor
        import numpy as np
        px = np.concatenate([np.asarray(im).reshape(-1, 3) for im in out[::max(1, len(out) // 12)]]) >> 2
        seen, n = np.unique(px.astype(np.uint32) @ np.array([4096, 64, 1], dtype=np.uint32), return_counts=True)
        many = np.repeat(seen, np.ceil(n ** 0.35).astype(int))
        many = np.stack([many >> 12, (many >> 6) & 63, many & 63], 1).astype(np.uint8) * 4 + 1
        pal = Image.fromarray(many[None, :, :]).quantize(colors)
        out = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in out]
        out[0].save(path, save_all=True, append_images=out[1:], duration=[40] * (len(out) - 1) + [900], loop=0, optimize=False)
        print(os.path.basename(path), len(out), "frames,", len(self.shots), "seen,", round(os.path.getsize(path) / 1e6, 1), "MB")


def opened(b, url, extra="motion=1", **kw):
    page = b.new_page(viewport=kw.pop("viewport", VIEW), **kw)
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(link(url, extra))
    page.wait_for_function("window.__padReady === true", timeout=60000)
    page.wait_for_function("!document.getElementById('page-boot')", timeout=20000)
    return page


def gear(page, name=None, sub=None, shot=None):
    page.locator(".topbar button").last.click()
    page.wait_for_selector(".menu .mi")
    time.sleep(.5)
    if name is not None:
        page.locator(".menu .mi").filter(has_text=name).first.hover()
        time.sleep(.5)
    if sub:
        page.locator(".menu .mi").filter(has_text=sub).first.click()
    if shot:
        page.screenshot(path=shot)


def loading(b, url, out, prefix, film, quick=False):
    """The starting screen, held up as a slow start holds it: the app has not answered the page yet."""
    page = b.new_page(viewport=VIEW)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    held = []
    page.route("**/api/state*", lambda r: held.append(r))
    page.goto(link(url, "motion=1&table=15"), wait_until="commit")
    # filmed from the first moment: the parts fade in over three seconds
    if film:
        f = Film(page)
        f.start()
    if prefix == "after":
        page.wait_for_selector("#page-boot.lit", timeout=15000)
        print("workers while loading:", len(page.workers))
    if film and quick:                     # an app that is ready after half a second
        page.wait_for_timeout(500)
    else:
        page.wait_for_timeout(4200)
        if not film:
            page.screenshot(path=os.path.join(out, prefix + "_loading.png"))
        else:
            page.wait_for_timeout(2300)
    held[0].continue_()
    if film:
        page.wait_for_timeout(1800)
        f.stop(os.path.join(out, prefix + ("_loading_quick" if quick else "_loading") + "-motion.gif"), 600, 128)
    page.wait_for_function("!document.getElementById('page-boot')", timeout=20000)
    page.wait_for_timeout(200)
    print("workers once the app is up:", len(page.workers), "errors:", errors)
    assert not page.workers and not errors
    page.close()


def rooms(b, url, out):
    """The loading screen's other looks: a small window, and with less motion asked for."""
    for name, view, more in (("small", {"width": 900, "height": 620}, {}), ("still", VIEW, {"reduced_motion": "reduce"})):
        page = b.new_page(viewport=view, **more)
        errors, held = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/api/state*", lambda r: held.append(r))
        page.goto(link(url, "motion=1&table=%d" % (4 + len(name))), wait_until="commit")
        page.wait_for_selector("#page-boot.lit", timeout=15000)
        page.wait_for_timeout(4200)
        page.screenshot(path=os.path.join(out, "after_loading_%s.png" % name))
        print(name, "errors:", errors)
        assert not errors
        page.close()


def menus(b, url, out, prefix):
    page = opened(b, url)
    gear(page, shot=os.path.join(out, prefix + "_gear_menu.png"))
    page.keyboard.press("Escape")
    gear(page, "Appearance", shot=os.path.join(out, prefix + "_appearance.png"))
    print("errors:", page.errors)


def saver(b, url, out):
    page = opened(b, url)
    page.evaluate("window.hits = []; for (const t of ['keydown','click','mousedown','keyup']) document.addEventListener(t, (e) => hits.push(t))")
    show = "import('/static/js/arcade/saver.js').then((m) => m.showSaver())"
    up, gone = "!!document.querySelector('.arc-saver.lit')", "!document.querySelector('.arc-saver')"
    # the menu row, with the hand still on the mouse
    gear(page, "Appearance", "Show the screensaver now")
    page.wait_for_function(up)
    page.wait_for_timeout(1800)
    page.mouse.move(700, 500)
    page.mouse.move(720, 520)
    page.wait_for_function(gone, timeout=3000)
    for what, act in (("key", lambda: page.keyboard.press("k")), ("click", lambda: page.mouse.click(300, 300)),
                      ("wheel", lambda: page.mouse.wheel(0, 200))):
        page.wait_for_timeout(1500)
        page.evaluate("hits.length = 0")
        page.evaluate(show)
        page.wait_for_function(up)
        act()
        page.wait_for_function(gone, timeout=3000)
        page.wait_for_timeout(100)
        assert page.evaluate("hits.length") == 0, (what, page.evaluate("hits"))
        assert not page.workers, "a worker is left"
        print(what, "brings the app back and does nothing else")
    # how it hands over to the app: it opens up from the ball
    page.wait_for_timeout(400)
    f = Film(page)
    page.evaluate(show)
    page.wait_for_function(up)
    page.wait_for_timeout(700)
    f.start()
    page.wait_for_timeout(1400)
    page.keyboard.press("k")
    page.wait_for_timeout(1900)
    f.stop(os.path.join(out, "after_screensaver_exit-motion.gif"), 640, 128)
    # off until its row is ticked, then it comes by itself: the clock is moved on, not waited for
    on = "import('/static/js/core/store.js').then((m) => (m.state.shellx || {}).screensaver === true)"
    assert not page.evaluate(on), "on before anyone asked"
    gear(page, "Appearance", "Screensaver after 10 minutes")
    page.wait_for_function(on, timeout=5000)
    page.evaluate("import('/static/js/arcade/saver.js').then((m) => { m.startSaver(); const now = Date.now; Date.now = () => now() + 11 * 60000; })")
    page.wait_for_function(up, timeout=40000)
    print("comes by itself after ten minutes")
    f = Film(page)
    f.start()
    page.wait_for_timeout(5500)
    f.stop(os.path.join(out, "after_screensaver-motion.gif"))
    page.screenshot(path=os.path.join(out, "after_screensaver.png"))
    page.evaluate("import('/static/js/core/store.js').then((m) => { m.state.shell.running = true; })")
    page.wait_for_function(gone, timeout=3000)
    print("leaves when a job starts; errors:", page.errors)
    assert not page.errors


def game(b, url, out):
    page = opened(b, url)
    gear(page, sub="Play mini-game")
    page.wait_for_selector(".arc-game canvas")
    page.wait_for_function("document.querySelector('.arc-no input').value > 0")
    page.fill(".arc-no input", "3")
    page.keyboard.press("Enter")
    page.wait_for_timeout(700)
    assert page.input_value(".arc-no input") == "3"
    page.screenshot(path=os.path.join(out, "after_game_start.png"))
    f = Film(page)
    f.start()
    page.keyboard.down("Space")
    page.wait_for_timeout(500)
    page.keyboard.up("Space")
    end = time.time() + 6.5
    while time.time() < end:                              # both flippers, over and over: the picture shows them move
        for k in ("ArrowLeft", "ArrowRight"):
            page.keyboard.down(k)
            page.wait_for_timeout(110)
            page.keyboard.up(k)
            page.wait_for_timeout(130)
    f.stop(os.path.join(out, "after_game-motion.gif"))
    page.screenshot(path=os.path.join(out, "after_game.png"))
    # every style on the same table, the game going on
    score, f = page.evaluate("document.querySelector('.arc-no input').value"), Film(page)
    f.start()
    names = []
    for i in range(7):
        page.keyboard.press("s") if i % 2 else page.locator(".arc-bar .btn").nth(1).click()
        names.append(page.inner_text(".arc-style"))
        for k in ("ArrowLeft", "ArrowRight", "ArrowLeft"):
            page.keyboard.down(k)
            page.wait_for_timeout(120)
            page.keyboard.up(k)
            page.wait_for_timeout(180)
        if i == 2:
            page.screenshot(path=os.path.join(out, "after_game_style.png"))
    f.stop(os.path.join(out, "after_game_style-motion.gif"))
    print("styles:", names, "same table:", page.evaluate("document.querySelector('.arc-no input').value") == score)
    assert len(set(names)) == 6
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    page.wait_for_selector(".arc-say")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_selector(".arc-say", state="detached")
    end = time.time() + 150
    while time.time() < end and not page.locator(".arc-score").count():
        page.keyboard.down("ArrowDown")
        page.wait_for_timeout(300)
        page.keyboard.up("ArrowDown")
        page.wait_for_timeout(300)
    page.wait_for_selector(".arc-score")
    page.screenshot(path=os.path.join(out, "after_game_over.png"))
    print("game over, score", page.inner_text(".arc-score"), "best kept", page.evaluate("localStorage.getItem('pad.arcade.best')"))
    page.keyboard.press("e")
    page.keyboard.press("m")
    assert page.evaluate("['sound', 'music'].map((k) => localStorage.getItem('pad.arcade.' + k)).join()") == "1,1"
    page.locator(".arc-bar").screenshot(path=os.path.join(out, "after_sound_buttons.png"))
    page.keyboard.press("n")
    page.wait_for_function("document.querySelector('.arc-no input').value !== '3'")
    page.keyboard.press("Escape")
    page.wait_for_selector(".arc-game", state="detached")
    page.wait_for_timeout(200)
    print("workers after closing:", len(page.workers), "errors:", page.errors)
    assert not page.workers and not page.errors


def langs(b, url_of, out):
    from PIL import Image
    got = []
    for lang in ("de", "es", "fr", "en-GB"):
        page = opened(b, url_of(lang), viewport={"width": 1100, "height": 760})
        page.evaluate("import('/static/js/arcade/game.js').then((m) => m.openPinball())")
        page.wait_for_selector(".arc-tip")
        page.wait_for_timeout(1500)
        got.append(Image.open(io.BytesIO(page.screenshot())).convert("RGB"))
        print(lang, page.inner_text(".arc-tip"), "|", page.inner_text(".arc-bar").replace("\n", " "),
              "cut:", page.evaluate("[...document.querySelectorAll('.arc-bar span, .arc-bar button')].filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline').length"))
        page.close()
    sheet = Image.new("RGB", (2200, 1520))
    for i, im in enumerate(got):
        sheet.paste(im, (i % 2 * 1100, i // 2 * 760))
    sheet.save(os.path.join(out, "after_languages.png"))


SIX = """async (list) => {
  const { startArcade } = await import('/static/js/arcade/engine.js');
  document.body.innerHTML = ''; document.body.style.cssText = 'margin:0;background:#06070c;display:flex;flex-wrap:wrap;overflow:hidden';
  const w = Math.floor(innerWidth / Math.min(3, list.length)), h = Math.floor(innerHeight / Math.ceil(list.length / 3));
  for (const seed of list) { const c = document.createElement('canvas'); c.width = w; c.height = h; c.style.cssText = `width:${w}px;height:${h}px`; document.body.append(c);
    startArcade(c, { w, h, dpr: 1, mode: 'saver', seed }, () => {}); }
}"""


ROLL = """async (list) => {
  const [{ makeTable }, { Game }, { Painter }] = await Promise.all(['table', 'rules', 'draw'].map((n) => import('/static/js/arcade/' + n + '.js')));
  document.body.innerHTML = ''; document.body.style.cssText = 'margin:0;background:#06070c;display:flex;overflow:hidden';
  const w = Math.floor(innerWidth / 2), h = innerHeight, all = [];
  for (const n of list) { const box = document.createElement('div'), c = document.createElement('canvas'); box.style.cssText = `width:${w}px;height:${h}px;overflow:hidden;position:relative`;
    c.style.cssText = `position:absolute;bottom:0;left:50%;transform:translateX(-50%)`; box.append(c); document.body.append(box);
    const game = new Game(makeTable(n), 'game'), paint = new Painter(c); paint.size(w * 2, Math.round(h * 2.6), 1); paint.table(game.table); game.sim.balls.length = 0; all.push({ game, paint, next: 0 }); }
  let last = 0; const loop = (now) => { const k = last ? Math.min(12, Math.round((now - last) * 0.24)) : 1; last = now;
    for (const o of all) { const S = o.game.sim; for (let i = 0; i < k; i++) S.step();
      if (S.t > o.next) { o.next = S.t + 1.7; S.balls.length = 0; for (const l of o.game.table.ins) S.addBall(l.x, 425, 0, 60); } o.paint.frame(o.game); }
    requestAnimationFrame(loop); }; requestAnimationFrame(loop);
}"""


def roll(b, url, out, name="after_roll-motion.gif"):
    """Balls dropped into the inlanes of a usual table and a wide one, close up: they roll onto the resting flippers."""
    page = opened(b, url, viewport={"width": 1200, "height": 420})
    f = Film(page)
    page.evaluate(ROLL, [next_table(page, False), next_table(page, True)])
    page.wait_for_timeout(500)
    f.start()
    page.wait_for_timeout(5100)
    f.stop(os.path.join(out, name), 900, 128)
    assert not page.errors, page.errors
    page.close()


def next_table(page, wide):
    return page.evaluate("async (wide) => { const { makeTable } = await import('/static/js/arcade/table.js'); for (let s = 1; ; s++) if (!!makeTable(s).wide === wide) return s; }", wide)


def tables(b, url, out):
    """Six kinds of table side by side, and one wide table working its special parts, all playing themselves."""
    page = opened(b, url, viewport={"width": 1290, "height": 1640})
    kinds = page.evaluate("""async () => { const { makeTable } = await import('/static/js/arcade/table.js'), got = [], had = {};
      for (const [wide, n] of [[0, 2], [0, 3], [0, 4], [1, 2], [1, 3], [1, 4]]) for (let s = 1; s < 4000; s++) { const t = makeTable(s);
        if (!!t.wide === !!wide && t.flippers.length === n && t.mechs.length >= (wide ? 3 : 2) && !had[t.theme]) { had[t.theme] = 1; got.push(s); break; } }
      return got; }""")
    assert len(kinds) == 6, kinds
    page.evaluate(SIX, kinds)
    page.wait_for_timeout(5000)
    page.screenshot(path=os.path.join(out, "after_tables.png"))
    print("tables", kinds, "errors:", page.errors)
    page.close()
    page = opened(b, url, viewport={"width": 560, "height": 860})
    f = Film(page)
    page.evaluate(SIX, [WORKING])
    f.start()
    page.wait_for_timeout(9500)
    f.stop(os.path.join(out, "after_tables-motion.gif"), 400, 128)
    assert not page.errors
    page.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("part")
    ap.add_argument("--app")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.webkit.launch() if a.part == "webkit" else p.chromium.launch(channel="msedge", args=["--mute-audio"])
            if a.part == "langs":
                langs(b, lambda lang: app(tempfile.mkdtemp(prefix="pad2541_"), lang=lang), out)
                return
            url = app(tempfile.mkdtemp(prefix="pad2541_"), a.app)
            if a.part == "before":
                loading(b, url, out, "before", True)
                menus(b, url, out, "before")
            elif a.part == "loading":
                loading(b, url, out, "after", False)
                loading(b, url, out, "after", True)
                loading(b, url, out, "after", True, quick=True)
            elif a.part == "rooms":
                rooms(b, url, out)
            elif a.part == "menus":
                menus(b, url, out, "after")
            elif a.part == "saver":
                saver(b, url, out)
            elif a.part == "roll":
                roll(b, url, out)
            elif a.part == "tables":
                tables(b, url, out)
            elif a.part == "game":
                game(b, url, out)
            elif a.part == "webkit":
                # the second time without drawing in workers, as on a Mac before macOS 13.3
                for name, before in (("worker", ""), ("page", "delete window.OffscreenCanvas")):
                    page = b.new_page(viewport=VIEW)
                    page.errors = []
                    page.on("pageerror", lambda e, p=page: p.errors.append(str(e)))
                    if before:
                        page.add_init_script(before)
                    page.goto(link(url, "motion=1"))
                    page.wait_for_function("window.__padReady === true && !document.getElementById('page-boot')", timeout=60000)
                    page.evaluate("import('/static/js/arcade/game.js').then((m) => m.openPinball())")
                    page.wait_for_selector(".arc-tip")
                    page.wait_for_timeout(1500)
                    page.screenshot(path=os.path.join(out, "webkit_%s.png" % name))
                    # the screensaver half way through opening up onto the app, then gone
                    page.keyboard.press("Escape")
                    page.wait_for_function("!document.querySelector('.arc-tip')", timeout=5000)
                    page.evaluate("import('/static/js/arcade/saver.js').then((m) => m.showSaver())")
                    page.wait_for_selector(".arc-saver.lit")
                    page.wait_for_timeout(1000)
                    page.keyboard.press("k")
                    page.wait_for_timeout(300)
                    page.screenshot(path=os.path.join(out, "webkit_%s_exit.png" % name))
                    page.wait_for_function("!document.querySelector('.arc-saver')", timeout=5000)
                    print("webkit, drawn by the", name, "- workers:", len(page.workers), "errors:", page.errors)
                    page.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
