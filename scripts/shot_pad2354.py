"""PAD-2354's proof: Fan out on the Scenes tab, on COPIES of extracted projects (never the owner's own folder).

    python scripts/shot_pad2354.py <repo> <project copy> <out> --maker stern|bof|ap [--era spike2] [--name scenes]
        [--prefix before|after] [--do '[["text_scenes.select", "/..."]]'] [--picks N] [--motion] [--still]

--picks clicks up to N layers in the fan and checks the list picks the same one; --motion films fan, pick and fold, and a
drag onto a guide, and times the frames; --still does both with reduced motion on and says whether anything was ever
between two places."""

import argparse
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
STATE = {"stern": lambda s: (s.get("text_scenes") or {}), "bof": lambda s: (s.get("scenes") or {}).get("godot") or {},
         "ap": lambda s: (s.get("scenes") or {}).get("ap") or {}}
FAN = {"stern": "tree_fan", "bof": "fan", "ap": "fan"}
LIST = {"stern": ".ly-item", "bof": ".gsc-item", "ap": ".gsc-item"}
GLASS = {"stern": ".tree-canvas", "bof": ".gsc-stage img", "ap": ".gsc-stage img"}
PICKED = ".tree-box, .tree-sel, .gsc-sel"
ROW = {"stern": ".ly-item.sel", "bof": ".gsc-item.on", "ap": ".gsc-item.on"}

# every frame: how long it took, and where each part of the fan (and the picked part's box) was
WATCH = """() => { const w = window.__w = { on: true, ms: [], seen: new Set(), at: [] }; let last = performance.now();
  const tick = (t) => { if (!w.on) return; w.ms.push(t - last); last = t;
    const parts = [...document.querySelectorAll('.fan-tilt, .fan-layer, .fan-eye, .fan-place, .fan-hint, .fan-tag, .tree-box, .tree-sel, .gsc-sel')];
    w.at.push(parts.map((e) => { const c = getComputedStyle(e); const r = e.getBoundingClientRect();
      return [(e.getAttribute('class') || '').split(' ')[0], c.transform, c.opacity, r.x.toFixed(1), r.y.toFixed(1)].join('|'); }));
    requestAnimationFrame(tick); };
  requestAnimationFrame((t) => { last = t; requestAnimationFrame(tick); }); }"""
STOP = "() => { const w = window.__w; w.on = false; return { ms: w.ms, at: w.at.map((a) => a.join('~')) }; }"

# where the browser itself draws each layer in front: a check on the page's own maths
TARGETS = """() => { const pad = document.querySelector('.fan-pad'), ls = [...document.querySelectorAll('.fan-layer')];
  const hold = [...document.querySelectorAll('.fan-tag, .fan-hint')]; hold.forEach((e) => e.style.pointerEvents = 'none');
  pad.style.pointerEvents = 'none'; ls.forEach((e) => e.style.pointerEvents = 'auto');
  const out = ls.map((el, i) => { const r = el.getBoundingClientRect(), pts = [];
    for (let j = 0; j < 14; j++) for (let k = 0; k < 14; k++) {
      const x = Math.round(r.x + r.width * (j + .5) / 14), y = Math.round(r.y + r.height * (k + .5) / 14);
      if (document.elementsFromPoint(x, y).includes(el)) pts.push([x, y]); }
    return pts; });
  pad.style.pointerEvents = ''; ls.forEach((e) => e.style.pointerEvents = ''); return out; }"""


