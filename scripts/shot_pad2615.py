"""PAD-2615 proof: Quiet hours as a dial, Play times as a week grid, Themes by date as a year ring.

    python scripts/shot_pad2615.py <repo> <out dir> before|after [--only service-menu|themes|play-options|spike3-list]
                                   [--motion] [--light]

Stills of the Service menu tab, the Themes tab (both on a scratch Godzilla project, its card read in place,
PAD2615_CARD) and the Play Options tab (a Chicago Gaming stand-in). --motion also records each picture being dragged,
and a value typed in its box, as a GIF at real speed, and prints what each drag saved. Nothing is written to a card.
Needs Playwright (the user site-packages one) and the installed Edge.
"""
import io
import json
import math
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad2450 as cgc  # noqa: E402

CARD = os.environ.get("PAD2615_CARD") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2"
                                          r"\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw")
CARD3 = os.environ.get("PAD2615_CARD3") or (r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike3"
                                            r"\pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw")
BASE = r"C:\tmp\PAD-2615"
KEYS = ["game_history", "quiet_hours", "play_times", "boot_timer", "themes"]
STAGED = {"quiet_hours": {"start": "22:00", "end": "08:00", "volume": 20},
          "play_times": {"open": "08:00", "close": "21:00", "pin": "2580", "minutes": 90},
          "scene_variants": {"names": ["Standard", "Christmas", "Sam's birthday", "Halloween"], "on": True,
                             "dates": {"2": {"from": "12-01", "to": "01-06"}, "3": {"from": "12-14", "to": "12-14"},
                                       "4": {"from": "10-20", "to": "10-31"}}},
          "service_menu": {"on": KEYS, "pages": [{"id": "ex", "name": "Extras", "keys": KEYS, "under": "machine"}]}}
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""
#: a pointer drawn on the page: a screenshot leaves the real one out
POINTER = """() => { const p = document.createElement('div'); p.id = 'shot-pointer';
  p.style.cssText = 'position:fixed;z-index:99999;pointer-events:none;width:0;height:0;left:0;top:0';
  p.innerHTML = '<svg width="22" height="26" viewBox="0 0 22 26"><path d="M2 2v19l5-5 3 8 4-2-3-7h7z" fill="#fff" stroke="#000" stroke-width="1.5"/></svg>';
  document.body.appendChild(p);
  addEventListener('pointermove', (e) => { p.style.left = e.clientX - 2 + 'px'; p.style.top = e.clientY - 2 + 'px'; }, true); }"""


class App:
    """The app served on a scratch project, with a page open on it."""

    def __init__(self, repo, pw, kind="godzilla", card=CARD, light=False, size=(1440, 1000)):
        os.makedirs(BASE, exist_ok=True)
        self.scratch = tempfile.mkdtemp(prefix="shot-", dir=BASE)
        self.kind = kind
        settings = os.path.join(self.scratch, "settings.json")
        env = {"PYTHONPATH": site.getusersitepackages()}
        conf = {"disclaimer_accepted": True, "last_manufacturer": "cgc" if kind == "cgc" else "stern"}
        if light:
            conf["theme"] = "light"
        if kind == "cgc":
            self.project = cgc.stand_in("cgm", self.scratch)
            env["PAD_CGM_MODES_DIR"] = os.path.join(self.scratch, "cgm_modes")
        else:
            self.project = os.path.join(self.scratch, "Godzilla")
            os.makedirs(self.project)
            sys.path.insert(0, repo)
            from pinball_decryptor.core.extract_source import write_extract_source
            write_extract_source(self.project, card)
            with open(os.path.join(self.project, ".staged_changes.json"), "w", encoding="utf-8") as f:
                json.dump(STAGED, f)
            conf["manufacturers"] = {"stern": {"extract_input": card, "extract_output": self.project,
                                               "write_assets": self.project}}
        with open(settings, "w", encoding="utf-8") as f:
            json.dump(conf, f)
        launcher = os.path.join(self.scratch, "launch.py")
        with open(launcher, "w", encoding="utf-8") as f:
            f.write(LAUNCHER % repo)
        webui_shot.REPO = repo
        self.proc, self.url = webui_shot.start_server(settings, self.scratch, app_cmd=[sys.executable, launcher],
                                                      extra_env=env)
        self.browser = pw.chromium.launch(channel="msedge")
        self.page = self.browser.new_page(viewport={"width": size[0], "height": size[1]},
                                          color_scheme="light" if light else "dark")
        self.errors = []
        self.calls = []                                     # every setter call the page makes, in order
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("request", self._seen)
        self.page.add_init_script("try { for (const k of ['pad.log.open', 'pad.colorbar.open', 'pad.colorbar.open.themes'])"
                                  " localStorage.setItem(k, '0'); localStorage.setItem('pad.hint.mymachines', '1'); }"
                                  " catch (e) {}")
        self.page.goto(self.url)
        self.page.wait_for_function("window.__padReady === true", timeout=60000)
        self.api("ui.pick_manufacturer", conf["last_manufacturer"])

    def _seen(self, r):
        body = r.post_data if r.method == "POST" else ""
        if body and any(k in body for k in ("set_quiet", "set_play_times", "set_dates", "set_option")):
            self.calls.append(body)

    def api(self, m, *a):
        return webui_shot.api(self.url, m, *a)

    def tab(self, tab, wait, secs=120):
        self.api("ui.select_tab", tab)
        self.page.wait_for_selector(wait, timeout=secs * 1000)
        self.page.wait_for_timeout(2500)
        for b in self.page.get_by_role("button", name="Got it").all():
            if b.is_visible():
                b.click()
        self.page.mouse.move(5, 5)

    def staged(self):
        with open(os.path.join(self.project, ".staged_changes.json"), encoding="utf-8") as f:
            return json.load(f)

    def close(self):
        print("page errors:", self.errors, flush=True)
        self.browser.close()
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except Exception:                                   # noqa: BLE001
            self.proc.kill()
        shutil.rmtree(self.scratch, ignore_errors=True)


