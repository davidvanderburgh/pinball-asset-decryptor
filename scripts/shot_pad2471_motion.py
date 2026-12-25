"""PAD-2471: the shell's own motion as looping GIFs and one still from the middle of each move.

    python scripts/shot_pad2471_motion.py <out-dir> <prefix> [progress window menu-marker menu-fold theme list tv]

Built on shot_pad2294_motion.py: the page's clock and animations are stepped by hand, so a GIF runs at the app's real speed.
The same script films older code.  PAD_SHOT_ZOOM and PAD_SHOT_THEME change the look; PAD_SHOT_STILL=1 films with reduced
motion and fails if anything is seen between the start and the end of a move.
"""
import copy
import os
import random
import shutil
import sys
import tempfile
import time

import shot_pad2294 as S
import shot_pad2294_motion as M
import webui_shot

sys.path.insert(0, S.REPO)
S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2471_host.py")
STILL = bool(os.environ.get("PAD_SHOT_STILL"))
WHOLE = {"x": 0, "y": 0, "width": 1280, "height": 820}


def network(url, **values):
    webui_shot.api(url, "ui.shot_state", "network", values)


def go(page, url, tab, sub=None):
    webui_shot.api(url, "ui.select_tab", tab)
    if sub is not None:
        webui_shot.api(url, tab + ".open_sub", sub)
    time.sleep(1.5)


def item(page, label):
    return page.locator("nav.rail .item", has_text=label).first


def film_progress(page, url):
    go(page, url, "network", "remote")
    network(url, scanning=True, scan_pct=4, scan_note="Looking over your network...", address="192.0.2.10",
            machine_game="Godzilla")
    page.wait_for_selector(".prog")
    b = page.locator(".prog").first.bounding_box()
    f = M.Film(page, {"x": max(0, b["x"] - 20), "y": max(0, b["y"] - 90), "width": 640, "height": 150})
    f.start()
    f.still(600)
    for pct in (60, 75, 100):
        network(url, scan_pct=pct)
        f.until("Math.abs(parseFloat(document.querySelector('.prog i').style.width) - %d) < 1" % pct)
        f.run(260)
        f.still(400)
    return f


def film_window(page, url):
    f = M.Film(page, WHOLE, 0.7)
    page.evaluate("import('/static/js/core/dialogs.js').then((m) => { window.__dialog = m.openDialog; })")
    page.wait_for_function("!!window.__dialog")
    f.start()
    f.still(600)
    page.evaluate("__dialog('project_manager')")
    f.until("!!document.querySelector('.sx-manager')")
    f.run(260)
    f.still(600)
    head = page.locator(".sx-manager .hd").first
    b = head.bounding_box()
    x, y = b["x"] + 120, b["y"] + b["height"] / 2
    f.move(x, y)
    page.mouse.down()
    w = page.locator(".sx-manager").first.bounding_box()
    far = min(16, (1270 - w["x"] - w["width"]) / 10)
    for i in range(1, 11):                           # dragged away: it must leave from where it was put
        f.move(x + far * i, y + 10 * i)
        f.run(20)
    page.mouse.up()
    f.still(400)
    f.click(*f.over(page.locator(".sx-manager .hd button").last))
    f.until("!document.querySelector('.sx-manager:not(.leaving)')")
    f.run(220)
    f.still(800)
    return f


def film_marker(page, url):
    go(page, url, "extract")
    f = M.Film(page, {"x": 0, "y": 60, "width": 460, "height": 740})
    f.start()
    f.move(*f.over(item(page, "Extract")))
    f.still(600)
    for label in ("Images", "Network", "Extract"):
        f.click(*f.over(item(page, label)))
        f.until("((document.querySelector('nav.rail .item.on') || {}).textContent || '').length > 0 && "
                "[...document.querySelectorAll('nav.rail .item.on, nav.rail .item.has-child')].some((e) => e.textContent.includes('%s'))" % label)
        f.run(280)
        f.still(700)
    return f


def film_fold(page, url):
    go(page, url, "network", "remote")
    f = M.Film(page, {"x": 0, "y": 0, "width": 900, "height": 820}, 0.8)
    f.start()
    f.still(600)
    folded = page.evaluate("document.documentElement.classList.contains('w-rail')")   # so it starts in a narrow window
    for want in ("false", "true") if folded else ("true", "false"):
        # a double-click on the menu's edge folds it and brings it back
        page.locator("[aria-label='Menu size']").dispatch_event("dblclick")
        f.until("document.documentElement.classList.contains('w-rail') === " + want)
        f.run(300)
        f.still(900)
    return f


