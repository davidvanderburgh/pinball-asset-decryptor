"""PAD-2475: My machines' own motion as looping GIFs and one still from the middle of each move.

    python scripts/shot_pad2475_motion.py <out-dir> <prefix> [search offline download card]

Built on shot_pad2294_motion.py and shot_pad2471_motion.py: the page's clock and animations are stepped by hand, so a GIF runs
at the app's real speed, and the same script films older code.  Every machine in it is made up (192.0.2.x) and no network is
searched.  PAD_SHOT_STILL=1 films with reduced motion and fails if anything is seen between the start and the end of a move.
"""
import os
import shutil
import sys
import tempfile
import time

import shot_pad2294 as S
import shot_pad2294_motion as M
import shot_pad2471_motion as P
import webui_shot

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2475_host.py")
os.environ["PAD_UI_CAPTURE"] = "1"                       # nothing asks the real network
STILL = P.STILL
GZ, FOO, DP = "192.0.2.21", "192.0.2.34", "192.0.2.47"


def put(url, **values):
    webui_shot.api(url, "ui.shot_state", "shellx", values)


def page_state(**values):
    out = {"rows": [], "watch": False, "watch_text": "", "checking": False, "open": True, "loaded": True, "network": [],
           "newer_count": 0, "online": {}, "finding": False, "find_pct": 0, "find_note": "", "find_kind": "", "remote": "",
           "remote_view": "boot", "buttons": [], "backup": {"auto": True, "keep": 5, "busy": False, "any": False}}
    out.update(values)
    return out


def found(address, title, build):
    return {"address": address, "known": True, "name": "", "title": title, "build": build, "newer": "", "announces": True, "game": ""}


def row(n, mfr, maker, name, title, build, address, **more):
    out = {"id": "m%d" % n, "name": name, "mfr": mfr, "maker": maker, "noun": "card image", "page_words": "", "transfer": False,
           "shared_move": mfr != "stern", "title": title, "edition": "", "build": build, "card": "C:/cards/%s.img" % name,
           "card_name": "%s.img" % title.lower().replace(" ", "_"), "card_missing": False, "size": "14.8 GB", "lineage": "Stock",
           "project": "", "project_name": "", "project_missing": False, "more_projects": [], "project_how": "", "game_projects": [],
           "newer": "", "newer_url": "", "can_get": False, "patches": False, "version": [], "game": "", "address": address,
           "multi": False, "waiting": None, "games": [], "art": [], "backup_machines": [], "backups": [], "backup_last": "",
           "announces": True}
    out.update(more)
    return out


ROWS = [row(1, "stern", "Stern", "Godzilla", "Godzilla", "1.17", GZ),
        row(2, "jjp", "Jersey Jack", "Wonka", "Willy Wonka", "3.01", FOO),
        row(3, "spooky", "Spooky", "Scooby", "Scooby-Doo", "1.30", DP)]
STOCK = [{"mac": "02:00:00:00:00:01", "address": "192.0.2.60", "title": "Jersey Jack machine", "label": "Jersey Jack machine",
          "sure": True, "confirmed": False, "missing": False, "why": "It says its name on the network.", "note": "", "maker": "",
          "name": "", "last": ""},
         {"mac": "02:00:00:00:00:02", "address": "192.0.2.61", "title": "Spooky machine", "label": "Spooky machine",
          "sure": False, "confirmed": False, "missing": False, "why": "Its network card is one Spooky uses.", "note": "", "maker": "",
          "name": "", "last": ""}]


def netlook(**values):
    return dict({"looking": False, "looked": "", "stock": [], "devices": [], "router": None, "count": 0}, **values)


def opened(page, url, machines, **more):
    webui_shot.api(url, "shellx.machines_open")
    page.wait_for_selector(".sx-mach-page")
    time.sleep(1.5)                                      # its own first refresh
    webui_shot.api(url, "ui.shot_hold")
    put(url, machines=page_state(), netlook=netlook(), maker_get=None)
    time.sleep(0.5)
    put(url, machines=machines, **more)
    time.sleep(1.0)
    if page.locator(".mach-drop").count() != 1:
        raise SystemExit("My machines is not open")


