"""PAD-2480 proof: the Color profile tab eases between looks, in the real page.

    python scripts/shot_pad2480.py <repo to run> <out dir> <prefix> <part>

still      <prefix>_color-profile.png: the page a moment after Undo (partway through the easing)
film       <prefix>_color-profile-motion.gif: two starting points, Undo, Redo
barfilm    <prefix>_colors-bar-paste-motion.gif: Copy, No change, Paste in the Colors bar on Images
tab        checks on a Spike 2 project, live clock (tab-jjp: the same on a JJP one)
bar        checks of Paste, in the Colors bar
reduced    checks with the computer set to reduce motion
Each part starts an app of its own on a scratch project, so they can run side by side. Prints ok / FAIL a line per check.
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
from shot_pad2265 import LAUNCHER  # noqa: E402
from shot_pad2343 import check, put  # noqa: E402

VIEW = {"width": 1440, "height": 900}
TALL = {"width": 1440, "height": 1900}        # for the pictures: the preview, the sliders and the curves at once
FIELDS = ("gamma", "gain", "lift", "saturation", "brightness", "contrast", "ranges", "curves")
LOOK = {"gamma": [1.6, 1.3, 0.6], "gain": [0.8, 1.0, 1.3], "saturation": 1.7, "contrast": 1.3, "brightness": 0.9,
        "ranges": [[205, 60, 30, 40, 1.6, 1.1, 0.15], [20, 50, 20, -30, 0.6, 1, 0.15]],
        "curves": {"rgb": [[0, 0], [90, 50], [180, 215], [255, 255]], "b": [[0, 20], [255, 240]]}}

# what the page shows, once a frame: every slider, the lines' shapes and how much of the old picture is left
WATCH = """() => { const T = window.__t = { rows: [], on: true }; let last = performance.now();
  const step = (now) => { const f = document.querySelector('.cp-fade');
    T.rows.push({ dt: now - last, v: [...document.querySelectorAll('.cp-controls input[type=range]')].map((e) => +e.value),
      line: [...document.querySelectorAll('.cp-curves path.cp-curve')].map((e) => e.getAttribute('d')).join(),
      fade: f ? +getComputedStyle(f).opacity : 0 });
    last = now; if (T.on) requestAnimationFrame(step); };
  requestAnimationFrame(step); }"""


def rows(page, act, ms=700):
    page.evaluate(WATCH)
    act()
    page.wait_for_timeout(ms)
    got = page.evaluate("() => { __t.on = false; return __t.rows; }")
    return got[1:]


def between(got):
    """The frames whose sliders stand on neither the first nor the last look."""
    a, b = got[0]["v"], got[-1]["v"]
    return [r for r in got if r["v"] != a and r["v"] != b]


class App:
    def __init__(self, repo, maker="stern"):
        self.maker = maker
        self.scratch = tempfile.mkdtemp(prefix="pad2480-")
        sys.path.insert(0, repo)
        from PIL import Image
        from pinball_decryptor.core import checksums
        project = self.project = os.path.join(self.scratch, "Extract")
        for i in range(4):
            path = os.path.join(project, "images", "picture_%d.png" % i)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            Image.linear_gradient("L").resize((320, 180)).convert("RGB").rotate(90 * i).save(path)
        name = "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw" if maker == "stern" else "wonka.iso"
        put(os.path.join(project, ".extract_source.json"), json.dumps({"input_path": "C:\\Cards\\" + name, "input_name": name}))
        checksums.generate_checksums(project)
        launcher = os.path.join(self.scratch, "launch.py")
        put(launcher, LAUNCHER % repo)
        settings = os.path.join(self.scratch, "settings.json")
        put(settings, json.dumps({"disclaimer_accepted": True, "last_manufacturer": maker, "manufacturers": {maker: {
            "extract_output": project, "write_assets": project, "write_original": "", "extract_input": "",
            **({"era": "spike2"} if maker == "stern" else {})}}}))
        _proc, self.url = webui_shot.start_server(
            settings, self.scratch, app_cmd=[sys.executable, launcher],
            extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(self.scratch, "titles")})

    def api(self, m, *a):
        return webui_shot.api(self.url, m, *a)

    def color(self):
        return webui_shot.state(self.url)["color"]

    def page(self, p, tab="color", bar=False, clock=False, **ctx):
        page = p.chromium.launch(channel="msedge").new_context(viewport=TALL if clock else VIEW, **ctx).new_page()
        page.set_default_timeout(20000)
        page.on("pageerror", lambda e: print("FAIL page error", e, flush=True))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open.images', '%d'); }"
                             " catch (e) {}" % bar)
        if clock:
            page.clock.install()
        page.goto(self.url + ("&" if "?" in self.url else "?") + "motion=1")
        page.wait_for_function("window.__padReady === true", timeout=60000)
        self.api("ui.pick_manufacturer", self.maker)
        if self.maker == "stern":
            self.api("ui.set_era", "spike2")
        self.api("ui.select_tab", tab)
        page.wait_for_selector(".cp-controls .cp-presets button")
        time.sleep(1.5)
        if page.get_by_role("button", name="Got it").count():
            page.get_by_role("button", name="Got it").first.click()
        return page


def start(page, app, look=LOOK):
    """Put *look* on show as its own step, then No change, so Undo and Redo go between the two."""
    app.api("color.set_params", look)
    time.sleep(0.3)
    preset(page, "No change").click()
    page.wait_for_timeout(900)


def preset(page, name):
    return page.locator(".cp-presets").get_by_role("button", name=name, exact=True)


def button(page, name):
    return page.get_by_role("button", name=name, exact=True).first


def eased(got, what, fade=True):
    mid = between(got)
    check(got[0]["v"] != got[-1]["v"], what + ": the sliders moved", got[-1])
    check(len(mid) >= 4, "%s: %d frames in between" % (what, len(mid)))
    check(len({r["line"] for r in mid}) >= 4, what + ": the lines ease")
    if fade:
        f = [r["fade"] for r in got if r["fade"] > 0]
        check(len(f) >= 4 and f == sorted(f, reverse=True) and got[-1]["fade"] == 0, what + ": the old picture fades away", f)
    ms = sum(r["dt"] for r in mid)
    check(180 < ms < 330, "%s: it takes its quarter second, %d ms" % (what, ms))
    slow = max(r["dt"] for r in got)
    print("      %s: longest frame %.0f ms" % (what, slow), flush=True)


def same(app, want):
    c = app.color()
    return all(json.dumps(c[k]) == json.dumps(want[k]) for k in FIELDS)


def tab(p, app, out, prefix):
    page = app.page(p)
    names = [q["label"] for q in app.color()["presets"]]
    print("      presets", names, "per_file", app.color()["per_file"], flush=True)
    app.api("color.set_params", LOOK)
    time.sleep(0.3)
    before = app.color()
    page.reload()                                              # the numbers set behind the page's back are on it now
    page.wait_for_selector(".cp-controls .cp-presets button")
    page.wait_for_timeout(1500)
    shown = "() => [...document.querySelectorAll('.cp-controls input[type=range]')].map((e) => +e.value)"
    at_look = page.evaluate(shown)
    eased(rows(page, preset(page, "No change").click), "a starting point")
    got = rows(page, button(page, "Undo").click)
    eased(got, "Undo to two ranges and two curves")
    check(got[-1]["v"] == at_look and same(app, before), "Undo ends exactly on the look before")
    eased(rows(page, button(page, "Redo").click), "Redo")
    eased(rows(page, button(page, "Undo").click), "Undo again")

    # interrupted by another one: goes on from what is on screen
    page.evaluate(WATCH)
    preset(page, "No change").click()
    page.wait_for_timeout(60)
    button(page, "Undo").click()
    page.wait_for_timeout(700)
    got = page.evaluate("() => { __t.on = false; return __t.rows; }")[1:]
    track = [r["v"][0] for r in got]
    jump = max(abs(a - b) for a, b in zip(track, track[1:]))
    check(jump < 0.75 * (max(track) - min(track)) or len(set(track)) > 6, "Undo partway through goes on from there", track)
    check(got[-1]["v"] == at_look, "and ends on its own look")

    # a drag, begun partway through an easing
    sl = page.locator(".cp-controls input[type=range]").nth(3)
    page.evaluate("""() => { const el = document.querySelectorAll('.cp-controls input[type=range]')[3]; window.__d = [];
      el.addEventListener('input', () => { const want = +el.value, t = performance.now();
        requestAnimationFrame(() => requestAnimationFrame(() => {
          const f = document.querySelector('.cp-fade');
          __d.push({ want, got: +el.value, num: +el.closest('.cp-slider').querySelector('input[type=number]').value,
            fade: f ? +getComputedStyle(f).opacity : 0, ms: performance.now() - t }); })); }); }""")
    sl.scroll_into_view_if_needed()
    b = sl.bounding_box()
    y = b["y"] + b["height"] / 2
    page.evaluate("() => { [...document.querySelectorAll('.cp-presets button')].find((e) => e.textContent.trim() === 'No change').click(); }")
    page.wait_for_function("() => { const f = document.querySelector('.cp-fade'); return f && +getComputedStyle(f).opacity > 0; }")
    page.mouse.move(b["x"] + b["width"] * 0.7, y)
    page.mouse.down()
    for i in range(20):
        page.mouse.move(b["x"] + b["width"] * (0.7 - i * 0.02), y)
        page.wait_for_timeout(16)
    page.mouse.up()
    page.wait_for_timeout(700)
    d = page.evaluate("__d")
    check(len(d) > 8 and all(r["fade"] == 0 and abs(r["num"] - r["want"]) < 0.3 for r in d), "a drag follows the pointer, nothing easing", d[:4])
    c = app.color()
    check(c["gain"][0] == page.evaluate(shown)[3] and all(c[k] == v for k, v in (("gamma", [1, 1, 1]), ("saturation", 1), ("contrast", 1),
          ("ranges", []), ("curves", {}))) and c["gain"][1:] == [1, 1], "no halfway number was saved", c)

    # an arrow key partway through steps from the real number
    button(page, "Undo").click()
    page.wait_for_timeout(600)
    eased(rows(page, button(page, "Undo").click), "Undo the starting point")
    page.evaluate("() => { [...document.querySelectorAll('.cp-presets button')].find((e) => e.textContent.trim() === 'No change').click();"
                  " document.querySelectorAll('.cp-controls input[type=range]')[3].focus(); }")
    page.wait_for_function("() => { const f = document.querySelector('.cp-fade'); return f && +getComputedStyle(f).opacity > 0; }")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(600)
    check(app.color()["gain"] == [1.01, 1, 1], "an arrow key partway steps from the real number", app.color()["gain"])

    if app.color()["per_file"]:
        got = rows(page, page.get_by_role("button", name="Whole screen overlay").click)
        check(not between(got) and not any(r["fade"] for r in got), "another profile comes up at once", len(between(got)))
    page.context.browser.close()


def bar(p, app, out, prefix):
    page = app.page(p, tab="images", bar=True)
    app.api("color.set_file")
    app.api("color.set_params", LOOK)
    app.api("color.panel_open")
    page.wait_for_timeout(900)
    before = app.color()
    button(page, "Copy").click()
    eased(rows(page, preset(page, "No change").click), "a starting point in the bar", fade=False)
    got = rows(page, button(page, "Paste").click)
    eased(got, "Paste", fade=False)
    check(same(app, before), "Paste saved exactly what was copied")
    eased(rows(page, button(page, "Undo").click), "Undo in the bar", fade=False)
    page.context.browser.close()


def reduced(p, app, out, prefix):
    page = app.page(p, reduced_motion="reduce")
    start(page, app)
    for name in ("Undo", "Redo"):
        got = rows(page, button(page, name).click)
        check(got[0]["v"] != got[-1]["v"] and not between(got) and not any(r["fade"] for r in got), "reduced motion: %s is at once" % name)
    page.context.browser.close()


def film_of(page, sel, scale, top=None, bottom=None):
    """A film of *sel*, or only from the top of *top* to the end of *bottom* in it."""
    import shot_pad2294_motion as M
    b = page.locator(sel).first.bounding_box()
    y = page.locator(top).first.bounding_box()["y"] - 8 if top else b["y"]
    end = page.locator(bottom).last.bounding_box() if bottom else b
    b["y"], b["height"] = y, min(end["y"] + end["height"] + 8, TALL["height"]) - y
    print("      filmed", b, flush=True)

    class Film(M.Film):
        many = True
    f = Film(page, b, scale)
    f.start()
    return f


EASING = "() => document.getAnimations().some((a) => a.effect.target === document.documentElement)"      # core/lookease.js


def tap(f, el, ms=300):
    f.click(*f.over(el))
    f.until(EASING)
    f.run(ms)
    f.still(900)


def still(p, app, out, prefix):
    page = app.page(p, clock=True)
    start(page, app)
    f = film_of(page, ".cp-grid", 1)
    f.still(100)
    app.api("color.undo", False)
    f.until("() => !document.querySelector('.cp-presets .on')")
    page.clock.run_for(60)
    for _ in range(2):
        page.evaluate("__step(20)")
        page.clock.run_for(20)
    page.screenshot(path=os.path.join(out, prefix + "_color-profile.png"), animations="allow", clip=f.clip)
    page.context.browser.close()


def film(p, app, out, prefix):
    page = app.page(p, clock=True)
    start(page, app)
    f = film_of(page, ".cp-grid", 0.75)
    f.still(900)
    tap(f, button(page, "Undo"))
    tap(f, preset(page, "Recommended"))
    tap(f, button(page, "Undo"))
    tap(f, button(page, "Redo"))
    f.save(os.path.join(out, prefix + "_color-profile-motion.gif"), False)
    page.context.browser.close()


def barfilm(p, app, out, prefix):
    page = app.page(p, tab="images", bar=True, clock=True)
    app.api("color.set_file")
    app.api("color.set_params", LOOK)
    app.api("color.panel_open")
    page.clock.run_for(900)
    time.sleep(1)
    button(page, "Copy").click()
    preset(page, "No change").click()
    for _ in range(20):
        page.clock.run_for(50)
        time.sleep(0.05)
    f = film_of(page, ".cpd-panel", 0.8, bottom=".cpd-panel .cp-controls")
    f.still(900)
    for _ in range(2):
        tap(f, button(page, "Paste"))
        tap(f, button(page, "Undo"))
    f.save(os.path.join(out, prefix + "_colors-bar-paste-motion.gif"), False)
    page.context.browser.close()


def main():
    repo, out, prefix, part = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    t = time.time()
    try:
        with sync_playwright() as p:
            app = App(repo, "jjp" if part.endswith("-jjp") else "stern")
            globals()[part.replace("-jjp", "")](p, app, out, prefix)
    finally:
        webui_shot.stop_all()
    print("done %s in %.0f s" % (part, time.time() - t), flush=True)


if __name__ == "__main__":
    main()
