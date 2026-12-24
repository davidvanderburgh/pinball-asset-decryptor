r"""PAD-2352 proof shots, films and page walk: dragging a row in each list that can be put in order.

    python scripts/shot_pad2352.py <app tree> <out_dir> <before|after> <stern|jjp|attract|maker|queue> [dark|light]

Serves <app tree> on scratch settings and scratch projects and drags with a real mouse. "before" takes one still in the
middle of a drag. "after" also checks every drop: the new order must be the one the gap showed. It prints FAIL for each
step that goes wrong and the exit code is then 1. It writes <prefix>_<screen>.png and after_<screen>-motion.gif.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2221 import _env  # noqa: E402

BAD = []
MODES = ["Ramp Frenzy", "Loop Fever", "Drop Target Dash", "Midnight Madness", "Super Jackpot", "Skill Shot Extra"]

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
if %r:
    from pinball_decryptor.plugins.stern import attract_items as AI, clip_variants as CV
    AI.title_refusal = lambda prof: ""
    CV.project_title = lambda project, probe=False: type("P", (), {"game_dir": "none"})()
    AI.project_pages = lambda project, prof=None: [
        AI.Page(0, 0x100, 0x200, 3.0, "Player Id"), AI.Page(1, 0x110, 0, 5.0, "Credits Press Start"),
        AI.Page(2, 0x120, 0x210, 3.0, "High score / champion page"),
        AI.Page(3, 0x130, 0x210, 3.0, "High score / champion page"), AI.Page(4, 0x140, 0, 5.0, "Game Title")]
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''

CURSOR = """() => { if (document.getElementById('shot-cur')) return; const c = document.createElement('div'); c.id = 'shot-cur';
  c.innerHTML = '<svg width="18" height="24" viewBox="0 0 18 24"><path d="M1 1v18l5-4 3 7 3-1-3-7h7z" fill="#fff" stroke="#000" stroke-width="1.3"/></svg>';
  c.style.cssText = 'position:fixed;z-index:99999;pointer-events:none;left:-50px;top:-50px';
  document.documentElement.appendChild(c);
  const at = (e) => { const z = Number(document.documentElement.style.zoom) || 1; c.style.left = e.clientX / z + 'px'; c.style.top = e.clientY / z + 'px'; };
  for (const n of ['pointermove', 'dragover']) window.addEventListener(n, at, true); }"""

# where each thing in the list is now: [name, top, bottom, state, zone]
LOOK = """(sel) => [...document.querySelectorAll(sel)].map((e) => { const r = e.getBoundingClientRect();
  return { id: e.dataset.ro !== undefined ? e.dataset.ro : 'part:' + e.dataset.roPart, row: e.dataset.ro !== undefined,
    top: r.top, bottom: r.bottom, state: e.dataset.roState || '', text: e.innerText.split('\\n')[0].trim(),
    val: (e.querySelector('textarea,input[type=text]') || {}).value || '' }; })"""


def ok(what, good, got=""):
    print("%s  %s %s" % ("ok  " if good else "FAIL", what, "" if good else got), flush=True)
    if not good:
        BAD.append(what)


class Film:
    """Screenshots of one part of the page with the time of each, kept as a GIF at real speed."""
    def __init__(self, page, box):
        self.page, self.box, self.frames = page, box, []

    def snap(self):
        self.frames.append((time.time(), self.page.screenshot(clip=self.box, type="png")))

    def roll(self, secs):
        end = time.time() + secs
        while time.time() < end:
            self.snap()

    def move(self, a, b, steps=16):
        for k in range(1, steps + 1):
            t = k / steps
            t = t * t * (3 - 2 * t)
            self.page.mouse.move(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            self.snap()

    def save(self, path):
        from PIL import Image
        ims = [Image.open(io.BytesIO(x)).convert("RGB").quantize(128) for _t, x in self.frames]
        ts = [t for t, _x in self.frames]
        ms = [max(20, int((q - p) * 1000)) for p, q in zip(ts, ts[1:])] + [1000]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=ms, loop=0)
        print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", sum(ms), "ms", flush=True)
        n = len(ims)                     # a strip of moments, to look at
        pick = [ims[int(n * k / 8)].convert("RGB") for k in range(8)]
        w, h = pick[0].size
        strip = Image.new("RGB", (w * 4, h * 2))
        for k, im in enumerate(pick):
            strip.paste(im, (w * (k % 4), h * (k // 4)))
        strip.save(os.path.join(tempfile.gettempdir(), "pad2352_" + os.path.basename(path)[:-4] + ".png"))


class Walk:
    """The drags, on one list. grip: where in a row to take hold, a selector inside it or None for its left part."""
    def __init__(self, page, box, grip=None, key="id"):
        self.page, self.box, self.grip, self.key = page, box, grip, key
        self.all = "%s [data-ro], %s [data-ro-part]" % (box, box)

    def look(self):
        return self.page.evaluate(LOOK, self.all)

    def order(self):
        return [e["id"] for e in self.look()]

    def rows(self):
        return [e for e in self.look() if e["row"]]

    def hold(self, i):
        """The point to take row *i* by, brought into view."""
        row = self.page.locator(self.box + " [data-ro]").nth(i)
        row.evaluate("""(e) => { const r = e.getBoundingClientRect();
            if (r.top < 120 || r.bottom > innerHeight - 220) e.scrollIntoView({ block: 'center' }); }""")
        b = (row.locator(self.grip) if self.grip else row).bounding_box()
        return b["x"] + (b["width"] / 2 if self.grip else 60), b["y"] + b["height"] / 2

    def drag(self, i, dy, what, drop=True, wait=0.45):
        """Row *i* dragged *dy* px. The order it is drawn in after must be what the gap showed; it is returned."""
        x, y = self.hold(i)
        time.sleep(0.1)
        rest = self.look()
        me = [e for e in rest if e["row"]][i]
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x, y + (6 if dy > 0 else -6))
        self.page.mouse.move(x, y + dy, steps=8)
        time.sleep(0.35)
        held = self.look()
        shown = self.gap(rest, held, me)
        if not drop:
            return shown
        self.page.mouse.up()
        self.rest(wait)
        ok(what, self.order() == shown and shown != [e["id"] for e in rest], (shown, self.order()))
        self.clean(what)
        return self.order()

    def rest(self, least=0.4):
        """Until the drop is saved and the rows are at rest."""
        t = time.time()
        time.sleep(0.03)
        while time.time() - t < 4 and self.left():
            time.sleep(0.03)
        self.took = max(getattr(self, "took", 0), time.time() - t)
        time.sleep(max(0, least - (time.time() - t)))

    def gap(self, rest, held, me):
        """The order the rows show while one is lifted: where the others leave room."""
        h = me["bottom"] - me["top"]
        others = [e for e in held if e["id"] != me["id"]]
        base = {e["id"]: e["top"] for e in rest}
        # rows that were above it and moved down are after it now; rows that were below and moved up are before it
        before = [e["id"] for e in others if (base.get(e["id"], 0) < me["top"]) == (abs(e["top"] - base.get(e["id"], e["top"])) < h / 2)]
        return before + [me["id"]] + [e["id"] for e in others if e["id"] not in before]

    def left(self):
        return self.page.evaluate("""(s) => [...document.querySelectorAll(s)].filter((e) => e.dataset.roState || e.style.transform
            || e.getAnimations().some((a) => a.id === 'ro')).length + (document.documentElement.dataset.roDrag !== undefined ? 100 : 0)
            + document.querySelectorAll('.ro-line').length * 1000""", self.all)

    def clean(self, what):
        self.rest(0)
        left = self.left()
        ok(what + ": nothing left behind", left == 0, left)

    def standard(self, row_h, escape=True):
        """What every list does: down, up, to each end, no move, Escape, the arrows' slide."""
        n = len(self.rows())
        self.drag(0, row_h * 1.1, "one down")
        self.drag(n - 1, -row_h * 1.1, "one up")
        self.drag(0, row_h * n * 1.5, "first to the end")
        self.drag(n - 1, -row_h * n * 1.5, "last to the start")
        was = self.order()
        self.drag(1, row_h * 0.2, "", drop=False)
        self.page.mouse.up()
        time.sleep(0.4)
        ok("let go where it was: no change", self.order() == was, self.order())
        self.clean("let go where it was")
        self.drag(0, row_h * 1.6, "", drop=False)
        self.page.keyboard.press("Escape")
        time.sleep(0.4)
        ok("Escape puts it back", self.order() == was and self.page.locator(self.box).count() == 1, self.order())
        self.clean("Escape")
        self.page.mouse.up()
        time.sleep(0.2)
        ok("and letting go after it does nothing", self.order() == was, self.order())

    def slides(self, press, what):
        """*press* changes the order: the rows must be on their way for a moment, then at rest."""
        was = self.order()
        self.page.evaluate("""(s) => { window.__ran = 0; const t = performance.now(); const f = () => {
            window.__ran = Math.max(window.__ran, [...document.querySelectorAll(s)].filter((e) => e.getAnimations().some((a) => a.id === 'ro')).length);
            if (performance.now() - t < 1500) requestAnimationFrame(f); }; f(); }""", self.all)
        press()
        time.sleep(1.6)
        ran = self.page.evaluate("window.__ran")
        ok(what + ": the order changed", self.order() != was, was)
        return ran

    def calm(self, row_h):
        """Reduced motion: nothing is moved or animated, a line shows the place, the drop still saves."""
        x, y = self.hold(0)
        time.sleep(0.1)
        rest = self.look()
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x, y + row_h * 1.1, steps=6)
        time.sleep(0.2)
        kept = {e["id"] for e in rest}               # (a "drop here" strip may have come up under the rows)
        got = [e for e in self.look() if e["id"] in kept]
        moving = self.page.evaluate("""(s) => [...document.querySelectorAll(s)].filter((e) => getComputedStyle(e).transform !== 'none'
            || e.getAnimations().some((a) => a.id === 'ro')).length""", self.all)
        ok("reduced motion: no row moves", moving == 0 and [e["top"] for e in got] == [e["top"] for e in rest], (moving, [(a["id"], a["top"], b["top"]) for a, b in zip(rest, got) if a["top"] != b["top"]][:4], len(rest), len(got)))
        ln = self.page.locator(".ro-line")
        ok("reduced motion: a line shows the place", ln.count() == 1 and ln.is_visible())
        box = ln.bounding_box()
        rows = [e for e in rest if e["row"]]
        ok("the line is under the row it passes", box and abs(box["y"] - rows[1]["bottom"]) < 10, (box, rows[1]))
        return box

    def calm_drop(self, was):
        self.page.mouse.up()
        time.sleep(0.3)
        ok("reduced motion: the drop is saved", self.order() != was, was)
        self.clean("reduced motion")