def open_screen(repo, pw, name, light=False, size=(1440, 1000)):
    """The app with screen *name* showing, and the selector of the box round its picture."""
    if name == "play-options":
        app = App(repo, pw, "cgc", light=light, size=size)
        app.api("ui.set", "extract", "output", app.project)
        app.api("ui.select_tab", "modes")
        time.sleep(5)
        app.api("modes.cgm_new", "Life")
        app.api("ui.select_tab", "titleopts")
        app.api("titleopts.set_option", "quiet_hours", "22:00 08:00 40")
        app.tab("titleopts", ".tq")
        app.page.locator(".tq").first.evaluate("e => e.scrollIntoView({block: 'center'})")
    elif name == "spike3-list":                 # no map there: the times stand in the plain list
        app = App(repo, pw, card=CARD3, light=light, size=size)
        app.tab("svcmenu", ".sm-our .mm-play")
        app.page.locator(".sm-our .mm-quiet").first.evaluate("e => e.scrollIntoView({block: 'start'})")
    else:
        app = App(repo, pw, light=light, size=size)
        if name == "themes":
            app.tab("themes", ".themes-card")
        else:
            app.tab("svcmenu", ".sm-key-play_times .mm-play")
            app.page.locator(".mm-tile.sm-key-game_history").first.evaluate("e => e.scrollIntoView({block: 'start'})")
            app.page.evaluate("() => { for (let e = document.querySelector('.mm-tile.sm-key-game_history'); e; e = e.parentElement)"
                              " if (e.scrollTop > 60) { e.scrollTop -= 60; break; } }")
    app.page.wait_for_timeout(700)
    return app


class Film:
    """Screenshots of one part of the page while something is done to it, saved as a GIF at real speed."""

    def __init__(self, page, box):
        self.page, self.box, self.shots = page, box, []

    def snap(self):
        from PIL import Image
        self.shots.append((time.time(), Image.open(io.BytesIO(self.page.screenshot(clip=self.box))).convert("RGB")))

    def hold(self, secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            self.snap()

    def drag(self, points):
        """The pointer to the first of *points*, down, through the others, up."""
        m = self.page.mouse
        m.move(*points[0])
        self.hold(0.4)
        m.down()
        for a, b in zip(points, points[1:]):
            m.move(*b)
            self.snap()
        self.hold(0.3)
        m.up()
        self.hold(0.7)

    def save(self, path):
        ends = [at for at, _im in self.shots[1:]] + [time.time()]
        ims = [im.quantize(96) for _at, im in self.shots]
        ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                    duration=[max(20, int(1000 * (e - at))) for (at, _im), e in zip(self.shots, ends)])
        print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, when = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    light = "--light" in sys.argv
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for name in ("service-menu", "themes", "play-options", "spike3-list"):
            if only not in ("", name) or (name == "spike3-list" and not only):
                continue
            app = open_screen(repo, pw, name, light)
            try:
                app.page.screenshot(path=os.path.join(out, "%s_%s.png" % (when, name)))
                print("shot", name, flush=True)
                if "--motion" in sys.argv and name in MOTION:
                    app.page.evaluate(POINTER)
                    MOTION[name](app, os.path.join(out, "%s_%s-motion.gif" % (when, name)))
            finally:
                app.close()
    if FAULTS:
        sys.exit("WRONG: " + ", ".join(FAULTS))


