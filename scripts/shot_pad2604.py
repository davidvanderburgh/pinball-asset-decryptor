"""PAD-2604 proof shots: a weekly board on the Network tab's Mode boards card, and the weekly board's web page.

    python scripts/shot_pad2604.py <out-dir> <prefix>

A scratch project with three modes of their own challenge keeps a weekly board. Three made-up machines played it last week
and two this week. Run from code older than weekly boards, only the card is shot.
Writes <prefix>_network-weekly-board.png, <prefix>_network-weekly-setup.png and <prefix>_weekly-board-page.png.
"""

import datetime
import hashlib
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time

import shot_pad2273 as base

PORT = 8098
MODES = (("rush", "KAIJU RUSH"), ("ransom", "KING'S LAST RANSOM"), ("surge", "STORM SURGE"))
RUNS = ((-1, "Basement Pro", 1125000), (-1, "Shop Godzilla LE", 1450000), (-1, "Arcade Premium", 500000),
        (0, "Arcade Premium", 875000), (0, "Basement Pro", 640000))


def add_modes(project):
    sys.path.insert(0, base.REPO)
    from pinball_decryptor.plugins.stern import mode_project as MP
    _card, prof = MP.project_profile(project, probe=True)
    for slug, name in MODES:
        MP.save(project, slug, MP.ModeSpec(name=name, title=prof.key, start_shot="Right scoop", start_count=1, seconds=25,
                                           scoring_shots=["Mecha exit top"], award=250000, screen=False, lights=False,
                                           countdown=False, challenge=MP.CHALLENGE_NEW))


def page_server(path, b, invites, folder):
    """A real board server whose clock starts a week back for last week's runs."""
    from pinball_decryptor import mode_board_server as S
    from pinball_decryptor.core import weekly as W
    late = [0]
    boards = S.Boards([path], os.path.join(folder, "state.json"), lambda: time.time() + late[0])
    now = W.week_at(time.time())
    for i, (back, who, points) in enumerate(RUNS):
        late[0] = back * 7 * 86400
        inv = next(v for v in invites if v["machine"] == who)
        turn = b["weekly"]["modes"][(now + back - b["weekly"]["from"]) % len(b["weekly"]["modes"])]
        body = json.dumps({"source": S.SOURCE, "v": 1, "board": b["id"], "machine": who, "rules": turn["rules"][0],
                           "week": now + back, "mode": turn["mode"], "game": "Godzilla", "port": "godzilla", "game_number": i + 1,
                           "game_type": "standard", "time": int(time.time() + late[0]),
                           "run": hashlib.md5(bytes([i])).hexdigest(), "scores": [90000000],
                           "results": [{"player": 1, "points": points, "won": True, "seconds": 25}]}).encode()
        print("post", who, boards.take(body, S.sign(inv["key"], body)), flush=True)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), S.make_handler(boards, lambda n: None))
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="weekly-", dir=os.environ.get("PAD_SHOT_TMP"))
    has = os.path.exists(os.path.join(base.REPO, "pinball_decryptor", "core", "weekly.py"))
    base.make_settings(scratch)
    project = os.path.join(scratch, "Godzilla")
    add_modes(project)
    proc, url = base.serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1240, "height": 1500})
            page.add_init_script("localStorage.setItem('%s', '1')" % base.HINT)
            api = base.webui_shot.api
            api(url, "ui.pick_manufacturer", "stern")
            base.open_page(url, "feed")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            card = page.locator(".goto-mode-boards")
            card.wait_for(timeout=30000)
            time.sleep(2)

            def shot(name):
                time.sleep(1)
                page.mouse.move(2, 2)
                card.scroll_into_view_if_needed()
                time.sleep(1)
                card.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (prefix, name)))

            page.get_by_text("Keep a board for others to join").click()
            page.get_by_placeholder("http://").first.fill("http://192.168.1.60:8091/")
            if has:
                page.get_by_text("A different mode each week").click()
                page.get_by_placeholder("Friday league").fill("Friday league")
                for _ in MODES:
                    page.locator(".net-page").get_by_role("button", name="Add", exact=True).click()
            shot("network-weekly-setup")
            if has:
                from pinball_decryptor.plugins import mode_boards as MB
                from pinball_decryptor.plugins.stern import mode_boards as SB
                b = MB.new_weekly_board("Friday league", SB.modes(project), "http://192.168.1.60:8091/",
                                        datetime.date.today() - datetime.timedelta(days=7))
                raw = [MB.invite(b, n) for n in ("Shop Godzilla LE", "Basement Pro", "Arcade Premium")]
                invites = [MB.check_invite(v) for v in raw]
                path, mine = os.path.join(scratch, "Friday league board.json"), os.path.join(scratch, "invite.json")
                MB.save_board(path, b)
                MB.write_invite(mine, raw[0])
                print("join", api(url, "network.boards_join", mine), "open", api(url, "network.boards_open", path))
                time.sleep(1)
                shot("network-weekly-board")
                page_server(path, b, invites, scratch)
                board = browser.new_page(viewport={"width": 900, "height": 640})
                board.goto("http://127.0.0.1:%d/" % PORT)
                board.screenshot(path=os.path.join(out_dir, prefix + "_weekly-board-page.png"))
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
