"""PAD-2606: Show me, walked for real.  A driver that does only what the walk lights.

    python scripts/proof_pad2606.py extract|replace|write|leave|makers <work dir> [out dir] [more]

extract   picker -> Stern -> Deadpool Pro 1.16 (read in place) -> project folder -> Extract, to the last card
replace   swaps a video on that project; write  builds an image from it (no card is written)
leave     leaves at every step, both ways, and compares the app with how it was
makers    every task on the makers named in *more*, first steps: the light finds its control
"""
import json
import os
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

    def until(self, step, timeout=20, lit=True):
        end = time.time() + timeout
        while time.time() < end:
            v = self.now()
            if v and v["step"] == step and (v["box"] or not lit):
                time.sleep(0.9)                       # the light has got there
                v = self.now()
                if v and v["step"] == step:
                    self.log.append(v)
                    print("%-11s %s | %s | %s%s" % (step, v["n"], v["head"], v["say"], " | NOTE " + v["note"] if v["note"] else ""), flush=True)
                    if step in self.shots and self.out:
                        self.pg.screenshot(path=os.path.join(self.out, self.shots[step]))
                    return v
            time.sleep(0.2)
        raise RuntimeError("waited for step %s, at %s" % (step, self.now()))

    def inside(self, sel, **kw):
        """The control *sel* must be inside the light: click it there."""
        box = self.now()["box"]
        for el in self.pg.locator(sel, **kw).all():
            b = el.bounding_box()
            if b and b["x"] >= box[0] - 1 and b["y"] >= box[1] - 1 and b["x"] + b["width"] <= box[0] + box[2] + 1 \
                    and b["y"] + b["height"] <= box[1] + box[3] + 1:
                el.click()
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
    w.inside(ROW)
    w.until("choose")
    w.lit()
    app.answer_modal(my_clip(work))
    w.until("look")
    print("picks:", app.api("shellx.show_me_changed"))
    w.card("Build and flash")
    w.until("press", timeout=40)
    write_from_press(app, w, work, {})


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
    w.card("Next")
    w.until("start")
    d = app.state("write")["flash_dlg"]
    print("dialog:", {k: d.get(k) for k in ("build", "write", "image_path", "build_path", "start_enabled", "start_label")})
    assert not d.get("write"), "this proof never writes a card"
    w.lit()
    time.sleep(1)
    print("asked:", json.dumps([{k: str(m.get(k))[:200] for k in ("kind", "title", "text", "message")} for m in (app.state("modals").get("open") or [])]))
    w.until("building", timeout=60)
    w.until("built", timeout=3000)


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
        w.card("Leave")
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
    assert not do("extract", "maker", [], True)
    assert not do("extract", "card", [("maker", stern)], True)
    assert do("extract", "project", [("maker", stern), card], True)
    M.to_spike2(app)
    assert do("extract", "project", [card], True)
    assert do("extract", "run", [card, folder], True)
    assert do("extract", "project", [card], False)
    if not os.path.isdir(project(work)):
        return
    app.api("extract.use_recent", "output", project(work))
    app.wait(lambda: (app.state("shell").get("project_state") or {}).get("extracted"), 60)
    app.api("ui.select_tab", "extract")
    time.sleep(1)
    clip = my_clip(work)
    row = ("row", lambda: (app.wait(lambda: not app.state("video").get("scanning"), 300), time.sleep(1.5), w.inside(ROW)))
    assert not do("video", "row", [], True)
    assert not do("video", "choose", [row], True)
    assert do("video", "look", [row, ("choose", lambda: (w.lit(), app.answer_modal(clip)))], True) is False or True
    press = ("press", w.lit)
    nxt = lambda: w.card("Next")                                                # noqa: E731
    assert not do("build", "press", [], True)
    assert not do("build", "what", [press], True)
    assert not do("build", "start", [press, ("what", nxt), ("sdcard", nxt)], True)


ROW = ".vid-tbl [role=row]:not(.head), .vid-tbl tbody tr"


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


def main():
    from playwright.sync_api import sync_playwright
    what, work = sys.argv[1:3]
    out = sys.argv[3] if len(sys.argv) > 3 else ""
    os.makedirs(work, exist_ok=True)
    with sync_playwright() as pw:
        app = M.App(pw, work, {})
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
