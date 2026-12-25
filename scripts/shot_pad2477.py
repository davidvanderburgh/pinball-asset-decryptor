"""PAD-2477 proof: Project > Change history as a timeline, and the revision graph, on a project with a week of work.

    python scripts/shot_pad2477.py <repo to run> <out dir> <prefix> [stills] [light] [scrub] [goback] [revisions] [same] [smooth]

stills     <prefix>_history.png and <prefix>_revisions.png; from the timeline on also -scrubbed and -goback
light      the timeline in the light theme
scrub, goback, revisions     looping GIFs at the app's real speed (<prefix>_<screen>-motion.gif)
same       goes back from the timeline and from the list's button on two copies of the project, and returns: same files?
smooth     frame times of a drag along the states left of 25 and of 200 kept in a week
Prints ok / FAIL a line per check.
"""
import json
import os
import random
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2265 import LAUNCHER  # noqa: E402
from shot_pad2343 import DAY, check, differing, put, state, wav  # noqa: E402

CARD = r"C:\Cards\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"       # a name only: nothing here reads a card
VIEW = {"width": 1300, "height": 900}
SOUNDS = 24
LINES = ["GODZILLA", "MOTHRA", "RODAN", "KING GHIDORAH", "MECHAGODZILLA", "GIGAN", "EBIRAH", "HEDORAH"]
# (days ago, hour, what was done, built)
WEEK = [(6, 10.1, "aaa", ""), (6, 10.4, "aat", ""), (6, 11.2, "t", ""), (6, 14.5, "aaaaam", ""), (6, 15.1, "l", "rev 1"),
        (5, 19.2, "aa", ""), (5, 19.6, "tt", ""), (5, 20.3, "a", "rev 2"),
        (4, 9.0, "m", ""), (4, 9.3, "ml", ""), (4, 12.8, "aaat", ""), (4, 18.4, "a", ""), (4, 21.7, "ttt", "rev 3"),
        (2, 8.6, "aaaaaaaa", ""), (2, 9.1, "l", ""), (2, 13.4, "mm", ""), (2, 16.0, "at", "rev 4"),
        (1, 10.0, "a", ""), (1, 10.2, "aa", ""), (1, 11.9, "t", ""), (1, 17.3, "aaam", ""), (1, 20.8, "ll", "rev 5"),
        (0, 0.0, "at", ""), (0, 0.0, "aaa", ""), (0, 0.0, "mt", "")]


# going back takes about 2 s here, as it does on a real project: long enough to see it, and to cancel it
SLOWLY = '''
import time
from pinball_decryptor.core import time_machine as TM
real = TM._prepare
def slowly(project, p, todo, roots, state, cancel, say):
    for i in range(20):
        if cancel and cancel():
            raise TM.Cancelled("Canceled.")
        say("Getting the files ready", i, 20)
        time.sleep(0.1)
    return real(project, p, todo, roots, state, cancel, say)
TM._prepare = slowly
'''


