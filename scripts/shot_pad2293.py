"""PAD-2293 proof shots: the Mode boards card on the Network tab, and the board's own web page.

    python scripts/shot_pad2293.py <out-dir> <prefix>

A scratch project with one custom mode joins a board, and keeps one of its own. Three made-up machines post signed games
to a real board server for the page. Run from code older than boards, only the Score feed page is shot.
Writes <prefix>_network-mode-boards.png and <prefix>_board-page.png.
"""

import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import shot_pad2273 as base

PORT = 8097
RUNS = (("Shop Godzilla LE", 1, 1450000, True, 24), ("Basement Pro", 2, 1125000, True, 31), ("Arcade Premium", 1, 500000, False, 40))


def add_mode(project):
    sys.path.insert(0, base.REPO)
    from pinball_decryptor.plugins.stern import mode_project as MP
    _card, prof = MP.project_profile(project, probe=True)
    MP.save(project, "rush", MP.ModeSpec(name="KAIJU RUSH", title=prof.key, start_shot="Right scoop", start_count=1,
                                         seconds=25, scoring_shots=["Mecha exit top", "Mecha exit bottom"],
                                         award=250000, screen=False, lights=False, countdown=False))


def keep_board(project, folder):
    """The board file and an invite for each machine, as the card's own buttons make them."""
    from pinball_decryptor.plugins import mode_boards as MB
    from pinball_decryptor.plugins.stern import mode_boards as SB
    b = MB.new_board(SB.modes(project)[0], "http://192.168.1.60:8091/")
    invites = [MB.invite(b, r[0]) for r in RUNS]
    path = os.path.join(folder, "KAIJU RUSH board.json")
    MB.save_board(path, b)
    return path, b, invites


def post(b, inv, i, run):
    e = {k: inv[k] for k in ("key", "machine")}
    body = json.dumps({"source": "PAD mode board", "v": 1, "board": b["id"], "machine": e["machine"], "rules": b["rules"][0],
                       "mode": b["mode"], "game": "Godzilla", "port": "godzilla", "game_number": i + 1,
                       "game_type": "standard", "time": int(time.time()), "run": hashlib.md5(bytes([i])).hexdigest(),
                       "scores": [90000000] * run[1], "results": [
                           {"player": run[1], "points": run[2], "won": run[3], "seconds": run[4]}]}).encode()
    sign = hmac.new(bytes.fromhex(e["key"]), body, hashlib.sha256).hexdigest()
    req = urllib.request.Request("http://127.0.0.1:%d/" % PORT, body, {"X-PAD-Sign": sign})
    print("post", e["machine"], urllib.request.urlopen(req, timeout=10).status, flush=True)


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="boards-", dir=os.environ.get("PAD_SHOT_TMP"))
    has = os.path.exists(os.path.join(base.REPO, "pinball_decryptor", "mode_board_server.py"))
    server = None
    base.make_settings(scratch)
    project = os.path.join(scratch, "Godzilla")
    add_mode(project)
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
            page.wait_for_selector(".net-page", timeout=30000)
            time.sleep(3)
            if has:
                path, b, invites = keep_board(project, scratch)
                mine = os.path.join(scratch, "invite.json")
                from pinball_decryptor.plugins import mode_boards as MB
                MB.write_invite(mine, invites[0])
                print("join", api(url, "network.boards_join", mine), "open", api(url, "network.boards_open", path))
                page.wait_for_selector(".goto-mode-boards", timeout=20000)
                time.sleep(1)
                if not page.get_by_text("Save an invite").count():
                    page.get_by_text("Keep a board for others to join").click()
                time.sleep(1)
                page.locator(".goto-mode-boards").scroll_into_view_if_needed()
            time.sleep(1)
            page.screenshot(path=os.path.join(out_dir, prefix + "_network-mode-boards.png"))
            if has:
                server = subprocess.Popen([sys.executable, "-m", "pinball_decryptor.mode_board_server", "--board", path,
                                           "--port", str(PORT), "--host", "127.0.0.1", "--state",
                                           os.path.join(scratch, "state.json")], cwd=base.REPO)
                time.sleep(3)
                for i, (inv, run) in enumerate(zip(invites, RUNS)):
                    post(b, inv, i, run)
                board = browser.new_page(viewport={"width": 900, "height": 520})
                board.goto("http://127.0.0.1:%d/" % PORT)
                board.screenshot(path=os.path.join(out_dir, prefix + "_board-page.png"))
            browser.close()
    finally:
        for x in (server, proc):
            if x:
                x.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