def film_theme(page, url):
    go(page, url, "extract")
    f = M.Film(page, WHOLE, 0.6)
    f.many = True
    f.start()
    f.still(600)
    start = os.environ.get("PAD_SHOT_THEME") or "dark"
    for theme in ("light" if start == "dark" else "dark", start):
        webui_shot.api(url, "ui.set_theme", theme)
        f.until("document.documentElement.classList.contains('light') === " + ("true" if theme == "light" else "false"))
        for _ in range(10):                          # the browser takes its two pictures in real time
            if page.evaluate("document.getAnimations().some((a) => (a.effect.pseudoElement || '').includes('view-transition'))"):
                break
            time.sleep(0.03)
        f.run(280)
        f.still(800)
    return f


def a_night():
    from tests.test_pad2340_league import L
    n = L.Night(random.Random(4), clock=lambda: 0.0)
    n.set_format("groups")
    n.set_rounds(4)
    n.add_players(["Alex", "Billie", "Casey", "Drew", "Emery", "Frankie", "Gray", "Harper"])
    n.add_machine("Godzilla")
    n.add_machine("Deadpool")
    n.start()
    return n


def standings(view, order):
    """The night's page with its players in this order: the next match's result came in."""
    out = copy.deepcopy(view)
    by = {r["name"]: r for r in out["standings"]}
    out["standings"] = [dict(by[name], place=i + 1, points=str(14 - 2 * i), wins=max(0, 3 - i), played=2)
                        for i, name in enumerate(order)]
    return out


FIRST = ["Alex", "Billie", "Casey", "Drew", "Emery", "Frankie", "Gray", "Harper"]
NEXT = ["Casey", "Alex", "Harper", "Billie", "Drew", "Gray", "Emery", "Frankie"]


def film_list(page, url):
    view = a_night().full_view()
    more = dict(on=True, link="", code=None, screens=0, why="")
    go(page, url, "network", "league")
    network(url, league=dict(standings(view, FIRST), **more))
    table = page.locator(".lg-table")
    table.scroll_into_view_if_needed()
    b = table.bounding_box()
    f = M.Film(page, {"x": b["x"] - 16, "y": b["y"] - 62, "width": min(620, 1280 - b["x"] + 16), "height": min(b["height"] + 72, 820 - b["y"] + 62)})
    f.start()
    f.still(800)
    for order in (NEXT, FIRST):
        network(url, league=dict(standings(view, order), **more))
        f.until("document.querySelector('.lg-table tbody td:nth-child(2)').textContent === '%s'" % order[0])
        f.run(280)
        f.still(900)
    return f


def film_tv(page, url):
    from tests.test_pad2340_league import LOCAL, LeagueHub, PP
    view = a_night().view()
    hub = LeagueHub(None)
    now = {"night": standings(view, FIRST)}
    hub.league_state = lambda: now["night"]
    hub.league_text = lambda: {"lang": "en", "words": {}}
    server = PP.PhoneServer(hub, port=0, bind="127.0.0.1", home=PP._Home(read=lambda: dict(LOCAL))).start()
    try:
        page.goto("http://127.0.0.1:%d/night" % server.port)
        page.wait_for_selector("#rows tr")
        f = M.Film(page, WHOLE, 0.6)
        f.start()
        f.still(800)
        for order in (NEXT, FIRST):
            now["night"] = standings(view, order)
            f.until("document.querySelector('#rows tr').textContent.includes('%s')" % order[0])
            f.run(740)
            f.still(900)
        return f
    finally:
        server.close()


FILMS = {"progress": film_progress, "window": film_window, "menu-marker": film_marker, "menu-fold": film_fold,
         "theme": film_theme, "list": film_list, "tv": film_tv}


def middle(film, at=4):
    """The frame early in the first move that shows one (the ends of a move are the same on old code)."""
    moves = [i for i, (_, _, moving) in enumerate(film.frames) if moving]
    run = [i for i in moves if i - moves[0] == moves.index(i)]
    return film.frames[run[min(at, len(run) - 1)]][0]


def between(film):
    """How many frames of the moves differ from the frame before, after the change itself showed."""
    n = 0
    for (a, _, was), (b, _, moving) in zip(film.frames, film.frames[1:]):
        if was and moving and a.size == b.size and a.tobytes() != b.tobytes():
            n += 1
    return n


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    names = sys.argv[3:] or list(FILMS)
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2471m-")
    proc, url = S.serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            for name in names:
                kw = {"reduced_motion": "reduce"} if STILL else {}
                page = S.open_page(p, url, "" if STILL else "1", **kw)
                page.set_default_timeout(8000)
                film = FILMS[name](page, url)
                print(name, "frames that move:", between(film), flush=True)
                film.save(os.path.join(out_dir, "%s_%s-motion.gif" % (prefix, name)), prefix == "after")
                middle(film, 2 if name == "progress" else 4).save(os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
                page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