def middle(loc):
    b = loc.bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def round_points(page, svg, start, degrees, steps=22):
    """From *start* round the middle of *svg* by *degrees* (clockwise)."""
    cx, cy = middle(svg)
    dx, dy = start[0] - cx, start[1] - cy
    out = [start]
    for i in range(1, steps + 1):
        a = math.radians(degrees * i / steps)
        out.append((cx + dx * math.cos(a) - dy * math.sin(a), cy + dx * math.sin(a) + dy * math.cos(a)))
    return out


def clip_of(page, sel, pad=10):
    b = page.locator(sel).first.bounding_box()
    return {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad), "width": b["width"] + 2 * pad, "height": b["height"] + 2 * pad}


def expect(what, got, want):
    """*got*, a value or a function asked until it is *want* (the app can take seconds to answer), against *want*."""
    if callable(got):
        ask, t0 = got, time.time()
        got = ask()
        while got != want and time.time() - t0 < 12:
            time.sleep(0.2)
            got = ask()
    print("OK  " if got == want else "BAD ", what, got, "" if got == want else "want %s" % (want,), flush=True)
    if got != want:
        FAULTS.append(what)


def shown(knob):
    return knob.get_attribute("aria-valuenow")


def film_service(app, path):
    page = app.page
    quiet, play = page.locator(".mm-tile.sm-key-quiet_hours"), page.locator(".mm-tile.sm-key-play_times")
    a, b = clip_of(page, ".mm-tile.sm-key-quiet_hours"), clip_of(page, ".mm-tile.sm-key-play_times")
    film = Film(page, {**a, "height": b["y"] + b["height"] - a["y"]})
    page.evaluate("() => { window.__tiles = 0; addEventListener('dragstart', () => { window.__tiles++; }, true); }")
    heights = page.evaluate("() => [...document.querySelectorAll('.mm-tile')].filter(e => e.querySelector('.sa')).map(e =>"
                            " [e.offsetHeight, e.offsetTop])")
    print("tile heights and tops", heights, flush=True)
    dial, knob = quiet.locator(".sa-dial"), quiet.locator(".sa-knob")
    film.hold(0.6)
    film.drag(round_points(page, dial, middle(knob.nth(1)), -30))           # the start, two hours back
    expect("one save for a drag", lambda: len(app.calls), 1)
    expect("quiet hours dragged", lambda: app.staged()["quiet_hours"], {"start": "20:00", "end": "08:00", "volume": 20})
    expect("its box", lambda: quiet.locator("input[type=time]").first.input_value(), "20:00")
    quiet.locator("input[type=time]").nth(1).fill("10:07")
    film.hold(1.0)
    expect("the end typed: its handle", lambda: shown(knob.nth(0)), str(10 * 60 + 7))
    film.drag(round_points(page, dial, middle(knob.nth(1)), 30))
    expect("a typed end is kept", lambda: app.staged()["quiet_hours"], {"start": "22:00", "end": "10:07", "volume": 20})
    grip, week = play.locator(".sa-edge .sa-grip"), play.locator(".sa-week").bounding_box()
    hour = week["width"] / 232 * 192 / 24
    x, y = middle(grip.nth(0))
    film.drag([(x + hour * 2.5 * i / 16, y) for i in range(17)])            # the close, two and a half hours on
    expect("play times dragged", lambda: app.staged()["play_times"], {"open": "08:00", "close": "23:30", "pin": "2580", "minutes": 90})
    play.locator("input[type=time]").first.fill("15:00")
    film.hold(1.0)
    expect("the open typed: its handle", lambda: shown(play.locator(".sa-edge").nth(1)), str(15 * 60))
    expect("no tile was dragged", page.evaluate("window.__tiles"), 0)
    film.save(path)
    # away from the film: Escape puts it back, the arrow keys save once, a click changes nothing
    n = len(app.calls)
    pts = round_points(page, dial, middle(knob.nth(1)), 60, 6)
    page.mouse.move(*pts[0])
    page.mouse.down()
    for p in pts[1:]:
        page.mouse.move(*p)
    expect("while dragging the box follows", lambda: quiet.locator("input[type=time]").first.input_value(), "02:00")
    page.keyboard.press("Escape")
    page.mouse.up()
    page.mouse.click(*middle(knob.nth(0)))
    page.wait_for_timeout(300)
    expect("Escape and a click save nothing", (len(app.calls) - n, quiet.locator("input[type=time]").first.input_value()), (0, "22:00"))
    knob.nth(1).focus()
    page.keyboard.down("ArrowRight")
    page.keyboard.down("ArrowRight")
    page.keyboard.up("ArrowRight")
    page.wait_for_timeout(500)
    expect("two arrow steps, one save", lambda: (len(app.calls) - n, app.staged()["quiet_hours"]["start"]), (1, "22:30"))
    # pulled past the other end it stops there: never quiet
    page.keyboard.press("Tab")
    pts = round_points(page, dial, middle(knob.nth(1)), 230, 24)
    page.mouse.move(*pts[0])
    page.mouse.down()
    for p in pts[1:]:
        page.mouse.move(*p)
    page.mouse.up()
    page.wait_for_timeout(600)
    expect("pulled past the end", lambda: app.staged()["quiet_hours"], {"start": "10:07", "end": "10:07", "volume": 20})
    both = lambda: [shown(knob.nth(i)) for i in (0, 1)]                      # noqa: E731
    expect("and shows it", both(), ["607", "607"])
    page.wait_for_timeout(2500)
    expect("and still does", both(), ["607", "607"])
    page.screenshot(path=path.replace("-motion.gif", "-never.png"))


