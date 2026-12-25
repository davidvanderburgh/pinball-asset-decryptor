"""PAD-2472: the Play statistics charts, as stills and as looping GIFs of their motion.

    python scripts/shot_pad2472_motion.py <out-dir> <prefix> [stills open filter ball_map title machine]

"stills" writes <prefix>_play_stats.png and <prefix>_play_stats_ball_map.png; the others are films
(<prefix>_play_stats<_name>-motion.gif), stepped by hand like shot_pad2294_motion.py's.  The games are made up (always the
same ones) and go through the app's own counting; the Godzilla playfield is the one this computer kept.  No real history is
read or written.  PAD_SHOT_STILL=1 films with reduced motion.  "frames that move" counts frames unlike the one before.
"""
import json
import os
import random
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "scripts"), REPO]

STILL = bool(os.environ.get("PAD_SHOT_STILL"))
PEOPLE = [("DAV", 1.3), ("MIA", 1.0), ("BOB", .7), ("ZOE", .85)]
MACHINES = [{"id": "id-one", "address": "192.0.2.77", "label": "Godzilla LE at 192.0.2.77"},
            {"id": "id-two", "address": "192.0.2.78", "label": "Godzilla LE at 192.0.2.78"}]


# ---- the app, with made-up games ---------------------------------------------------------------------------------------
def made_up(P, title, seed, count, spots):
    rnd = random.Random(seed)
    names = P.switch_names(title)
    shots = P.shot_map(names)
    loved = {s["name"]: rnd.random() ** 1.5 * 6 + .3 + 4 * bool(s["made"] and s["enter"]) for s in shots}
    busy = {k: rnd.random() ** 3 * 9 + .2 for k in spots}
    taste = {(w, k): rnd.choice((.1, .3, 1, 3)) for w, _ in PEOPLE for k in spots}       # everybody has their own shots
    games, start = [], int(time.time()) - count * 3 * 86400
    for i in range(count):
        start += rnd.randint(2, 4) * 86400 + rnd.randint(0, 9000)
        who = rnd.sample(PEOPLE, rnd.choice((1, 2, 2, 3)))
        by, scores, balls = {}, [], []
        for p, (person, skill) in enumerate(who, 1):
            good = skill * rnd.uniform(.6, 1.5) * (1 + i / count)
            mine = {"shots": {}, "hits": {}}
            for s in shots:
                n = int(loved[s["name"]] * good * rnd.uniform(.3, 1.6))
                miss = int(n * rnd.uniform(.1, .9) + rnd.random()) if s["made"] and s["enter"] else 0
                if n or miss:
                    mine["shots"][P._key(s["made"] or s["enter"])] = [n, miss]
            for k in spots:
                n = int(busy[k] * good * rnd.uniform(.2, 1.8) * taste[person, k])
                if n:
                    mine["hits"][k] = [n, n]
            by[str(p)] = mine
            scores.append(int(good * rnd.uniform(2e7, 9e7)) * 10)
            balls += [[p, int(good * rnd.uniform(25, 80) * 1000)] for _ in range(3)]
        total = {"shots": {}, "hits": {}}
        for mine in by.values():
            for what, into in total.items():
                for k, (a, b) in mine[what].items():
                    got = into.setdefault(k, [0, 0])
                    got[0] += a
                    got[1] += b
        games.append({"who": {str(p): ["", w[0], ""] for p, w in enumerate(who, 1)}, "by": by if len(who) > 1 else {},
                      "start": start, "seconds": sum(b for _, b in balls) // 1000 + 20, "finished": True, "players": len(who),
                      "scores": scores, "balls": balls, "shots": total["shots"], "hits": total["hits"]})
    return {"title": title, "files": [["%d-000.rec" % start, 1]], "games": games}


def app():
    from pinball_decryptor.core import play_stats as P
    from pinball_decryptor.webui import host
    from pinball_decryptor.webui.tabs import play_stats as tab
    with open(os.environ["PAD_SHOT_PICTURE"], encoding="utf-8") as f:
        gz = json.load(f)
    # the second title stands on the same picture upside down, so a film shows which one is up
    import base64
    import io
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(gz["art"].split(",", 1)[1]))).convert("L").rotate(180)
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    other = dict(gz, art="data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
                 at={k: [gz["w"] - x, gz["h"] - y] for k, (x, y) in gz["at"].items()})
    second = next(t for t in P._shipped() if t.startswith("jurassic_park"))
    spots = [k for k in gz["at"] if int(k.split("/")[0]) >= P.FIRST_BOARD][::2]
    store = {"id-one": [made_up(P, second, 5, 14, spots[::2]), made_up(P, "godzilla_le", 1, 26, spots)],
             "id-two": [made_up(P, "godzilla_le", 9, 17, spots)]}
    P.recordings = lambda mid, within=None: (store.get(mid, []), 0)
    P.picture = lambda title: gz if title == "godzilla_le" else other
    tab.machines = lambda extra=(): MACHINES
    return host.main(["--serve"])


