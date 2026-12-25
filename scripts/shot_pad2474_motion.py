"""PAD-2474: the playfield, Machine health and the Spike 1 grid as they move: a looping GIF and one still from the middle.

    python scripts/shot_pad2474_motion.py <out-dir> <prefix> [playfield bulbs health spike1]
    python scripts/shot_pad2474_motion.py <out-dir> <prefix> fps [seconds]

Built on shot_pad2294_motion.py: the page's clock is stepped by hand, so a GIF runs at real speed.  The same script films
older code.  PAD_SHOT_STILL=1 films with reduced motion and fails if anything moves after the change itself.
`fps` measures the playfield page in real time instead: frames a second and what each costs to draw.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from PIL import ImageChops

import shot_pad2294 as S
import shot_pad2294_motion as M
import webui_shot

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2474_host.py")
STILL = bool(os.environ.get("PAD_SHOT_STILL"))
BATS = [["L", [105, 612], [142, 634], [142, 590], 8, 9, 5], ["R", [208, 612], [171, 634], [171, 590], 8, 9, 5]]
TAP = """(() => { const R = window.EventSource;                       // the page's event stream, so a film can send its own
  window.EventSource = function (u) { const e = window.__es = { close() {} };
    if (%s) { const r = new R(u); r.onopen = () => e.onopen && e.onopen(); r.onmessage = (m) => e.onmessage && e.onmessage(m); }
    else setTimeout(() => e.onopen && e.onopen(), 0);
    return e; };
  window.__send = (d) => __es.onmessage({ lastEventId: "", data: JSON.stringify({ type: "frame", data: d }) }); })()"""


def demo(seconds=240):
    """The playfield page of the repo's own demo: made-up artwork and lamps. Returns (process, its address)."""
    env = dict(os.environ, USERPROFILE=tempfile.mkdtemp(prefix="pad2474h-"))         # never the user's own picks
    p = subprocess.Popen([sys.executable, "-u", os.path.join(S.REPO, "scripts", "playfield_demo.py"), "field", "--cabinet",
                          "--window", "none", "--seconds", str(seconds)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, env=env)
    got, seen = [], []

    def read():
        for line in p.stdout:
            seen.append(line)
            m = re.search(r"https?://\S+", line)
            if m and not got:
                got.append(m[0])
    threading.Thread(target=read, daemon=True).start()
    end = time.time() + 30
    while not got and time.time() < end and p.poll() is None:
        time.sleep(0.1)
    if not got:
        p.kill()
        raise SystemExit("the demo did not start: " + "".join(seen)[-1500:])
    return p, got[0]


def open_playfield(pw, url, live, look="led"):
    b = pw.chromium.launch(channel="chrome")
    page = b.new_page(viewport={"width": 1280, "height": 860}, **({"reduced_motion": "reduce"} if STILL else {}))
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.add_init_script(TAP % ("true" if live else "false"))

    def state(route):
        r = route.fetch()
        st = r.json()
        if "lamp_look" in st:
            st["lamp_look"] = look
        route.fulfill(response=r, body=json.dumps(st))
    page.route("**/state?*", state)
    return page


def send(page, **frame):
    page.evaluate("(d) => __send(d)", frame)


def film_playfield(page, url, look="led"):
    page.goto(url)
    page.wait_for_selector("canvas")
    time.sleep(1.5)
    st = page.evaluate("fetch('/state?t=' + new URLSearchParams(location.search).get('t') + '&page=x').then((r) => r.json())")
    fids = [str(f[0]) for f in st["view"]["fixtures"]]
    coils = [k for c in st["view"]["coils"] for k in (str(c[0]), str(c[-1]), "%s-%s" % (c[0], c[1]))]
    sws = [str(s[3]) for s in st["view"]["switches"]]
    boxes = page.evaluate("[...document.querySelectorAll('canvas')].map((c) => { const b = c.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })")
    x, y, w, h = max(boxes, key=lambda b: b[2] * b[3])
    f = M.Film(page, {"x": max(0, x - 10), "y": max(0, y - 6), "width": min(w + 20, 700), "height": min(h + 12, 850)}, 0.8)
    f.many = True
    f.start()
    spec = {"r": 7, "flippers": BATS}
    lamp = [255, 226, 160, 1, 9] if look == "bulb" else [255, 255, 255, 1, 9]
    send(page, fx={k: None for k in fids}, coil={k: False for k in coils}, balls={"spec": spec, "b": [], "f": []})
    page.clock.run_for(400)
    f.still(500)
    odd = {k: (lamp if i % 2 else None) for i, k in enumerate(fids)}
    for names, lit, ball in ((["L"], odd, [140, 560]), ([], {k: None for k in fids}, [150, 470]),
                             (["R"], odd, [180, 560]), ([], {k: None for k in fids}, [165, 470])):
        send(page, fx=lit, coil={k: bool(names) for k in coils[:3]}, sw={k: bool(names) for k in sws[:4]},
             balls={"b": [[1, *ball]], "f": names})
        f.run(260 if names else 480)
        f.still(500)
    return f


NAMES = ["Left flipper button", "Right flipper button", "Left ramp entrance", "Shooter lane", "Left orbit", "Center spinner"]


def health(n):
    """Machine health after n events, as core/machine_health.py sends it."""
    now = 1790000000.0
    evs = [{"n": i, "t": now + i * 0.7, "k": ("switch", "switch", "coil", "coil")[i % 4], "name": NAMES[(i // 2) % len(NAMES)],
            "what": ("closed", "open", "fired", "fired")[i % 4]} for i in range(max(0, n - 40), n)]
    last = evs[-1]
    return {"title": "godzilla_le", "state": "live", "note": "", "counts_game": True, "now": now + n * 0.7, "lost": 0,
            "switches": [{"node": 8, "bit": i, "name": s, "closed": last["name"] == s and last["what"] == "closed", "hits": 3 + n // 6,
                          "ago": 0.1 if last["name"] == s else 4 + i} for i, s in enumerate(NAMES)],
            "coils": [{"node": 9, "idx": i, "name": s, "fires": 2 + n // 8, "ago": 0.1 if last["what"] == "fired" and not i else 5 + i}
                      for i, s in enumerate(["Left flipper", "Right flipper", "Auto launch"])],
            "boards": [{"node": b, "answering": True, "faults": 0} for b in (1, 8, 9, 10, 11)],
            "events": evs, "log": [], "series": {k: [[now + i * 5, v + (i * 7) % 5] for i in range(80)]
                                                 for k, v in (("cpu", 38), ("mem", 51), ("load", 1))},
            "modes": [], "has_runtime": False, "game_pid": 1, "mem_avail_mb": 480}


def film_health(page, url):
    def put(n):
        webui_shot.api(url, "ui.shot_state", "network", {"health": health(n)})
    webui_shot.api(url, "ui.select_tab", "network")
    webui_shot.api(url, "ui.shot_state", "network", {"health_open": True, "health_inline": False, "health_pf": None, "health_note": "",
                                                     "health_choices": [{"id": "m", "label": "Godzilla LE"}], "health_target": "m"})
    put(20)
    page.wait_for_selector(".mh-ev")
    time.sleep(1.5)
    f = M.Film(page, {"x": 0, "y": 0, "width": 1280, "height": 720}, 0.72)
    f.start()
    f.still(700)
    for n in (21, 22, 23, 25, 26):
        was = page.evaluate("document.querySelector('.mh-ev').textContent")
        put(n)
        f.until("document.querySelector('.mh-ev').textContent !== %s" % json.dumps(was))
        f.run(300)
        f.still(600)
    return f


def film_spike1(page, url):
    def put(on):
        lamps = {str(node * 64 + i): "#ffc45c" for node in (8, 9, 10) for i in range(16) if (i + node) % 3 == on} if on is not None else {}
        webui_shot.api(url, "ui.shot_live", {
            "made": [8 * 64 + 3, 9 * 64 + 5] if on else [], "coils": [9 * 64 + 1, 9 * 64 + 7, 11 * 64 + 2] if on else [], "lamps": lamps,
            "nodes": [0, 1, 8, 9, 10, 11], "balls": {},
            "sections": [["sw", "Switch matrix"], ["lamp", "Lamps"], ["coil", "Coils"]], "ball": {}})
    webui_shot.api(url, "ui.set_era", "spike1")
    webui_shot.api(url, "ui.select_tab", "emulate_spike1")
    put(None)
    webui_shot.api(url, "ui.shot_state", "emulate_spike1", {"view_open": True, "view_popout": False, "view_mode": "dmd", "sw": {
        "cols": 16, "names": [], "key_rows": [], "svc": [], "readout": ""}})
    page.wait_for_selector(".emu-grid")
    time.sleep(2.5)                                  # the log pane under it opens late, and takes its height
    page.locator(".emu-grid").last.evaluate("(e) => e.scrollIntoView({ block: 'end' })")
    time.sleep(0.6)
    b = page.locator(".emu-grid-wrap").first.bounding_box()
    top = max(64, b["y"] - 10)                       # under the app's own top bar
    f = M.Film(page, {"x": max(0, b["x"] - 10), "y": top, "width": min(b["width"] + 20, 520), "height": min(b["y"] + b["height"] + 10, 810) - top})
    f.start()
    f.still(500)
    for on in (1, None, 2, None):
        put(on)
        f.until("document.querySelectorAll('.emu-grid .cell.coil.on').length %s 0" % (">" if on else "==="))
        f.run(320)
        f.still(500)
    return f


def moving(film):
    """Frames seen to differ from the one before inside a move, the change itself (the move's first two frames) not counted."""
    n = at = 0
    for (a, _, _), (b, _, now) in zip(film.frames, film.frames[1:]):
        at = at + 1 if now else 0
        n += at > 2 and max(hi for _, hi in ImageChops.difference(a, b).getextrema()) > 12
    return n


def keep(film, out_dir, prefix, name):
    n = moving(film)
    print(name, "frames that move:", n, flush=True)
    if STILL:
        if n:
            raise SystemExit("%s moves under reduced motion" % name)
        return
    film.save(os.path.join(out_dir, "%s_%s-motion.gif" % (prefix, name)), prefix == "after")
    at = [i for i, (_, _, m) in enumerate(film.frames) if m]
    film.frames[at[3]][0].save(os.path.join(out_dir, "%s_%s.png" % (prefix, name)))


COUNT = """(() => { const R = window.requestAnimationFrame.bind(window); window.__c = []; window.__t = [];
  window.requestAnimationFrame = (f) => R((t) => { const a = performance.now(); f(t); __c.push(performance.now() - a); __t.push(t); }); })()"""
#: 40 frames of balls and flippers a second, over the demo's own lamps
PLAY = """(spec) => { let i = 0; __send({ balls: { spec, b: [], f: [] } });
  setInterval(() => { i++; const x = 150 + 90 * Math.sin(i / 9), y = 350 + 230 * Math.cos(i / 13);
    __send({ balls: { b: [[1, x, y], [2, y / 2, x * 2]], f: i % 16 < 6 ? ["L", "R"] : [] } }); }, 25); }"""


def fps(pw, seconds):
    p, url = demo(int(seconds * 2 + 40))
    try:
        for look in ("led", "bulb"):
            page = open_playfield(pw, url, True, look)
            page.add_init_script(COUNT)
            page.goto(url)
            page.wait_for_selector("canvas")
            page.evaluate(PLAY, {"r": 7, "flippers": BATS})
            time.sleep(1.5)
            page.evaluate("__c.length = 0; __t.length = 0")
            time.sleep(seconds)
            print(look, json.dumps(page.evaluate("""() => { const c = [...__c].sort((a, b) => a - b), t = [...new Set(__t)];
              return { fps: +(1000 * (t.length - 1) / (t[t.length - 1] - t[0])).toFixed(1),
                ms_a_frame: +(c.reduce((a, b) => a + b, 0) / t.length).toFixed(3), max: c[c.length - 1] }; }""")), flush=True)
            page.context.browser.close()
    finally:
        p.terminate()


def main():
    out_dir, prefix, names = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3:] or ["playfield", "bulbs", "health", "spike1"]
    os.makedirs(out_dir, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        if names[0] == "fps":
            return fps(pw, float(names[1]) if len(names) > 1 else 6)
        for name, look in (("playfield", "led"), ("bulbs", "bulb")):
            if name in names:
                p, url = demo()
                try:
                    page = open_playfield(pw, url, False, look)
                    keep(film_playfield(page, url, look), out_dir, prefix, name)
                    page.context.browser.close()
                finally:
                    p.terminate()
        app = [n for n in names if n in ("health", "spike1")]
        if not app:
            return None
        scratch = tempfile.mkdtemp(prefix="pad2474m-")
        proc, url = S.serve(scratch)
        try:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            for name in app:
                page = S.open_page(pw, url, "" if STILL else "1", **({"reduced_motion": "reduce"} if STILL else {}))
                page.set_default_timeout(8000)
                keep({"health": film_health, "spike1": film_spike1}[name](page, url), out_dir, prefix, name)
                page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