def make_project(repo, scratch, week=WEEK):
    """A small extraction and *week*'s work on it, a kept state after each step."""
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums, history_log, staged_changes, time_machine
    project = os.path.join(scratch, "Godzilla Extract")
    mine = os.path.join(scratch, "My sounds")
    for i in range(1, SOUNDS + 1):
        wav(os.path.join(project, "audio", "idx%04d.wav" % i), i)
    text = {i + 1: "" for i in range(len(LINES))}

    def write_text():
        put(os.path.join(project, "text", "strings.tsv"), "id\toriginal\treplacement\n"
            + "".join("%d\t%s\t%s\n" % (i, LINES[i - 1], text[i]) for i in text))
    write_text()
    put(os.path.join(project, ".extract_source.json"),
        json.dumps({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}))
    checksums.generate_checksums(project)
    for n in range(7):
        wav(os.path.join(mine, "take %d.wav" % (n + 1)), 31 + n, 2)
    now, rnd, lines = time.time(), random.Random(7), []
    midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    recent = [i for i, s in enumerate(week) if not s[0]]
    for at, (ago, hour, done, built) in enumerate(week):
        # today's are minutes old, so they are today's at any hour the script runs
        when = midnight - ago * DAY + hour * 3600 if ago else max(midnight + 1, now - 660 * (len(recent) - recent.index(at)))
        events, d = [], staged_changes.load(project)
        for c in done:
            if c == "a":
                rel, src = "audio/idx%04d.wav" % rnd.randint(1, SOUNDS), os.path.join(mine, "take %d.wav" % rnd.randint(1, 6))
                if d.setdefault("audio", {}).get(rel) == src:
                    src = os.path.join(mine, "take 7.wav")
                d["audio"][rel] = src
                events.append("audio  %s  replacement picked: %s" % (rel, src))
            elif c == "l":
                d.setdefault("audio_levels", {})["audio/idx%04d.wav" % rnd.randint(1, SOUNDS)] = -float(at + 1)
                events.append("audio  level changed")
            elif c == "t":
                i = rnd.randint(1, len(LINES))
                text[i] = "%s %d" % (LINES[i - 1], at + 1)
                events.append("text  %s -> %s" % (LINES[i - 1], text[i]))
            else:
                put(os.path.join(project, "modes", "mode_%d" % at, "blocks.json"),
                    json.dumps({"name": "mode_%d" % at, "seconds": 30 + rnd.randint(0, 99), "scripts": [], "vars": []}))
                events.append("mode  mode_%d saved" % at)
        staged_changes.save(project, d)
        write_text()
        if built:
            events.append("write  build finished: godzilla %s.raw" % built)
        lines += ["%s  %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)), e) for e in events]
        put(history_log.path_for(project), "\n".join(lines) + "\n")
        if time_machine.take(project, "Built godzilla %s.raw" % built if built else "", now=when + 30) is None:
            raise SystemExit("step %d changed nothing" % at)
    lineage(project, 9)
    return project


def lineage(project, n):
    """*n* cards built from the project on two computers, two of them over an older one."""
    over = {4: 2, 7: 5}
    revs = [{"rev": i, "print": "p%02d" % i, "parent": "p%02d" % over.get(i, i - 1) if i > 1 else "stock",
             "parent_rev": over.get(i, i - 1), "name": "godzilla rev %d.raw" % i, "built": "2026-12-%02d 20:%02d" % (10 + i, i),
             "host": "GARAGE" if i in (4, 5, 6) else "OFFICE"} for i in range(1, n + 1)]
    put(os.path.join(project, ".pad-lineage.json"), json.dumps(
        {"format": 1, "source": {"print": "stock", "status": "official", "name": os.path.basename(CARD)},
         "stock": {"print": "stock", "label": "Godzilla LE 1.16.0"}, "revs": revs}))


class App:
    """The app of *repo* on a scratch project, and pages on it."""

    def __init__(self, repo, week=WEEK):
        self.repo = repo
        self.scratch = tempfile.mkdtemp(prefix="pad2477-")
        self.project = make_project(repo, self.scratch, week)
        launcher = os.path.join(self.scratch, "launch.py")
        put(launcher, (LAUNCHER % repo).replace("sys.argv = ", SLOWLY + "sys.argv = ", 1))
        settings = os.path.join(self.scratch, "settings.json")
        put(settings, json.dumps({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_output": self.project, "write_assets": self.project, "write_original": "", "extract_input": "", "era": "spike2"}}}))
        _proc, self.url = webui_shot.start_server(
            settings, self.scratch, app_cmd=[sys.executable, launcher],
            extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                       "PAD_TIME_KEEPER": "1", "PAD_TITLE_CACHE": os.path.join(self.scratch, "titles")})

    def api(self, m, *a):
        return webui_shot.api(self.url, m, *a)

    def page(self, p, motion=False, tab="audio", theme="dark", clock=True):
        page = p.chromium.launch(channel="msedge").new_page(viewport=VIEW)
        page.set_default_timeout(20000)
        page.on("pageerror", lambda e: print("FAIL page error", e, flush=True))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
        if motion and clock:
            page.clock.install()
        page.goto(self.url + (("&" if "?" in self.url else "?") + "motion=1" if motion else ""))
        page.wait_for_function("window.__padReady === true", timeout=60000)
        self.api("ui.pick_manufacturer", "stern")
        self.api("ui.set_era", "spike2")
        self.api("ui.set_theme", theme)
        self.api("ui.select_tab", tab)
        time.sleep(3)
        if page.get_by_role("button", name="Got it").count():
            page.get_by_role("button", name="Got it").first.click()
        return page

    def history(self, page):
        self.api("shellx.change_history")
        page.wait_for_function("document.querySelectorAll('.sx-tm-row.now').length === 1")
        time.sleep(1)


def pick(page, i, extra=""):
    """The point *i* (oldest first) is where the playhead's panel stands."""
    page.locator(".sx-tk-pt").nth(i).locator(".sx-tk-dot").click(force=True)
    page.wait_for_function("i => document.querySelector('.sx-tk-head').getAttribute('aria-valuenow') == i + 1", arg=i)
    time.sleep(0.4)


def ask(page):
    page.locator(".sx-tk-here").get_by_role("button", name="Go back to this point").click()
    page.wait_for_selector("text=This changes:")
    time.sleep(0.4)


def shot(page, out, name):
    page.screenshot(path=os.path.join(out, name + ".png"))


def stills(p, app, out, prefix, theme="dark", tail=""):
    page = app.page(p, theme=theme)
    app.history(page)
    shot(page, out, "%s_history%s" % (prefix, tail))
    if page.locator(".sx-tk").count():
        pick(page, 11)
        shot(page, out, "%s_history%s-scrubbed" % (prefix, tail))
        ask(page)
        page.get_by_role("button", name="Yes").click()
        page.wait_for_function("document.querySelectorAll('.sx-tk-arc').length === 1 && !document.querySelector('.sx-tk.playing')")
        time.sleep(1)
        shot(page, out, "%s_history%s-goback" % (prefix, tail))
    page.context.browser.close()
    if tail:
        return
    page = app.page(p, tab="extract")
    page.locator(".x-rg").scroll_into_view_if_needed()
    time.sleep(0.5)
    shot(page, out, "%s_revisions" % prefix)
    page.context.browser.close()


def light(p, app, out, prefix):
    stills(p, app, out, prefix, "light", "-light")


def film_class():
    import shot_pad2294_motion as M
    from PIL import Image

    class Film(M.Film):
        """One palette for all frames, with the timeline's few colored pixels in it: they are too few to win a place."""

        def save(self, path, slow):
            inks = self.page.evaluate("""() => ['--accent', '--ok', '--info', '--err', '--cp-ink'].map((v) => {
              const i = document.body.appendChild(document.createElement('i')); i.style.color = `var(${v})`;
              const c = getComputedStyle(i).color.match(/[0-9]+/g).slice(0, 3).map(Number); i.remove(); return c; })""")
            pick = [im for im, _ms, _m in self.frames[::max(1, len(self.frames) // 10)]]
            w, h = pick[0].size
            sheet = Image.new("RGB", (w, h * len(pick) + 100 * len(inks) * 4))
            for i, im in enumerate(pick):
                sheet.paste(im, (0, i * h))
            under = pick[0].getpixel((20, h // 2))
            for i, ink in enumerate(inks):
                for k in range(4):                        # the color and its way to the panel's
                    f = k / 4
                    sheet.paste(tuple(round(a + (b - a) * f) for a, b in zip(ink, under)),
                                (0, h * len(pick) + 100 * (i * 4 + k), w, h * len(pick) + 100 * (i * 4 + k + 1)))
            pal = sheet.quantize(256, method=Image.Quantize.MEDIANCUT)
            real, Image.Image.quantize = Image.Image.quantize, None
            try:
                Image.Image.quantize = lambda im, *a, **k: real(im, palette=pal, dither=Image.Dither.NONE) if "palette" in k \
                    else real(im, *a, **k)
                super().save(path, slow)
            finally:
                Image.Image.quantize = real
    return Film


def film(page, sel, grow=0, scale=0.8):
    import shot_pad2294_motion as M
    b = page.locator(sel).last.bounding_box()
    f = film_class()(page, {"x": b["x"], "y": b["y"], "width": b["width"], "height": b["height"] + grow}, scale)
    f.start()
    return f


def drag(f, x0, x1, y, ms):
    import shot_pad2294_motion as M
    n = max(1, ms // M.STEP)
    for i in range(1, n + 1):
        t = i / n
        f.move(x0 + (x1 - x0) * t * t * (3 - 2 * t), y)
        f.run(M.STEP)


def scrub(p, app, out, prefix):
    page = app.page(p, motion=True)
    app.history(page)
    f = film(page, ".modal")
    dot = page.locator(".sx-tk-dot")
    at = lambda i: f.over(dot.nth(i))  # noqa: E731
    last = dot.count() - 1                              # PAD thins out the older states by itself
    y = at(0)[1] - 30
    f.move(at(last)[0], y)
    f.still(700)
    page.mouse.down()
    drag(f, at(last)[0], at(6)[0], y, 1700)
    f.still(700)
    drag(f, at(6)[0], at(15)[0], y, 900)
    page.mouse.up()
    f.run(300)
    f.still(1200)
    f.save(os.path.join(out, "%s_history-scrub-motion.gif" % prefix), False)
    page.context.browser.close()


def goback(p, app, out, prefix):
    page = app.page(p, motion=True)
    app.history(page)
    f = film(page, ".modal")
    x, y = f.over(page.locator(".sx-tk-dot").nth(8))
    f.still(500)
    f.click(x, y - 20)
    f.run(300)
    f.still(700)
    f.click(*f.over(page.locator(".sx-tk-here .btn")))
    f.until("() => document.body.innerText.includes('This changes:')")
    f.run(260)
    f.still(700)
    n = page.locator(".sx-tm-row").count()
    f.click(*f.over(page.get_by_role("button", name="Yes")))
    f.until("() => !!document.querySelector('.sx-tk.playing')")
    f.run(1500)
    for _ in range(12):                                 # the files are done in real time, the page moves in the film's
        f.run(200)
        time.sleep(0.15)
        if not page.locator(".sx-tk.playing").count() and page.locator(".sx-tm-row").count() > n:
            break
    f.run(700)
    f.still(1500)
    check(page.locator(".sx-tk-arc").count() == 1, "the film ends on the project gone back")
    f.save(os.path.join(out, "%s_history-goback-motion.gif" % prefix), False)
    page.context.browser.close()


def revisions(p, app, out, prefix):
    lineage(app.project, 6)
    page = app.page(p, tab="extract", motion=True)
    page.locator(".x-rg").scroll_into_view_if_needed()
    time.sleep(0.5)
    check(page.locator(".x-rg .new").count() == 0, "the first look at the graph stands still")
    f = film(page, ".x-rg", grow=60, scale=1.0)
    for n in (7, 8):
        f.still(700)
        lineage(app.project, n)
        app.api("extract.refresh_project")
        f.until("() => [...document.querySelectorAll('.x-rg-title b')].some(b => b.textContent.includes('%d'))" % n)
        f.run(960)
    check(page.locator(".x-rg circle.new").count() == 1, "only the new revision moves")
    f.still(900)
    f.click(*f.over(page.locator(".x-rg-more")))
    f.run(300)
    f.still(1000)
    f.click(*f.over(page.locator(".x-rg-more")))
    f.run(300)
    f.still(700)
    f.save(os.path.join(out, "%s_revisions-motion.gif" % prefix), True)
    page.context.browser.close()


def same(p, app, out, prefix):
    """The timeline and the list's button go back to the same files, the way back too, and a cancel leaves all as it was."""
    page = app.page(p)
    app.history(page)
    k = 8

    def ended():
        page.wait_for_function("!document.querySelector('.sx-tk.playing') && ![...document.querySelectorAll('button')]"
                               ".some(b => b.textContent.trim() === 'Yes')")
        time.sleep(1.2)

    def yes():
        page.get_by_role("button", name="Yes").click()
        time.sleep(0.5)

    def by_list(pid):
        page.locator("[data-point='%s']" % pid).get_by_role("button", name="Go back to this point").click()
        page.wait_for_selector("text=This changes:")
        yes()
        ended()

    ids = list(reversed(page.locator(".sx-tm-row").evaluate_all("a => a.map(e => e.dataset.point)")))
    start = state(app.project)
    pick(page, k)
    ask(page)
    yes()
    page.locator(".sx-tk-here").get_by_role("button", name="Cancel").click()
    ended()
    check(state(app.project) == start, "canceled midway: the project is as it was")
    check(page.locator(".sx-tk-head").get_attribute("aria-valuenow") == str(len(ids)), "canceled: the playhead is back at now")
    pick(page, k)
    ask(page)
    yes()
    check(page.locator(".modal .prog").count() == 1 and
          page.locator(".modal").count() == 1, "one window while it goes back, with its progress")
    shot(page, out, "%s_history-going" % prefix)
    ended()
    one = state(app.project)
    check(one != start, "the timeline changed the project")
    by_list(ids[-1])
    check(state(app.project) == start, "back to the latest state: the project is as it was", differing(state(app.project), start))
    by_list(ids[k])
    check(state(app.project) == one, "the list's button gives the same files as the timeline", differing(state(app.project), one))
    page.context.browser.close()


def smooth(p, app, out, prefix):
    """Frame times of a real drag, the page's own clock running."""
    for n in (25, 200):
        a = app if n == 25 else App(app.repo, [(6 - i * 7 // n, 1 + (i % 29) * 0.7, "a", "") if i * 7 // n < 6 else (0, 0.0, "a", "")
                                               for i in range(n)])
        page = a.page(p, motion=True, clock=False)
        a.history(page)
        have = page.locator(".sx-tk-pt").count()
        b = page.locator(".sx-tk-box").bounding_box()
        y = b["y"] + 60
        page.evaluate("""() => { const t = window.__t = []; let last = performance.now();
          const f = (n) => { t.push(n - last); last = n; requestAnimationFrame(f); }; requestAnimationFrame(f); }""")
        page.mouse.move(b["x"] + b["width"] - 40, y)
        page.mouse.down()
        for turn in range(4):
            for i in range(60):
                at = i / 59 if turn % 2 else 1 - i / 59
                page.mouse.move(b["x"] + 30 + (b["width"] - 70) * at, y)
                time.sleep(0.012)
        page.mouse.up()
        t = sorted(page.evaluate("window.__t.slice(2)"))
        p95, most = t[int(len(t) * .95)], t[-1]
        print("      %d states: %d frames, middle %.1f, 95%% under %.1f, longest %.1f ms" % (have, len(t), t[len(t) // 2], p95, most))
        check(p95 < 20 and most < 60, "%d states drag smoothly" % have,
              "%d frames, middle %.1f ms, 95%% under %.1f ms, longest %.1f ms" % (len(t), t[len(t) // 2], p95, most))
        page.context.browser.close()


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            for name in sys.argv[4:] or ["stills"]:
                globals()[name](p, App(repo), out, prefix)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