# ---- the films ---------------------------------------------------------------------------------------------------------
def scroll_to(page, what):
    """The page's own scroller, so *what* (a card's title) stands at the top."""
    page.evaluate("""(what) => { const c = [...document.querySelectorAll('.ps-page .card, .ps-page .ps-card')]
        .find((e) => e.textContent.trim().startsWith(what)); c.scrollIntoView({ block: 'start' }); }""", what)


def pick(film, page, title, value):
    """Choose *value* in the picker whose menu holds it, off camera, and wait for the new numbers."""
    import webui_shot
    old = webui_shot.state(film.url)["playstats"]["page"]
    want = dict({k: old[k] for k in ("title", "span", "player")}, **{title: value})
    webui_shot.api(film.url, "playstats.pick", want["title"], want["span"], want["player"])


def boxed(page, sel, pad=6, most=None):
    b = page.locator(sel).first.bounding_box()
    h = min(b["height"] + 2 * pad, 994 - max(0, b["y"] - pad))
    return {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad), "width": b["width"] + 2 * pad, "height": min(h, most or h)}


def film_of(M, page, url, clip, scale):
    f = M.Film(page, clip, scale)
    f.url, f.many = url, False
    return f


def film_open(M, page, url):
    import webui_shot
    webui_shot.api(url, "ui.select_tab", "extract")
    time.sleep(1.5)
    f = film_of(M, page, url, page.main_box, .62)
    f.start()
    webui_shot.api(url, "ui.select_tab", "playstats")
    f.until("!!document.querySelector('.ps-tiles')")
    f.run(1500)
    f.still(700)
    # the charts further down draw in when they are scrolled to
    page.evaluate("document.querySelector('.ps-grid2').scrollIntoView({ block: 'start' })")
    f.run(1300)
    f.still(1200)
    return f


SHOWS = "[...document.querySelectorAll('.ps-tile b')].some((b) => /%s/.test(b.textContent))"


def film_filter(M, page, url):
    page.evaluate("document.querySelector('.ps-grid2').scrollIntoView({ block: 'start' })")
    time.sleep(1.5)
    f = film_of(M, page, url, page.main_box, .62)
    f.start()
    f.still(700)
    for key, value in (("span", "ten"), ("span", "all"), ("player", page.someone), ("player", "")):
        was = page.evaluate("document.querySelector('.ps-shots').textContent")
        pick(f, page, key, value)
        f.until("document.querySelector('.ps-shots').textContent !== %s || !!document.querySelector('.ps-one') !== %s" % (
            json.dumps(was), json.dumps(key == "player" and not value)))
        f.run(900)
        f.still(900)
    return f


def film_tiles(M, page, url):
    f = film_of(M, page, url, boxed(page, ".ps-tiles"), .9)
    f.start()
    f.still(700)
    for value in ("ten", "all"):
        was = page.evaluate("document.querySelector('.ps-tiles .roll-t, .ps-tiles b').textContent")
        pick(f, page, "span", value)
        f.until("document.querySelector('.ps-tiles .roll-t, .ps-tiles b').textContent !== %s" % json.dumps(was))
        f.run(1100)
        f.still(700)
    return f


def film_ball_map(M, page, url):
    f = film_of(M, page, url, page.main_box, .62)
    f.start()
    page.evaluate("document.querySelector('.ps-pf').scrollIntoView({ block: 'start' })")
    time.sleep(.3)
    f.clip = boxed(page, ".ps-pf", 0)
    f.run(1300)
    f.still(700)
    for key, value in (("player", page.someone), ("player", ""), ("span", "ten")):
        was = page.evaluate("document.querySelector('.ps-hits').textContent")
        pick(f, page, key, value)
        f.until("document.querySelector('.ps-hits').textContent !== %s" % json.dumps(was))
        page.evaluate("document.querySelector('.ps-pf').scrollIntoView({ block: 'start' })")
        f.run(700)
        f.still(700)
    return f