def serve(tree, scratch, doc, env=None, stub=False):
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (tree, stub))
    settings = os.path.join(scratch, "settings.json")
    doc = dict({"disclaimer_accepted": True, "getting_started_at_launch": False,
                "theme": sys.argv[5] if len(sys.argv) > 5 else "dark"}, **doc)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    return webui_shot.start_server(settings, scratch, extra_env=dict(
        _env(scratch), PAD_TITLE_CACHE=os.path.join(scratch, "titles"), **(env or {})), app_cmd=[sys.executable, launcher])


def pages(url, fn, size=(1400, 900), init=""):
    """*fn*(page) with motion, then *fn*(page, True) as a person with reduced motion sees it."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        for calm in (False, True):
            ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce" if calm else "no-preference")
            page = ctx.new_page()
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1');" + init + " } catch (e) {}")
            page.goto(url + ("" if calm else "&motion=1"))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(2.5)
            for _ in range(6):
                t = page.get_by_text("Got it", exact=True)
                if not t.count() or not t.first.is_visible():
                    break
                t.first.click()
                time.sleep(0.4)
            page.evaluate(CURSOR)
            if fn(page, calm) is False:
                break
            ctx.close()
        browser.close()


def around(page, sel, pad=12, max_h=620):
    b = page.locator(sel).first.bounding_box()
    vp = page.viewport_size
    x, y = max(0, b["x"] - pad), max(0, b["y"] - pad)
    return {"x": x, "y": y, "width": min(vp["width"] - x, b["width"] + 2 * pad), "height": min(vp["height"] - y, max_h, b["height"] + 2 * pad)}


def still_mid(page, a, b, path):
    """One picture with the drag under way."""
    page.mouse.move(*a)
    page.mouse.down()
    page.mouse.move(a[0], a[1] + (8 if b[1] > a[1] else -8), steps=3)
    page.mouse.move(*b, steps=10)
    time.sleep(0.4)
    page.screenshot(path=path)
    print("shot", path, flush=True)


# ---------------------------------------------------------------- the lists
def modes(tree, out, prefix, jjp):
    screen = "modes_list_jjp" if jjp else "modes_list"
    scratch = tempfile.mkdtemp(prefix="pad2352m-")
    if jjp:
        folder = os.path.join(scratch, "modes")
        os.makedirs(folder)
        card = os.path.join(scratch, "GunsNRoses-v03.03.iso")
        open(card, "wb").close()
        proc, url = serve(tree, scratch, {"last_manufacturer": "jjp"}, {"PAD_JJP_MODES_DIR": folder})
    else:
        sys.path.insert(0, tree)
        from pinball_decryptor.plugins.stern import block_modes as BM
        name = "beatles-1_29_0.spike2.Release.8G.sdcard.raw"
        project = os.path.join(scratch, "Beatles 1.29 Extract")
        os.makedirs(project)
        with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
            json.dump({"input_path": os.path.join(project, name), "input_name": name}, f)
        for n in MODES:
            BM.new_blocks_mode(project, n)
        with open(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), encoding="utf-8") as f:
            codes = json.load(f).get("preview_codes", [])
        proc, url = serve(tree, scratch, {"last_manufacturer": "stern", "preview_codes": codes, "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    box, row = (".jjpm-list-card", ".jjpm-mode") if jjp else (".modes-list", "[role=option]:not(.game)")
    try:
        if jjp:
            api("ui.pick_manufacturer", "jjp")
            api("ui.set", "extract", "input", card)
        api("ui.select_tab", "modes")
        time.sleep(3)
        if jjp:
            for n in MODES:
                api("modes.jjp_new", n, "form")
        time.sleep(1)

        def walk(page, calm):
            b = page.locator(box + " " + row).first.bounding_box()
            h = b["height"]
            w = Walk(page, box)
            if calm:
                was = w.order()
                w.calm(h)
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2352_%s_calm.png" % screen))
                w.calm_drop(was)
                return None
            q = page.locator(box + " " + row)
            a = q.nth(1).bounding_box()
            a = (a["x"] + 90, a["y"] + a["height"] / 2)
            still_mid(page, a, (a[0] + 6, a[1] + h * 2.3), os.path.join(out, "%s_%s.png" % (prefix, screen)))
            if prefix == "before":
                return False
            page.keyboard.press("Escape")
            page.mouse.up()
            time.sleep(0.5)
            page.evaluate("document.activeElement.blur()")
            film = Film(page, around(page, box, max_h=430))
            film.roll(0.5)
            for i, d in ((1, 2.2), (4, -3.2)):
                s = w.hold(i)
                page.mouse.move(*s)
                film.roll(0.25)
                page.mouse.down()
                film.move(s, (s[0] + 4, s[1] + h * d), 22)
                film.roll(0.35)
                page.mouse.up()
                film.roll(0.8)
            film.save(os.path.join(out, "after_%s-motion.gif" % screen))
            w.standard(h)
            # a click still opens a mode, and the end of a drag does not
            sel = lambda: page.evaluate("(b) => (document.querySelector(b + ' [aria-selected=true], ' + b + ' [data-ro].on, ' + b + ' [data-ro].sel') || {innerText: ''}).innerText.split('\\n')[0]", box)  # noqa: E731
            q.nth(3).click(position={"x": 60, "y": h / 2})
            time.sleep(1.5)
            first = sel()
            ok("a click opens a mode", first and first == q.nth(3).inner_text().split("\n")[0], first)
            w.drag(0, h * 1.1, "a drag of another row")
            time.sleep(0.6)
            ok("which does not open it", sel() == first, sel())
            def up():
                if jjp:                              # its keyboard way is the sort menu, for the open mode
                    page.locator(box + " .mode-sort-btn").click()
                    page.get_by_text("Move up", exact=True).click()
                else:
                    q.nth(3).focus()
                    page.keyboard.press("Alt+ArrowUp")
            if w.slides(up, "one up by the keys") < 2:
                ok("the keys slide the rows", False)
            # folders
            page.locator(box + " .mg-new").click()
            page.wait_for_function("() => (document.activeElement || {}).id === 'mg-name'")
            page.keyboard.type("Multiballs")
            for n in MODES[:2]:
                page.locator(".mg-dialog .mg-pick", has_text=n).click()
            page.locator(".mg-dialog").get_by_role("button", name="Make folder").click()
            time.sleep(1)
            inside = lambda: page.locator(box + " .mg-group " + row).count()       # noqa: E731
            texts = lambda: [e["text"] for e in w.rows()]                          # noqa: E731
            ok("the folder has two", inside() == 2, inside())
            r = w.look()
            n0 = texts()
            i = 3
            here, head = [e for e in r if e["row"]][i], [e for e in r if not e["row"]][0]
            me = n0[i]
            first = [e for e in r if e["row"]][0]
            w.drag(i, first["bottom"] - here["top"] - h / 2, "", drop=False)
            page.screenshot(path=os.path.join(out, "after_%s_folder.png" % screen))
            page.mouse.up()
            w.rest()
            ok("a drop between a folder's rows files it there, at that place", inside() == 3 and texts()[1] == me, texts())
            w.clean("into a folder")
            r = [e for e in w.look() if e["row"]]
            w.drag(1, r[4]["bottom"] - r[1]["top"] - h / 2, "", drop=False)
            page.mouse.up()
            w.rest()
            ok("and dragged out it lands where it was put", inside() == 2 and texts()[4] == me, texts())
            w.clean("out of a folder")
            # onto a shut folder
            page.locator(box + " .mg-head").first.click()
            time.sleep(0.6)
            if not page.locator(box + " .mg-group " + row).count():
                r = w.look()
                x = [e for e in r if e["row"]][1]
                head = [e for e in r if not e["row"]][0]
                w.drag(1, head["top"] - x["top"], "", drop=False)
                page.mouse.up()
                w.rest()
                page.locator(box + " .mg-head").first.click()
                time.sleep(0.6)
                ok("onto a shut folder it goes in", inside() == 3, inside())
                w.clean("shut folder")
            else:
                ok("the folder shuts", False)
            # zoomed, and in a list that has to scroll
            api("shell.zoom", 1.1)
            time.sleep(1)
            hz = page.locator(box + " " + row).first.bounding_box()["height"]
            w.drag(3, hz * 1.1, "zoomed: one down")
            api("shell.zoom", 1.0)
            time.sleep(0.5)
            for k in range(15 if jjp else 24):
                api("modes.jjp_new", "Zone %02d" % k, "form") if jjp else BM.new_blocks_mode(project, "Zone %02d" % k)
            if not jjp:
                api("ui.select_tab", "write")
                api("ui.select_tab", "modes")
            time.sleep(2)
            n = len(texts())
            ok("a long list", n >= 21, n)
            for i, edge, at, words in ((3, 1, n - 1, "last"), (n - 1, 0, 0, "first")):
                x, y = w.hold(i)
                me = texts()[i]
                s = page.evaluate("""(b) => { let e = document.querySelector(b + ' [data-ro]');
                    while (e && !(e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY))) e = e.parentElement;
                    const r = e.getBoundingClientRect(); return [e.className, Math.max(0, r.top), Math.min(r.bottom, innerHeight), e.scrollHeight - e.clientHeight]; }""", box)
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x, y + (8 if edge else -8))
                page.mouse.move(x, s[2] - 6 if edge else s[1] + 6, steps=6)
                time.sleep(3.2)
                page.mouse.up()
                w.rest()
                t = texts()
                ok("held at the edge the list scrolls and it lands " + words, t[at] == me, (s, me, t.index(me), n))
                w.clean("scrolled")
            print("slowest drop %.2f s" % w.took, flush=True)
            return None
        pages(url, walk, init="" if jjp else " localStorage.setItem('pad.modes.blockspage', '\"blocks\"');")
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


def picture(path, words, color):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1366, 768), color)
    ImageDraw.Draw(im).text((80, 80), words, fill=(255, 255, 255))
    im.save(path)


def attract(tree, out, prefix, maker):
    screen = "attract_maker" if maker else "attract"
    scratch = tempfile.mkdtemp(prefix="pad2352a-")
    sys.path.insert(0, tree)
    pics = []
    for k, (n, c) in enumerate((("Arcade night", (120, 40, 40)), ("House rules", (40, 90, 60)), ("Tournament board", (40, 60, 120)))):
        pics.append(os.path.join(scratch, n + ".png"))
        picture(pics[-1], n, c)
    if maker:
        os.environ["PAD_JJP_MODES_DIR"] = os.path.join(scratch, "modes")
        os.makedirs(os.environ["PAD_JJP_MODES_DIR"])
        card = os.path.join(scratch, "Godfather-v02.03.iso")
        open(card, "wb").close()
        proc, url = serve(tree, scratch, {"last_manufacturer": "jjp"}, {"PAD_JJP_MODES_DIR": os.environ["PAD_JJP_MODES_DIR"]})
    else:
        from pinball_decryptor.plugins.stern import attract_items as AI
        project = os.path.join(scratch, "Godzilla 1.17 Extract")
        os.makedirs(project)
        card = AI.load(project)
        card.items = [AI.Item("photo", 1, "after", pics[0], "", 8), AI.Item("text", 1, "after", "", "Free play tonight", 6),
                      AI.Item("photo", 3, "after", pics[1], "", 8)]
        card.code, card.code_items = "LLR", [AI.Item("photo", 0, "after", p, "", 8) for p in pics]
        AI.save(project, card)
        proc, url = serve(tree, scratch, {"last_manufacturer": "stern", "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}}, stub=True)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", "jjp" if maker else "stern")
        time.sleep(0.5)
        if maker:
            api("ui.set", "extract", "input", card)
        else:
            api("ui.set_era", "spike2")
        api("ui.select_tab", "attract")
        time.sleep(3)
        if maker:
            for t in ("WELCOME TO THE ARCADE", "FREE PLAY TONIGHT", "TOURNAMENT ON FRIDAY", "HAVE FUN"):
                api("attract.mk_add_text", t)
            time.sleep(1)

        def walk(page, calm):
            q = page.locator(".at-seq .at-row")
            q.nth(3).evaluate("(e) => e.scrollIntoView({ block: 'center' })")
            time.sleep(0.3)
            hs = [q.nth(k).bounding_box()["height"] for k in range(q.count())]
            h = max(hs) if maker else sum(hs) / len(hs) + 4
            w = Walk(page, ".at-seq", ".at-grip")
            if calm:
                k = next(n for n in range(q.count()) if "at-item" in q.nth(n).get_attribute("class"))
                was = w.order()
                if maker:
                    w.calm(h)
                    w.calm_drop(was)
                else:
                    x, y = w.hold(k)
                    page.mouse.move(x, y)
                    page.mouse.down()
                    page.mouse.move(x, y + h * 1.4, steps=6)
                    time.sleep(0.2)
                    ok("reduced motion: a line, and no row moves", page.locator(".ro-line").count() == 1 and page.locator("[data-ro-state=room]").count() == 0)
                    w.calm_drop(was)
                return None
            i = 0 if maker else 2
            if prefix == "before" and maker:
                page.screenshot(path=os.path.join(out, "before_%s.png" % screen))
                return False
            a = q.nth(i).locator(".at-grip").bounding_box()
            a = (a["x"] + 6, a["y"] + a["height"] / 2)
            still_mid(page, a, (a[0] + 6, a[1] + h * 2.1), os.path.join(out, "%s_%s.png" % (prefix, screen)))
            if prefix == "before":
                return False
            page.keyboard.press("Escape")
            page.mouse.up()
            time.sleep(0.5)
            page.evaluate("document.activeElement.blur()")
            film = Film(page, around(page, ".at-seq", max_h=640))
            film.roll(0.5)
            for i, d in (((0, 2.2), (3, -3.0)) if maker else ((2, 2.2), (4, -3.2))):
                s = w.hold(i)
                page.mouse.move(*s)
                film.roll(0.25)
                page.mouse.down()
                film.move(s, (s[0] + 4, s[1] + h * d), 22)
                film.roll(0.35)
                page.mouse.up()
                film.roll(0.9)
            film.save(os.path.join(out, "after_%s-motion.gif" % screen))
            if maker:
                w.standard(h)
                # typing in a row that was moved goes on in that row
                t = page.locator(".at-seq textarea, .at-seq input[type=text]").first
                if w.slides(lambda: q.nth(1).get_by_role("button", name="Earlier").click(), "the arrow") < 2:
                    ok("the arrow slides the rows", False)
                ok("the keyboard focus stays on the arrow", page.evaluate("document.activeElement.tagName") == "BUTTON"
                   or q.nth(0).get_by_role("button", name="Earlier").is_disabled())
                return None
            names = lambda: [e["text"] + e["val"] for e in w.look()]       # noqa: E731
            items = lambda: [k for k in range(q.count()) if "at-item" in q.nth(k).get_attribute("class")]   # noqa: E731
            k = items()[0]
            w.drag(k, h * 8, "an item to the end of the round")
            w.drag(items()[-1], -h * 12, "and to the start")
            w.drag(items()[-1], -h * 1.1, "one place up")
            k = [n for n in range(q.count()) if n not in items()][0]
            was = names()
            x, y = w.hold(items()[0])
            b = q.nth(k).bounding_box()
            page.mouse.move(b["x"] + 40, b["y"] + b["height"] / 2)
            page.mouse.down()
            page.mouse.move(b["x"] + 40, b["y"] + b["height"] * 2.4, steps=6)
            time.sleep(0.2)
            page.mouse.up()
            w.rest()
            ok("the game's own screen is not dragged", names() == was, names())
            if w.slides(lambda: q.nth(items()[0]).get_by_role("button", name="Later").click(), "the arrow") < 1:
                ok("the arrow slides the rows", False)
            # the flipper code's set
            more = page.locator(".at-set .at-row")
            if not more.count():
                ok("the flipper code's set is on the page", False)
                return None
            more.first.scroll_into_view_if_needed()
            Walk(page, ".at-set", ".at-grip").standard(more.first.bounding_box()["height"])
            page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2352_set.png"))
            return None
        pages(url, walk, size=(1400, 1000))
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


def queue(tree, out, prefix):
    from shot_pad2291 import make_settings
    scratch = tempfile.mkdtemp(prefix="pad2352q-")
    path, _projects, builds = make_settings(scratch)
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    rows = []
    for n, (name, key, st) in enumerate((("Godzilla Pro", "stern", "done"), ("Godzilla LE", "stern", "waiting"),
                                         ("Alice Cooper", "spooky", "waiting"), ("Deadpool Pro", "stern", "waiting"),
                                         ("Wonka", "jjp", "waiting"))):
        stem = name.lower().replace(" ", "_") + "-modified.raw"
        folder = os.path.join(scratch, "Projects", name)
        os.makedirs(folder, exist_ok=True)
        rows.append({"id": "row%dabcdef" % n, "folder": folder, "name": name, "mfr": key, "original": "",
                     "output_dir": builds, "filename": stem, "output": os.path.join(builds, stem), "options": {}, "agreed": [],
                     "state": st, "note": "", "question": "", "started": time.time() - 900 if st == "done" else None,
                     "finished": time.time() - 300 if st == "done" else None})
    qf = os.path.join(scratch, "cfg", "pinball_decryptor", "build_queue.json")
    os.makedirs(os.path.dirname(qf), exist_ok=True)
    with open(qf, "w", encoding="utf-8") as f:
        json.dump({"rows": rows}, f)
    proc, url = serve(tree, scratch, doc)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.select_tab", "write")
        time.sleep(2)

        def walk(page, calm):
            if not page.locator(".wq-row").count():
                api("write.queue_open")
                time.sleep(1.5)
            page.evaluate(CURSOR)
            q = page.locator(".wq-row")
            h = q.nth(1).bounding_box()["height"]
            if prefix == "before":
                page.mouse.move(700, 5)
                time.sleep(0.4)
                page.screenshot(path=os.path.join(out, "before_build_queue.png"))
                return False
            w = Walk(page, ".wq-list", ".wq-grip")
            if calm:
                was = w.order()
                w.calm(h)
                page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2352_queue_calm.png"))
                w.calm_drop(was)
                return None
            a = w.hold(0)
            still_mid(page, a, (a[0], a[1] + h * 2.1), os.path.join(out, "after_build_queue.png"))
            page.keyboard.press("Escape")
            page.mouse.up()
            time.sleep(0.5)
            ok("Escape in a drag leaves the window open", q.count() == 5)
            page.evaluate("document.activeElement.blur()")
            film = Film(page, around(page, ".wq-list", max_h=560))
            film.roll(0.5)
            for i, d in ((0, 2.2), (3, -3.2)):
                s = w.hold(i)
                page.mouse.move(*s)
                film.roll(0.25)
                page.mouse.down()
                film.move(s, (s[0] + 4, s[1] + h * d), 22)
                film.roll(0.35)
                page.mouse.up()
                film.roll(0.9)
            film.save(os.path.join(out, "after_build_queue-motion.gif"))
            w.standard(h)
            if w.slides(lambda: q.nth(2).get_by_role("button", name="Build earlier").click(), "the arrow") < 2:
                ok("the arrow slides the rows", False)
            b = q.nth(2).bounding_box()
            was = w.order()
            page.mouse.move(b["x"] + 200, b["y"] + 12)
            page.mouse.down()
            page.mouse.move(b["x"] + 200, b["y"] + h * 2, steps=5)
            page.mouse.up()
            ok("dragging over the words moves nothing", w.order() == was)
            return None
        pages(url, walk, size=(1280, 900))
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    tree, out, prefix, part = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
    os.makedirs(out, exist_ok=True)
    {"stern": lambda: modes(tree, out, prefix, False), "jjp": lambda: modes(tree, out, prefix, True),
     "attract": lambda: attract(tree, out, prefix, False), "maker": lambda: attract(tree, out, prefix, True),
     "queue": lambda: queue(tree, out, prefix)}[part]()
    print("FAILED: %s" % BAD if BAD else "all good", flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