def film_themes(app, path):
    page = app.page
    ring, knob = page.locator(".sa-year"), page.locator(".sa-year .sa-knob")
    page.set_viewport_size({"width": 1440, "height": 1560})                 # the ring and Christmas's card in one view
    page.wait_for_timeout(700)
    a, b = clip_of(page, ".themes-year"), page.locator(".themes-card").nth(1).bounding_box()
    top = max(a["y"], 60)
    film = Film(page, {**a, "width": 790, "y": top, "height": b["y"] + b["height"] - top})
    days = lambda n: app.staged()["scene_variants"]["dates"][str(n)]        # noqa: E731
    boxes = page.locator(".themes-card").nth(1).locator(".themes-days")
    film.hold(0.6)
    film.drag(round_points(page, ring, middle(knob.nth(0)), 25 * 360 / 366))   # Christmas's last day, 25 days on
    expect("one save for a drag", lambda: len(app.calls), 1)
    expect("Christmas dragged", lambda: days(2), {"from": "12-01", "to": "01-31"})
    expect("its boxes", lambda: boxes.locator("select").evaluate_all("l => l.map(e => e.value)"), ["1", "12", "31", "1"])
    app.api("themes.set_dates", 2, "11-15", "01-31")
    film.hold(1.0)
    expect("the first day picked: its handle", lambda: shown(knob.nth(1)), "319")
    band = page.locator(".sa-year .sa-on").nth(2).evaluate("e => { const p = e.getPointAtLength(e.getTotalLength() / 2)"
                                                           ".matrixTransform(e.getScreenCTM()); return [p.x, p.y]; }")
    film.drag(round_points(page, ring, tuple(band), -30 * 360 / 366))       # Halloween, both ends
    expect("a band moves both days", lambda: days(4), {"from": "09-20", "to": "10-01"})
    film.save(path)
    # a one-day theme's last day pulled back past its first stays one day
    pts = round_points(page, ring, middle(knob.nth(2)), -20, 8)
    n = len(app.calls)
    page.mouse.move(*pts[0])
    page.mouse.down()
    for p in pts[1:]:
        page.mouse.move(*p)
    page.mouse.up()
    page.wait_for_timeout(400)
    expect("one day stays one day", (days(3), len(app.calls) - n), ({"from": "12-14", "to": "12-14"}, 0))


def film_options(app, path):
    page = app.page
    dial, knob = page.locator(".tq .sa-dial"), page.locator(".tq .sa-knob")
    film = Film(page, clip_of(page, ".card:has(.tq .sa-dial)", 4))
    value = lambda: next(json.loads(c) for c in reversed(app.calls))        # noqa: E731
    film.hold(0.6)
    film.drag(round_points(page, dial, middle(knob.nth(0)), 37.5))          # the end, two and a half hours on
    expect("one save for a drag", lambda: len(app.calls), 1)
    expect("the value kept", lambda: value().get("args", value().get("a")), ["quiet_hours", "22:00 10:30 40"])
    page.locator(".tq input[type=time]").first.fill("19:00")
    film.hold(1.0)
    expect("the start typed: its handle", lambda: shown(knob.nth(1)), str(19 * 60))
    band = dial.locator(".sa-on").evaluate("e => { const p = e.getPointAtLength(e.getTotalLength() / 2)"
                                           ".matrixTransform(e.getScreenCTM()); return [p.x, p.y]; }")
    film.drag(round_points(page, dial, tuple(band), 45))
    expect("the shaded part moves both", lambda: value().get("args", value().get("a")), ["quiet_hours", "22:00 13:30 40"])
    film.save(path)
    app.tab("modes", "body")
    page.wait_for_timeout(1500)
    page.screenshot(path=path.replace("-motion.gif", "-modes.png"))


FAULTS = []
MOTION = {"service-menu": film_service, "themes": film_themes, "play-options": film_options}

if __name__ == "__main__":
    main()