def film_search(page, url):
    """An empty list; the search ends with two machines, whose lamps light when they answer, and two PAD can't read."""
    opened(page, url, page_state())
    f = M.Film(page, {"x": 0, "y": 50, "width": 1280, "height": 620}, 0.7)
    f.start()
    f.still(600)
    for pct in (35, 80):
        put(url, machines=page_state(finding=True, find_pct=pct, find_note="Looking over your network…"), netlook=netlook(looking=True))
        f.until("Math.abs(parseFloat((document.querySelector('.mach-find .prog i') || { style: { width: '0' } }).style.width) - %d) < 1" % pct)
        f.run(260)
        f.still(300)
    done = dict(find_pct=100, find_kind="ok", find_note="Found 2 machines.",
                network=[found(GZ, "Godzilla", "1.17"), found(FOO, "Foo Fighters", "1.04")])
    put(url, machines=page_state(**done), netlook=netlook(looking=True))
    f.until("document.querySelectorAll('.mach-net').length === 2")
    f.first = len(f.frames)
    f.run(420)
    f.still(500)
    put(url, machines=page_state(online={GZ: True, FOO: True}, **done), netlook=netlook(looking=True))
    f.until("document.querySelectorAll('.mach-net .mach-dot.on').length === 2")
    f.run(620)
    f.still(500)
    put(url, netlook=netlook(looking=False, stock=STOCK, looked="10:15"))
    f.until("document.querySelectorAll('.md-stock').length === 2")
    f.run(420)
    f.still(1200)
    return f


def film_offline(page, url):
    """Three makers' machines are on; one goes off and comes back."""
    on = {GZ: True, FOO: True, DP: True}
    opened(page, url, page_state(rows=ROWS, online=on))
    dot = ".mach-item[data-addr=\"%s\"] .mach-dot" % FOO
    page.locator(".mach-item").first.evaluate("(e) => e.scrollIntoView({ block: 'start' })")
    time.sleep(0.3)
    b = page.locator(".mach-item").first.bounding_box()
    f = M.Film(page, {"x": b["x"] - 10, "y": b["y"] - 10, "width": min(760, 1280 - b["x"]), "height": min(820 - b["y"], 400)})
    f.start()
    f.still(700)
    for now, cls in ((False, "off"), (True, "on")):
        put(url, machines=page_state(rows=ROWS, online=dict(on, **{FOO: now})))
        f.until("!!document.querySelector('%s.%s')" % (dot, cls))
        if now:
            f.first = len(f.frames)
        f.run(620)
        f.still(900)
    return f


def film_download(page, url):
    """A download on its last stretch, then done, its line put away and a failed one after it."""
    get = {"kind": "card", "label": "Godzilla 1.17", "newer": "1.17", "mfr": "stern", "can": [], "words": "10.6 of 14.8 GB, 2 minutes left"}
    opened(page, url, page_state(rows=ROWS, online={GZ: True}), maker_get=dict(get, step="download", pct=72))
    b = page.locator(".mach-getting").bounding_box()
    f = M.Film(page, {"x": b["x"] - 10, "y": b["y"] - 12, "width": min(b["width"] + 20, 1280 - b["x"] + 10), "height": 230}, 0.8)
    f.start()
    f.still(700)
    put(url, maker_get=dict(get, step="unpack", pct=94, words="Unpacking the card image"))
    f.until("document.querySelector('.mach-getting .prog i').style.width === '94%'")
    f.run(260)
    f.still(400)
    put(url, maker_get=dict(get, step="done", pct=100, words="C:\\Cards\\godzilla_le-1_17_0.raw", can=["send", "flash"],
                            flash_words="Build / flash SD card"))
    f.until("!!document.querySelector('.mach-getting.done')")
    f.first = len(f.frames)
    f.run(900)
    f.still(1200)
    return f


