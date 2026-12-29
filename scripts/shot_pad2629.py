"""PAD-2629 proof shots: a challenge of the week on the Network tab's Mode boards card, for a JJP and a Spooky game.

    python scripts/shot_pad2629.py <out-dir> <prefix> [jjp|spooky]        (one maker each, side by side, is quicker)

The cards are empty files with a real card's name, and the modes three small files in a scratch settings folder. The form
for a board with a different mode each week is filled in, then a weekly board is joined and opened. Code older than
PAD-2629 has no such form for these makers and says so under the card when the invite is opened.
Writes <prefix>_boards-week-<jjp|spooky>-form.png and <prefix>_boards-week-<jjp|spooky>.png.
"""

import datetime
import json
import os
import shutil
import sys
import tempfile
import time

import shot_pad2273 as base

GAMES = (("jjp", "Godfather-v02.03.iso", "Godfather-v02.03", ("DOUBLE CROSS", "THE HEIST", "FAMILY BUSINESS")),
         ("spooky", "2026.07.15.ed", "evil_dead-2026.07.15", ("CABIN FEVER", "BOOMSTICK", "DEAD BY DAWN")))
URL = "http://192.168.1.60:8091/"


def add_modes(folder, names):
    os.makedirs(folder, exist_ok=True)
    for i, n in enumerate(names):
        with open(os.path.join(folder, "mode%d.mode" % i), "w", encoding="utf-8", newline="\n") as f:
            f.write("name = %s\nstart = button\nseconds = %d\naward = 250000\n" % (n, 20 + i))


def shoot(maker, card, label, names, out_dir, prefix):
    scratch = tempfile.mkdtemp(prefix="pad2629-", dir=os.environ.get("PAD_SHOT_TMP"))
    root = os.path.join(scratch, "cfg", "pinball_decryptor", maker + "_modes")
    os.environ["PAD_%s_MODES_DIR" % maker.upper()] = root
    add_modes(os.path.join(root, label), names)
    image, out = os.path.join(scratch, card), os.path.join(scratch, "project")
    open(image, "wb").close()
    os.makedirs(out)
    inner = base.make_settings(scratch)
    with open(inner, encoding="utf-8") as f:
        s = json.load(f)
    s["manufacturers"][maker] = {"extract_input": image, "extract_output": out, "write_assets": out, "write_upd": image}
    with open(inner, "w", encoding="utf-8") as f:
        json.dump(s, f)
    base.make_settings = lambda _scratch: inner
    proc, url = base.serve(scratch)
    api = base.webui_shot.api
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1240, "height": 1500})
            page.add_init_script("localStorage.setItem('%s', '1')" % base.HINT)
            api(url, "ui.pick_manufacturer", maker)
            base.open_page(url, "feed")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            card_el = page.locator(".goto-mode-boards")
            card_el.wait_for(timeout=30000)
            time.sleep(2)

            def shot(name):
                page.mouse.move(2, 2)
                card_el.scroll_into_view_if_needed()
                time.sleep(1)
                card_el.screenshot(path=os.path.join(out_dir, "%s_boards-week-%s%s.png" % (prefix, maker, name)))
                print("shot", maker, name, flush=True)

            page.get_by_text("Keep a board for others to join").click()
            page.get_by_placeholder("http://").first.fill(URL)
            weekly = page.get_by_text("A different mode each week")
            if weekly.count():
                weekly.click()
                page.get_by_placeholder("Friday league").fill("Friday league")
                for _ in names:
                    page.locator(".net-page").get_by_role("button", name="Add", exact=True).click()
            shot("-form")
            sys.path.insert(0, base.REPO)
            from pinball_decryptor.plugins import mode_boards as MB
            from pinball_decryptor.plugins.mode_feed import ModeFolderFeed
            import importlib
            cm = importlib.import_module("pinball_decryptor.plugins.%s.custom_modes" % maker)
            rows = ModeFolderFeed(lambda: cm, None).boards_modes(label)
            b = MB.new_weekly_board("Friday league", rows, URL, datetime.date.today() - datetime.timedelta(days=7))
            raw = [MB.invite(b, n) for n in ("Shop machine", "Basement", "Arcade")]
            mine, path = os.path.join(scratch, "invite.json"), os.path.join(scratch, "Friday league board.json")
            MB.save_board(path, b)
            MB.write_invite(mine, raw[0])
            print("open", api(url, "network.boards_open", path), "join", api(url, "network.boards_join", mine))
            time.sleep(1)
            shot("")
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    first = base.make_settings
    for g in GAMES:
        if sys.argv[3:] and g[0] not in sys.argv[3:]:
            continue
        base.make_settings = first
        shoot(*g, out_dir, prefix)


if __name__ == "__main__":
    main()