def film_title(M, page, url):
    page.evaluate("document.querySelector('.ps-pf').scrollIntoView({ block: 'start' })")
    time.sleep(1.5)
    f = film_of(M, page, url, page.main_box, .62)
    f.start()
    f.still(500)
    for title in page.titles[::-1] if page.titles[0] == "godzilla_le" else page.titles:
        was = page.evaluate("document.querySelector('.ps-pf img').src.length")
        pick(f, page, "title", title)
        f.until("(document.querySelector('.ps-pf img') || {src: ''}).src.length !== %d" % was)
        page.evaluate("document.querySelector('.ps-pf').scrollIntoView({ block: 'start' })")
        f.run(1300)
        f.still(700)
    return f


def film_machine(M, page, url):
    import webui_shot
    f = film_of(M, page, url, page.main_box, .62)
    f.start()
    f.still(500)
    for mid in ("id-two", "id-one"):
        webui_shot.api(url, "playstats.pick_machine", mid)
        f.until("document.querySelector('.ps-tiles') && document.querySelector('.ps-pick').textContent.includes(%s)"
                % json.dumps("77" if mid == "id-one" else "78"))
        f.run(1500)
        f.still(700)
    return f


FILMS = {"open": film_open, "filter": film_filter, "tiles": film_tiles, "ball_map": film_ball_map, "title": film_title,
         "machine": film_machine}


def main():
    import webui_shot
    import shot_pad2294_motion as M
    from shot_pad2471_motion import between
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    # what waits to be seen (.ps-wait) stands still for the camera too
    held = "a.effect.target.classList.contains('held')"
    assert held in M.DRIVE
    M.DRIVE = M.DRIVE.replace(held, "(%s || a.effect.target.closest('.ps-wait'))" % held)
    names = sys.argv[3:] or ["stills", *FILMS]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2472-")
    pic = os.path.join(os.environ["APPDATA"], "pinball_decryptor", "machine_names", "godzilla_le.playfield.json")
    settings = os.path.join(scratch, "settings_in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "theme": "dark"}, f)
    proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": os.pathsep.join([REPO, site.getusersitepackages()]), "PAD_SHOT_PICTURE": pic,
        "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")},
        app_cmd=[sys.executable, os.path.abspath(__file__), "--app"])
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            for name in names:
                browser = p.chromium.launch(channel="msedge")
                kw = {"reduced_motion": "reduce"} if STILL else {}
                page = browser.new_page(viewport={"width": 1440, "height": 1000}, **kw)
                page.set_default_timeout(20000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
                webui_shot.api(url, "ui.select_tab", "playstats")
                if name != "stills":
                    page.clock.install()
                page.goto(url + ("&" if "?" in url else "?") + ("" if name == "stills" else "motion=1"))
                page.wait_for_function("window.__padReady === true", timeout=60000)
                webui_shot.api(url, "playstats.pick_machine", "id-one")
                webui_shot.api(url, "playstats.pick", "godzilla_le", "all", "")
                page.wait_for_selector(".ps-pf")
                if page.get_by_text("Hide log").count():
                    page.get_by_text("Hide log").first.click()
                time.sleep(2)
                now = webui_shot.state(url)["playstats"]["page"]
                page.someone, page.titles = now["players"][1][0], now["titles"]
                b = page.locator(".ps-page").bounding_box()
                page.main_box = {"x": b["x"], "y": b["y"], "width": b["width"], "height": min(b["height"], 1000 - b["y"])}
                if name == "stills":
                    page.screenshot(path=os.path.join(out_dir, prefix + "_play_stats.png"))
                    page.evaluate("document.querySelector('.ps-pf').scrollIntoView({ block: 'start' })")
                    time.sleep(.5)
                    page.screenshot(path=os.path.join(out_dir, prefix + "_play_stats_ball_map.png"))
                else:
                    film = FILMS[name](M, page, url)
                    print(name, "frames that move:", between(film), flush=True)
                    keep = os.path.join(out_dir, "frames_%s_%s" % (prefix, name))
                    shutil.rmtree(keep, ignore_errors=True)
                    if os.environ.get("PAD_SHOT_FRAMES"):
                        os.makedirs(keep)
                        for i, (im, _, _) in enumerate(film.frames):
                            im.save(os.path.join(keep, "%03d.png" % i))
                    tail = "" if name == "open" else "_" + name
                    film.save(os.path.join(out_dir, "%s_play_stats%s-motion.gif" % (prefix, tail)), False)
                if errors:
                    print("page errors:", errors)
                browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(app() if "--app" in sys.argv else main())