CARD = {"address": GZ, "game": "Godzilla", "game_dir": "", "platform": "Stern Spike 2", "build": "1.17", "host": "", "kind": "game",
        "kind_words": "The stock card", "read_at": "10:15:00", "stern_update": None, "menu": None, "disks": [],
        "summary": "One game · 14.8 GB card, 3.1 GB free for games",
        "card": {"size": "14.8 GB", "label": "16 GB", "maker": "SanDisk", "maker_id": "", "name": "SC16G", "date": "3/2024", "unused": ""},
        "parts": [dict(n=n, start=i, role=role, what=role, size=size, pct=pct, used=used, free=free, used_pct=share, mount="", game="", folders=[])
                  for i, (n, role, size, pct, used, free, share) in enumerate([
                      (1, "Boot", "0.5 GB", 5, "0.2 GB", "0.3 GB", 45), (2, "System", "2.0 GB", 14, "1.2 GB", "0.8 GB", 62),
                      (3, "Game", "7.6 GB", 50, "6.1 GB", "1.5 GB", 80), (5, "Settings", "1.0 GB", 9, "0.2 GB", "0.8 GB", 24),
                      (6, "Spare", "3.0 GB", 22, "1.6 GB", "1.4 GB", 55)])]}
CARD["bar"] = [dict(n=p["n"], pct=p["pct"], used_pct=p["used_pct"]) for p in CARD["parts"]]


def film_card(page, url):
    """A machine's SD card map fills when its card has been read, then eases when it is read again."""
    on = {GZ: True}
    opened(page, url, page_state(rows=ROWS[:1], online=on, remote=GZ), msurvey={"views": {}, "reading": GZ, "notes": {}})
    page.wait_for_selector(".md-slide.open .md-boot")
    time.sleep(0.5)
    b = page.locator(".md-slide").bounding_box()
    page.add_style_tag(content=".md-screen { height: 90px !important; min-height: 0 !important; aspect-ratio: auto !important; }")
    f = M.Film(page, {"x": b["x"] - 60, "y": 60, "width": 1280 - b["x"] + 60, "height": 560}, 0.9)
    f.start()
    f.still(600)
    put(url, msurvey={"views": {GZ: CARD}, "reading": "", "notes": {}})
    f.until("document.querySelectorAll('.md-seg i').length === 5")
    f.first = len(f.frames)
    f.run(960)
    f.still(800)
    parts = [dict(p, used_pct=93 if p["n"] == 3 else p["used_pct"], used="7.1 GB" if p["n"] == 3 else p["used"]) for p in CARD["parts"]]
    put(url, msurvey={"views": {GZ: dict(CARD, parts=parts, read_at="10:16:00")}, "reading": "", "notes": {}})
    f.until("[...document.querySelectorAll('.md-seg i')].some((e) => e.style.width === '93%')")
    f.run(420)
    f.still(1000)
    return f


SETTLED = 60            # with reduced motion a change is there at once: up to three 20 ms steps for the page to draw it


def settles(film):
    """The longest time (ms) in which every step still looked different from the step before."""
    longest = run = 0
    for (a, _, _), (b, ms, _) in zip(film.frames, film.frames[1:]):
        run = run + 20 if a.size == b.size and a.tobytes() != b.tobytes() else 0
        longest = max(longest, run)
    return longest


FILMS = {"search": film_search, "offline": film_offline, "download": film_download, "card": film_card}


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    names = sys.argv[3:] or list(FILMS)
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2475m-")
    bad = []
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for name in names:                           # a server each: what a film holds off stays off
                proc, url = S.serve(tempfile.mkdtemp(dir=scratch))
                try:
                    webui_shot.api(url, "ui.pick_manufacturer", "stern")
                    page = S.open_page(p, url, "" if STILL else "1", **({"reduced_motion": "reduce"} if STILL else {}))
                    page.set_default_timeout(8000)
                    film = FILMS[name](page, url)
                    n = P.between(film)
                    print(name, "frames that move:", n, flush=True)
                    if STILL:
                        ms = settles(film)
                        print(name, "reduced motion, the longest change takes ms:", ms, flush=True)
                        if ms > SETTLED:
                            bad.append(name)
                    film.save(os.path.join(out_dir, "%s_%s-motion.gif" % (prefix, name)), False)
                    at = film.first + (12 if name == "card" else 16 if name == "download" else 4)
                    film.frames[at][0].save(os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
                    page.context.browser.close()
                finally:
                    proc.terminate()
                    time.sleep(1)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if bad:
        raise SystemExit("moves with reduced motion: " + ", ".join(bad))


if __name__ == "__main__":
    main()
