"""PAD-2341 proof shots: the Machine care page's Game history and the Play statistics tab of a machine.

    python scripts/shot_pad2341.py <out-dir> <prefix> <history-folder> [light] [phone] [names]

<history-folder> holds recorded games (<unix>-<nnn>.rec); they are copied into a scratch config folder as the history of
a made-up machine, so no real machine's games are touched. "names" adds made-up players to the copies, in the records a
machine writes: one signed in to Insider Connected, the others' high score initials. Writes
<prefix>_network_history.png and, where the code has the tab, <prefix>_play_stats.png (the top), _players.png (one
player picked), _rest.png (the bottom) and _ball_map.png.
"""

import glob
import json
import os
import shutil
import site
import struct
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "scripts"), REPO]
import webui_shot  # noqa: E402

AT = "192.0.2.77"           # an address set aside for examples: no machine answers there
CARD = os.environ.get("PAD_SHOT_CARD") or "D:/Pinball/images/Stern/spike2/jurassic_park_le-1_16_0.Release.8G.sdcard.raw"
HINT = "pad.hint.mymachines"


LOGIN = "0123456789abcdef0123456789abcdef"
REC = struct.Struct("<IBBHII")


def with_names(blob, turn):
    """Recording *blob* with player marks added: player 1 signs in at the start of three games in four, and the others
    put their initials in after the game."""
    from pinball_decryptor.core import flight_record as fr
    out, up = bytearray(), set()

    def mark(ms, player, how, name):
        raw = name.encode() + b"\0"
        for i in range(0, len(raw), 8):
            out.extend(REC.pack(ms, fr.TEXT, ord("P"), i // 8, *struct.unpack("<II", raw[i:i + 8].ljust(8, b"\0"))))
        out.extend(REC.pack(ms, fr.MARK, fr.MARK_PLAYER, player, how, 0))
    for i in range(0, len(blob) - 15, 16):
        ms, kind, node, _rid, a, _b = REC.unpack_from(blob, i)
        out.extend(blob[i:i + 16])
        if kind == fr.MARK and node == fr.MARK_BALL_END:
            up.add(a)
        if kind == fr.MARK and node == fr.MARK_GAME_START:
            up = set()
            if turn % 4 != 3:
                mark(ms, 1, fr.PLAYER_LOGIN, LOGIN)
        if kind == fr.MARK and node == fr.MARK_GAME_OVER:
            for p in sorted(up):
                if p == 1:
                    if turn % 4 != 1:
                        mark(ms, 1, fr.PLAYER_INITIALS, "DAV" if turn % 4 != 3 else "MIA")
                elif p <= 4:
                    mark(ms, p, fr.PLAYER_INITIALS, ("MIA", "BOB", "ZOE")[(turn + p) % 3])
    return bytes(out)


def main():
    out_dir, prefix, games = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    flags = sys.argv[4:]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2341-")
    project = os.path.join(scratch, "Jurassic Park")
    os.makedirs(project)
    settings = os.path.join(scratch, "settings_in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False,
                   "theme": "light" if "light" in flags else "dark", "manufacturers": {
                       "stern": {"extract_input": CARD, "extract_output": project, "write_assets": project,
                                 "write_upd": CARD}}}, f)
    store = os.path.join(scratch, "cfg", "pinball_decryptor", "machine_history", "at-" + AT)
    os.makedirs(store)
    for turn, p in enumerate(sorted(glob.glob(os.path.join(games, "[0-9]*-[0-9]*.*")))):
        with open(p, "rb") as f:
            blob = f.read()
        with open(os.path.join(store, os.path.basename(p)), "wb") as f:
            f.write(with_names(blob, turn) if "names" in flags else blob)
    tables = os.path.join(games, "machine_names")          # pictures and names the emulator left
    if os.path.isdir(tables):
        shutil.copytree(tables, os.path.join(scratch, "cfg", "pinball_decryptor", "machine_names"))
    proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api, name = webui_shot.api, lambda n: os.path.join(out_dir, "%s_%s.png" % (prefix, n))
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            size = {"width": 420, "height": 860} if "phone" in flags else {"width": 1440, "height": 1000}
            page = browser.new_page(viewport=size)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            api(url, "ui.pick_manufacturer", "stern")
            api(url, "network.open_sub", "care")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".net-page", timeout=30000)
            api(url, "network.set_address", AT)
            time.sleep(1.5)
            title = page.locator(".lbl", has_text="Game history").first
            title.scroll_into_view_if_needed()
            page.get_by_role("button", name="Collect now").first.scroll_into_view_if_needed()
            time.sleep(.5)
            page.screenshot(path=name("network_history"))
            button = page.locator(".net-page").get_by_role("button", name="Play statistics")
            if button.count():
                button.first.click()
                page.wait_for_selector(".ps-page .ps-shots", timeout=40000)
                deadline = time.time() + 40
                while (webui_shot.state(url).get("playstats") or {}).get("busy") and time.time() < deadline:
                    time.sleep(.3)
                time.sleep(1.5)
                page.screenshot(path=name("play_stats"))
                more = page.locator("button.ps-who")
                if more.count():
                    more.first.click()
                    time.sleep(2)
                    page.screenshot(path=name("players"))
                page.evaluate("""() => { for (const e of document.querySelectorAll('*'))
                                       if (e.scrollHeight > e.clientHeight + 40 &&
                                           /auto|scroll/.test(getComputedStyle(e).overflowY)) e.scrollTop = 1e6 }""")
                time.sleep(.4)
                page.screenshot(path=name("rest"))
                page.locator(".ps-pf").last.screenshot(path=name("ball_map"))
                page.locator(".ps-seats").scroll_into_view_if_needed()
                time.sleep(.4)
                page.screenshot(path=name("who_played"))
                page.locator(".ps-seats button.ps-who").first.click()
                time.sleep(3)
                page.screenshot(path=name("timeline"))
            print("page errors:", errors)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