def moves(got):
    """The different places the layers were in, frame by frame, in order."""
    out = []
    for a in got["at"]:
        a = "~".join(x for x in a.split("~") if x.startswith(("fan-layer", "fan-tilt")))
        if not out or out[-1] != a:
            out.append(a)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("project")
    ap.add_argument("out")
    ap.add_argument("--maker", default="stern")
    ap.add_argument("--era", default="")
    ap.add_argument("--name", default="scenes")
    ap.add_argument("--prefix", default="after")
    ap.add_argument("--do", default="[]")
    ap.add_argument("--picks", type=int, default=0)
    ap.add_argument("--drag", default="", help="name of the layer to drag onto the screen's middle line")
    ap.add_argument("--motion", action="store_true")
    ap.add_argument("--still", action="store_true")
    a = ap.parse_args()
    repo, project, out = (os.path.abspath(x) for x in (a.repo, a.project, a.out))
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2354-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": a.maker,
                   "manufacturers": {a.maker: {"extract_output": project, "write_assets": project}}}, f)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *x: webui_shot.api(url, m, *x)                  # noqa: E731
    state = lambda: STATE[a.maker](webui_shot.state(url))           # noqa: E731
    from playwright.sync_api import sync_playwright
    bad = 0
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            ctx = browser.new_context(viewport=VIEW, reduced_motion="reduce" if a.still else "no-preference")
            page = ctx.new_page()
            errors, t_page = [], time.time()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("response", lambda q: errors.append("%d %s after %.1f s" % (q.status, q.url[-90:], time.time() - t_page))
                    if q.status >= 400 else None)
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url if a.still else url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", a.maker)
            time.sleep(1)
            if a.era:
                api("ui.set_era", a.era)
                time.sleep(1)
            api("ui.select_tab", "scenes")
            time.sleep(4)
            for _ in range(8):
                t = page.get_by_text("Got it", exact=True)
                if not t.count() or not t.first.is_visible():
                    break
                t.first.click()
                time.sleep(0.4)
            for m, *args in json.loads(a.do):
                print(m, args, api(m, *args), flush=True)
                time.sleep(3)
            time.sleep(3)

            def shot(name):
                time.sleep(0.4)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, name)))
                print("shot", name, flush=True)

            def wait_open():
                page.locator(".fan.on").first.wait_for(state="attached", timeout=90000)
                time.sleep(0.1 if a.still else 0.9)

            def fan_out():
                page.get_by_role("button", name="Fan out").first.click()
                wait_open()

            def gone():
                page.locator(".fan-layer").first.wait_for(state="detached", timeout=20000)

            if a.prefix == "before":
                page.mouse.move(2, 2)
                shot(a.name)
                return 0
            stage = page.locator(".tree-canvas, .gsc-stage").first.bounding_box() or {"x": 0, "y": 0, **VIEW}
            print("few/disabled:", page.get_by_role("button", name="Fan out").first.is_disabled(), flush=True)
            page.evaluate(WATCH)
            t0 = time.time()
            fan_out()
            opened = page.evaluate(STOP)
            fan = state()[FAN[a.maker]]
            print("layers", len(fan["layers"]) - 1, "open after %.2f s" % (time.time() - t0), flush=True)
            page.mouse.move(2, 2)
            if not a.still:
                shot(a.name)
            page.evaluate(WATCH)
            page.get_by_role("button", name="Fold flat").first.click()
            gone()
            time.sleep(0.2)
            closed = page.evaluate(STOP)
            for what, got in (("open", opened), ("fold", closed)):
                ms = sorted(got["ms"])
                between = moves(got)
                print(what, "frames", len(ms), "median %.1f ms, worst %.1f ms" % (ms[len(ms) // 2], ms[-1]),
                      "different places", len(between), flush=True)
                if a.still and len(between) > 3:            # none, flat and unseen, fanned out
                    bad += 1
                    print("MOVED with motion off:", what, [b[:300] for b in between[:5]], flush=True)
                    print([b[-300:] for b in between[:5]], flush=True)

            if a.picks:
                todo, good, never = list(range(1, len(fan["layers"]))), 0, []
                step = max(1, len(todo) // a.picks)
                for i in todo[::step][:a.picks]:
                    fan_out()
                    lay = next(l for l in state()[FAN[a.maker]]["layers"] if l["id"] == fan["layers"][i]["id"])
                    i = state()[FAN[a.maker]]["layers"].index(lay)
                    pts = page.evaluate(TARGETS)[i]
                    hits = []
                    for x, y in pts[::max(1, len(pts) // 40)]:
                        page.mouse.move(x, y)
                        page.wait_for_timeout(25)
                        if page.locator(".fan-layer").nth(i).evaluate("(e) => e.classList.contains('hover')"):
                            hits.append((x, y))
                    hit = hits[len(hits) // 2] if hits else None       # well inside it, not on its very edge
                    if hit is None:
                        never.append((lay["name"], len(pts)))
                        page.keyboard.press("Escape")
                        gone()
                        continue
                    page.mouse.click(*hit)
                    gone()
                    time.sleep(0.25)
                    st = state()
                    sel = (st.get("tree_view") or {}).get("sel") if a.maker == "stern" else st.get("sel")
                    row = page.locator(ROW[a.maker])
                    text = row.first.inner_text().strip().replace("\n", " ") if row.count() else ""
                    ok = sel == lay["id"] and row.count() == 1
                    good += ok
                    if not ok:
                        bad += 1
                    print("ok " if ok else "BAD", i, lay["name"], "->", sel, "| row:", text[:50], flush=True)
                print("picked", good, "of", len(todo[::step][:a.picks]), "- nothing solid in sight:", never, flush=True)

            if a.motion:
                box = {"x": max(0, stage["x"] - 4), "y": max(0, stage["y"] - 4),
                       "width": min(stage["width"] + 8, VIEW["width"] - stage["x"]),
                       "height": min(stage["height"] + 8, VIEW["height"] - stage["y"])}
                film = Film(page, box)
                b = page.get_by_role("button", name="Fan out").first.bounding_box()
                page.mouse.move(b["x"] + 20, b["y"] + 8)
                film.roll(0.8)
                page.mouse.click(b["x"] + 20, b["y"] + 8)
                film.roll(2.2)
                pts = page.evaluate(TARGETS)
                order = [i for i in range(len(pts) - 1, 0, -1) if len(pts[i]) > 4]
                for i in order[::max(1, len(order) // 5)][:5]:
                    page.mouse.move(*pts[i][len(pts[i]) // 2], steps=4)
                    film.roll(0.45)
                page.mouse.down()
                page.mouse.up()
                film.roll(2.0)
                film.save(os.path.join(out, "after_%s-motion.gif" % a.name), 1000)
            if a.drag:
                page.evaluate("localStorage.setItem('pad.scenes.snap', JSON.stringify({ objects: true }))")
                page.reload()
                page.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(3)
                page.locator(LIST[a.maker]).filter(has_text=a.drag).first.click()
                time.sleep(2.5)
                at = lambda: page.locator(PICKED).first.bounding_box()              # noqa: E731
                scr = page.locator(GLASS[a.maker]).first.bounding_box()
                b, mid = at(), scr["x"] + scr["width"] / 2
                x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
                film = None if a.still else Film(page, {"x": max(0, scr["x"] - 4), "y": max(0, scr["y"] - 4),
                                                        "width": scr["width"] + 8, "height": scr["height"] + 8})
                page.mouse.move(x, y)
                page.mouse.down()
                far = mid - 90 if x < mid else mid + 90
                for k in range(1, 25):                          # by hand: up to the line, not yet caught by it
                    page.mouse.move(x + (far - x) * k / 24, y + 14 * k / 24)
                    if film:
                        film.roll(0.04)
                near = mid + (30 if far > mid else -30)
                for k in range(1, 13):
                    page.mouse.move(far + (near - far) * k / 12, y + 14)
                    if film:
                        film.roll(0.04)
                page.wait_for_timeout(400)
                down = lambda: [q["x"] + q["width"] / 2 for q in                    # noqa: E731
                                (g.bounding_box() for g in page.locator(".tree-guide").all()) if q["height"] > q["width"]]
                to, had = near, down()
                for _ in range(40):                             # a pixel at a time, until a line catches it
                    to += -1 if far > mid else 1
                    page.evaluate(WATCH)
                    page.mouse.move(to, y + 14)
                    page.wait_for_timeout(350)
                    if down() and down() != had:
                        break
                    had = down()
                got = [x.split("|") for f in page.evaluate(STOP)["at"] for x in f.split("~")]
                xs = []
                for g in got:
                    if g[0] == got[0][0] and (not xs or xs[-1] != float(g[3])):
                        xs.append(float(g[3]))
                lines, boxes = down(), [q.bounding_box() for q in page.locator(PICKED).all()]
                off = min([abs(b["x"] + b["width"] * f - v) for b in boxes for f in (0, .5, 1) for v in lines] or [99])
                print("snap: box left edge went", xs, "| off the line by %.2f px" % off,
                      "| guide lines down", len(lines), flush=True)
                if abs(off) > 1 or (len(xs) > 2 if a.still else len(xs) < 4):
                    bad += 1
                    print("BAD snap", flush=True)
                if film:
                    film.roll(1.0)
                    for k in (6, 14, 22, 14, 6, 0):             # off the line, and caught again
                        page.mouse.move(to + (k if far > mid else -k), y + 14)
                        film.roll(0.5 if k in (22, 0) else 0.12)
                    film.roll(1.0)
                page.mouse.up()
                if film:
                    film.save(os.path.join(out, "after_%s_snap-motion.gif" % a.name), 1000)
                time.sleep(1)
            if errors:
                bad += 1
                print("PAGE ERRORS", errors[:5], flush=True)
    finally:
        webui_shot.stop_all()
    print("DONE", "BAD" if bad else "OK", bad, flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
