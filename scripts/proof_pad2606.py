"""PAD-2606: Show me, walked for real.  A driver that does only what the walk lights.

    python scripts/proof_pad2606.py extract|replace|write|leave|makers <work dir> [out dir] [more]

extract   picker -> Stern -> Deadpool Pro 1.16 (read in place) -> project folder -> Extract, to the last card
replace   swaps a video on that project; write  builds an image from it (no card is written)
leave     leaves at every step, both ways, and compares the app with how it was
makers    every task on the makers named in *more*, first steps: the light finds its control
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_getting_started_videos as M  # noqa: E402

CARD = M.CARDS["deadpool"]
# a copy of the checkout to serve: the page reloads when a file of the served one is edited
M.REPO = os.environ.get("PAD_PROOF_REPO") or M.REPO
MAKERS = [("stern", "spike2"), ("stern", "spike3"), ("stern", "spike1"), ("stern", "sam"), ("jjp", ""), ("spooky", ""), ("pb", ""),
          ("bof", ""), ("cgc", ""), ("dp", ""), ("ap", ""), ("williams", ""), ("pedretti", ""), ("data_east", "")]


class Walker:
    def __init__(self, app, out="", shots=()):
        self.app, self.pg, self.out, self.shots, self.log = app, app.page, out, dict(shots), []

    def show_me(self, task):
        self.app.api("shellx.getting_started_open")
        titles = {t["id"]: t["title"] for t in self.app.state("shellx")["getting_started"]["tasks"]}
        self.pg.locator(".sx-gs-task", has_text=titles[task]).first.click()
        self.pg.locator(".sx-gs-steps button", has_text="Show me").click()
        self.pg.wait_for_selector(".walk-card", timeout=10000)

    def now(self):
        """The card and the light, as the user sees them."""
        return self.pg.evaluate("""() => { const c = document.querySelector('.walk-card'); if (!c) return null;
            const s = document.querySelector('.walk-spot'), r = s && s.getBoundingClientRect();
            return { step: c.dataset.step, head: c.querySelector('b').textContent, say: (c.querySelector('.walk-say') || {}).textContent,
              note: (c.querySelector('.walk-note') || {}).textContent || '', n: (c.querySelector('.mono') || {}).textContent,
              ok: !!document.querySelector('.walk-ic.ok'), box: r && [r.x, r.y, r.width, r.height],
              btns: [...c.querySelectorAll('button')].map((b) => b.textContent) }; }""")

    def until(self, step, timeout=20, lit=True, answer=None):
        """Wait for *step*. A question on top is printed, and answered with the button *answer* when given."""
        end, asked = time.time() + timeout, ""
        while time.time() < end:
            v = self.now()
            top = self.pg.evaluate("() => { const m = [...document.querySelectorAll('.scrim .modal')].pop(); return m ? m.innerText : ''; }")
            if v and v["step"] != step and not v["box"] and top and top != asked and "Tick both to test" not in top:
                asked = top
                print("ON TOP     ", v["head"], "|", v["say"], "|", " / ".join(top.split("\n"))[:300], flush=True)
                if answer:
                    self.pg.locator(".scrim .modal").last.locator("button").filter(has_text=answer).first.click(timeout=4000) if "Cancel" != top.split("\n")[-1].strip() or "No\n" in top else None
            if v and v["step"] == step and (v["box"] or not lit):
                time.sleep(0.9)                       # the light has got there
                v = self.now()
                if v and v["step"] == step:
                    self.log.append(v)
                    print("%-11s %s | %s | %s%s" % (step, v["n"], v["head"], v["say"], " | NOTE " + v["note"] if v["note"] else ""), flush=True)
                    if step in self.shots and self.out:
                        self.pg.mouse.move(3, 896)
                        self.pg.screenshot(path=os.path.join(self.out, self.shots[step]))
                    return v
            time.sleep(0.2)
        raise RuntimeError("waited for step %s, at %s" % (step, self.now()))

    def inside(self, sel, nth=0, **kw):
        """The control *sel* must be inside the light: click it there."""
        box = self.now()["box"]
        for el in self.pg.locator(sel, **kw).all()[nth:]:
            b = el.bounding_box()
            if not b:
                continue
            x, y = b["x"] + min(b["width"], 300) / 2, b["y"] + b["height"] / 2     # a table's row runs on past the window
            if box[0] <= x <= box[0] + box[2] and b["y"] >= box[1] - 1 and b["y"] + b["height"] <= box[1] + box[3] + 1:
                self.pg.mouse.click(x, y)
                return
        raise RuntimeError("%s is not in the light %s" % (sel, box))

    def lit(self):
        b = self.now()["box"]
        self.pg.mouse.click(b[0] + b[2] / 2, b[1] + b[3] / 2)

    def card(self, text):
        self.pg.locator(".walk-card button", has_text=text).first.click()


def project(work):
    return os.path.join(work, "Deadpool Pro")


def extract(app, work, out):
    w = Walker(app, out, {"run": "after_show-me-extract.png"})
    proj = project(work)
    shutil.rmtree(proj, ignore_errors=True)
    os.makedirs(proj)
    w.show_me("extract")
    w.until("maker")
    w.inside(".mfrcard", has_text="Stern Pinball")
    w.until("card")
    if (app.state("shell").get("mfr") or {}).get("era") != "spike2":
        app.api("ui.set_era", "spike2")
        time.sleep(1.5)
        w.until("card")
    w.inside("button", has_text="Browse")
    app.answer_modal(CARD)
    w.until("project")
    w.inside("button", has_text="Browse")
    app.answer_modal(proj)
    w.until("run")
    st = app.state("extract")
    print("Extract button:", st.get("block_reason") or "ready", flush=True)
    assert not st.get("block_reason") and "first" not in w.log[-1]["say"], w.log[-1]
    w.lit()
    t0 = time.time()
    w.until("extracting")
    w.until("extracted", timeout=2400)
    print("extract took %d s" % (time.time() - t0))
    assert "Swap a video" in w.now()["btns"], w.now()


def open_project(app, work, card=True):
    M.to_spike2(app)
    app.api("extract.use_recent", "input", CARD)
    app.api("extract.use_recent", "output", project(work))
    app.wait(lambda: (app.state("shell").get("project_state") or {}).get("extracted"), 60)
    app.api("ui.select_tab", "card")
    time.sleep(1)


def my_clip(work):
    p = os.path.join(work, "my clip.mp4")
    if not os.path.exists(p):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=4", "-pix_fmt", "yuv420p", p], check=True)
    return p


def replace(app, work, out):
    open_project(app, work)
    w = Walker(app, out, {"choose": "after_show-me-replace.png"})
    w.show_me("video")
    w.until("row", timeout=90)
    app.wait(lambda: not app.state("video").get("scanning"), 300)
    time.sleep(1.5)
    assert w.now()["step"] == "row", "the tab's own pick is not the user's: %s" % w.now()
    w.inside(ROW, nth=1)
    w.until("choose")
    w.lit()
    app.answer_modal(my_clip(work))
    time.sleep(2.5)
    print("asked:", w.now()["head"], "|", app.page.locator(".modal").first.text_content()[:120])
    app.page.locator(".modal button", has_text="No").first.click()       # shorter than the clip: play it once
    w.until("look")
    print("picks:", app.api("shellx.show_me_changed"))
    w.card("Build and flash")
    w.until("press", timeout=40)
    write_from_press(app, w, work, {})


END_ANSWER = re.compile("^(OK|Close|Not now|No)$")


def write(app, work, out):
    open_project(app, work)
    w = Walker(app, out, {"what": "after_show-me-write.png"})
    w.show_me("build")
    w.until("press", timeout=60)
    write_from_press(app, w, work, {})


def write_from_press(app, w, work, more):
    w.lit()
    w.until("what", timeout=60)
    w.card("Next")
    w.until("sdcard")
    if app.state("write")["flash_dlg"].get("write"):
        w.inside("[data-guide=flash-write] label")            # an image only
        time.sleep(0.6)
    w.card("Next")
    w.until("start")
    d = app.state("write")["flash_dlg"]
    print("dialog:", {k: d.get(k) for k in ("build", "write", "image_path", "build_path", "start_enabled", "start_label", "drive")})
    assert not d.get("write"), "this proof never writes a card"
    w.lit()
    time.sleep(1)
    print("asked:", json.dumps([{k: str(m.get(k))[:200] for k in ("kind", "title", "text", "message")} for m in (app.state("modals").get("open") or [])]))
    w.until("building", timeout=60, answer=re.compile("^(No|Yes, build|Yes|Build|OK|Overwrite|Continue)$"))
    w.until("built", timeout=420, answer=END_ANSWER)


def settled(app):
    """What leaving must bring back."""
    st = app.state()
    sh = st["shell"]
    return {"view": sh.get("view"), **({} if sh.get("view") == "picker" else {"tab": sh.get("tab"), "mfr": (sh.get("mfr") or {}).get("key")}),
            "extract": {k: st["extract"].get(k) or "" for k in ("source", "input", "output")},
            "flash": bool((st.get("write") or {}).get("flash_dlg")), "dlg": (st.get("multiboot") or {}).get("dlg") or None,
            "games": len((st.get("multiboot") or {}).get("rows") or []),
            "text": (st.get("text") or {}).get("edited"), "modals": len((st.get("modals") or {}).get("open") or [])}


def leave(app, work, out):
    """Leave at every step that can be reached without a run; the replaced clip comes back too."""
    w, pg = Walker(app), app.page
    new = os.path.join(work, "leave project")
    os.makedirs(new, exist_ok=True)

    def do(task, step, steps, put_back):
        was = settled(app)
        w.show_me(task)
        for name, act in steps:
            w.until(name, timeout=60)
            act()
        w.until(step, timeout=60)
        if "Leave" in w.now()["btns"]:
            w.card("Leave")
        else:
            pg.keyboard.press("Escape")                       # a finished step has Done; Esc still leaves
        time.sleep(1.2)
        asked = (w.now() or {}).get("step") == "leaving"
        if asked:
            w.card("Put it back" if put_back else "Keep it")
        pg.wait_for_selector(".walk-card", state="detached", timeout=10000)
        time.sleep(1.2)
        now = settled(app)
        print("   left %s at %s, asked: %s, as it was: %s" % (task, step, asked, now == was), flush=True)
        assert now == was or not put_back, {k: (was[k], now[k]) for k in was if was[k] != now[k]}
        return asked

    def stern():
        w.inside(".mfrcard", has_text="Stern Pinball")

    def browse(path):
        return lambda: (w.inside("button", has_text="Browse"), app.answer_modal(path))
    card, folder = ("card", browse(CARD)), ("project", browse(new))
    app.page.on("pageerror", lambda e: print("PAGE", e))
    if len(sys.argv) > 4 and sys.argv[4] == "video":
        open_project(app, work)
        return leave_project(app, w, do, work)
    assert not do("extract", "maker", [], True)
    assert not do("extract", "card", [("maker", stern)], True)
    assert do("extract", "project", [("maker", stern), card], True)
    M.to_spike2(app)
    assert do("extract", "project", [card], True)
    assert do("extract", "run", [card, folder], True)
    assert do("extract", "project", [card], False)
    if not os.path.isdir(project(work)):
        return
    app.api("extract.use_recent", "input", CARD)
    app.api("extract.use_recent", "output", project(work))
    app.wait(lambda: (app.state("shell").get("project_state") or {}).get("extracted"), 60)
    app.api("ui.select_tab", "extract")
    time.sleep(1)
    leave_project(app, w, do, work)


def leave_project(app, w, do, work):
    pg = app.page
    clip = os.path.join(work, "clip %d.mp4" % time.time())    # not one the row holds already
    shutil.copy(my_clip(work), clip)
    if len(sys.argv) > 4 and sys.argv[4] == "video":
        import threading
        t0, last = time.time(), [None]

        def watch():
            while time.time() - t0 < 60:
                st = app.state()
                now = (st["shell"].get("tab"), st["shell"].get("view"), bool(st["video"].get("scanning")), (st["video"].get("preview") or {}).get("rel"))
                if now != last[0]:
                    last[0] = now
                    print("      %5.1f" % (time.time() - t0), now, flush=True)
                time.sleep(0.03)
        threading.Thread(target=watch, daemon=True).start()
    row = ("row", lambda: (app.wait(lambda: not app.state("video").get("scanning"), 300), time.sleep(1.5), w.inside(ROW, nth=1)))
    assert not do("video", "row", [], True)
    assert not do("video", "choose", [row], True)
    assert do("video", "look", [row, ("choose", lambda: (w.lit(), app.answer_modal(clip), time.sleep(2.5),
                                                      pg.locator(".modal button", has_text="No").first.click()))], True)
    press = ("press", w.lit)
    nxt = lambda: w.card("Next")                                                # noqa: E731
    assert not do("build", "press", [], True)
    assert not do("build", "what", [press], True)
    assert not do("build", "start", [press, ("what", nxt), ("sdcard", nxt)], True)


ROW = ".vid-tbl .tr:not(.th)"


def makers(app, work, out):
    """*more*: which of MAKERS, as i/n.  Each task's first step on the maker's own screens."""
    i, n = (int(x) for x in (sys.argv[4] if len(sys.argv) > 4 else "0/1").split("/"))
    w, bad = Walker(app), []
    for mfr, era in MAKERS[i::n]:
        app.api("ui.pick_manufacturer", mfr)
        time.sleep(1.0)
        if era and (app.state("shell").get("mfr") or {}).get("era") != era:
            app.api("ui.set_era", era)
            time.sleep(1.0)
        app.api("shellx.getting_started_open")
        tasks = app.state("shellx")["getting_started"]["tasks"]
        for t in tasks:
            app.api("shellx.getting_started_open")
            app.page.locator(".sx-gs-task", has_text=t["title"]).first.click()
            b = app.page.locator(".sx-gs-steps button", has_text="Show me")
            if b.is_disabled():
                print("%-8s %-7s %-9s off: %s" % (mfr, era, t["id"], app.page.locator(".sx-gs-steps p").last.text_content()))
                continue
            b.click()
            v = None
            for _ in range(12):
                time.sleep(0.25)
                v = w.now()
                if v and v["box"]:
                    break
            time.sleep(0.4)
            v = w.now()
            tag = "ok" if v and v["box"] else "NO LIGHT"
            print("%-8s %-7s %-9s %-8s %s | %s | %s" % (mfr, era, t["id"], tag, v and v["step"], v and v["head"], v and v["say"]), flush=True)
            if tag != "ok":
                bad.append((mfr, era, t["id"], v and v["step"]))
                app.page.screenshot(path=os.path.join(work, "dark_%s%s_%s.png" % (mfr, era, t["id"])))
            w.card("Leave") if v and "Leave" in v["btns"] else w.card("Done")
            app.page.wait_for_selector(".walk-card", state="detached", timeout=10000)
    print("NO LIGHT:", bad)


LIT = """() => { const s = document.querySelector('.walk-spot'), c = document.querySelector('.walk-card'), z = Number(document.documentElement.style.zoom) || 1;
  if (!s || !c) return null; const a = s.getBoundingClientRect(), k = c.getBoundingClientRect();
  const el = [...document.querySelectorAll('[data-guide],#x-drive,.sx-gear button,.picker .grid,.statusbar')].map((e) => e.getBoundingClientRect())
    .map((r) => Math.max(Math.abs(Math.max(0, r.left) - 8 * z - a.left), Math.abs(Math.max(0, r.top) - 8 * z - a.top))).sort((x, y) => x - y)[0];
  return { off: Math.round(el * 10) / 10, inside: k.left >= 0 && k.top >= 0 && k.right <= innerWidth + 1 && k.bottom <= innerHeight + 1,
    clear: k.left >= a.right - 1 || k.right <= a.left + 1 || k.top >= a.bottom - 1 || k.bottom <= a.top + 1 }; }"""


def looks(app, work, out):
    """The light on its control and the card in the window, at three zooms, two sizes, light and German."""
    w, pg = Walker(app), app.page
    lang = next((a for a in sys.argv[4:] if len(a) == 2), "")
    new = os.path.join(work, "looks project")
    os.makedirs(new, exist_ok=True)
    M.to_spike2(app)
    for size in ((1600, 900), (1000, 700)):
        pg.set_viewport_size({"width": size[0], "height": size[1]})
        for zoom in (0.8, 1.25, 1.5):
            app.api("shell.zoom", zoom)
            for task in ("extract", "multiboot", "install", "flash"):
                app.api("shellx.getting_started_open")
                i = [t["id"] for t in app.state("shellx")["getting_started"]["tasks"]].index(task)
                pg.locator(".sx-gs-task").nth(i).click()
                pg.locator(".sx-gs-steps .btn.primary").first.click()
                pg.wait_for_selector(".walk-spot", timeout=8000)
                time.sleep(1.0)
                v = pg.evaluate(LIT)
                fine = v and v["off"] <= 1.5 and v["inside"]
                print(size[0], zoom, task, "ok" if fine else "BAD", v, w.now()["head"], flush=True)
                if not fine or (size[0], zoom, task) in ((1600, 1.25, "extract"), (1000, 1.5, "extract")):
                    pg.screenshot(path=os.path.join(work, "looks_%s_%d_%s_%s.png" % (lang, size[0], zoom, task)))
                pg.keyboard.press("Escape")
                pg.wait_for_selector(".walk-card", state="detached", timeout=8000)


CURSOR = """() => { const d = document.createElement('div'); d.style.cssText = 'position:fixed;z-index:9999;width:22px;height:22px;pointer-events:none;left:0;top:0;'
  + 'background:no-repeat url("data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 width=%2722%27 height=%2722%27%3E%3Cpath d=%27M2 1l15 12H9l-4 7z%27 fill=%27white%27 stroke=%27black%27 stroke-width=%271.5%27/%3E%3C/svg%3E")';
  document.body.appendChild(d); addEventListener('mousemove', (e) => { d.style.left = e.clientX + 'px'; d.style.top = e.clientY + 'px'; }, true); }"""


def film(app, work, out):
    """The motion, at the speed it runs: the browser's own frames, as a GIF."""
    import base64
    w, pg = Walker(app), app.page
    new = os.path.join(work, "Deadpool Pro")
    shutil.rmtree(new, ignore_errors=True)
    os.makedirs(new)
    pg.goto(app.url + "&motion=1")
    pg.wait_for_function("window.__padReady === true", timeout=60000)
    time.sleep(1.5)
    pg.evaluate(CURSOR)
    app.api("shellx.getting_started_open")
    pg.locator(".sx-gs-task", has_text="Open and extract").first.click()
    b = pg.locator(".sx-gs-steps button", has_text="Show me").bounding_box()
    frames, cdp = [], pg.context.new_cdp_session(pg)

    def got(e):
        frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
    cdp.on("Page.screencastFrame", got)
    at = [800, 700]
    pg.mouse.move(*at)

    def glide(x, y):
        for i in range(1, 19):
            pg.mouse.move(at[0] + (x - at[0]) * i / 18, at[1] + (y - at[1]) * i / 18)
            pg.wait_for_timeout(18)
        at[:] = [x, y]

    def press(el):
        r = el.bounding_box()
        glide(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)
        pg.wait_for_timeout(150)
        pg.mouse.click(*at)

    def on(step, ms=1700):
        pg.wait_for_selector(".walk-card[data-step=%s]" % step, timeout=30000)
        pg.wait_for_timeout(ms)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 85, "maxWidth": 1000, "maxHeight": 563})
    glide(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    pg.wait_for_timeout(300)
    pg.mouse.click(*at)
    on("maker")
    press(pg.locator(".mfrcard", has_text="Stern Pinball").first)
    on("card", 2000)
    press(pg.locator("[data-guide=extract-input] button", has_text="Browse").first)
    app.answer_modal(CARD)
    on("project", 1500)
    press(pg.locator("[data-guide=extract-output] button", has_text="Browse").first)
    app.answer_modal(new)
    on("run", 1500)
    press(pg.locator("[data-guide=extract-start]").first)
    on("extracting", 2500)
    cdp.send("Page.stopScreencast")
    d = os.path.join(work, "frames")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    with open(os.path.join(d, "list.txt"), "w") as f:
        for i, (t, data) in enumerate(frames):
            with open(os.path.join(d, "%04d.jpg" % i), "wb") as g:
                g.write(data)
            f.write("file '%04d.jpg'\nduration %.4f\n" % (i, max(0.01, (frames[i + 1][0] if i + 1 < len(frames) else t + 1.2) - t)))
    gif = os.path.join(out, "after_show-me-motion.gif")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", os.path.join(d, "list.txt"), "-vf",
                    "fps=12,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
                    "-loop", "0", gif], check=True)
    print("frames", len(frames), "seconds %.1f" % (frames[-1][0] - frames[0][0]), "gif %.1f MB" % (os.path.getsize(gif) / 1e6))


def main():
    from playwright.sync_api import sync_playwright
    what, work = sys.argv[1:3]
    out = sys.argv[3] if len(sys.argv) > 3 else ""
    os.makedirs(work, exist_ok=True)
    with sync_playwright() as pw:
        more = sys.argv[4:]
        app = M.App(pw, work, {"theme": "light" if "light" in more else "dark",
                               "ui_language": next((a for a in more if a in ("de", "es", "fr")), "en")})
        try:
            globals()[what](app, work, out)
            print("DONE", what, "page errors:", app.errors, flush=True)
        except Exception:
            print("FAILED", what, "page errors:", app.errors, flush=True)
            app.page.screenshot(path=os.path.join(work, "failed_%s.png" % what))
            raise
        finally:
            app.close()


if __name__ == "__main__":
    main()
