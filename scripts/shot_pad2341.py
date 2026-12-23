"""PAD-2341 proof shots: the Machine care page's Game history and the Play statistics page of a machine.

    python scripts/shot_pad2341.py <out-dir> <prefix> <history-folder> [light] [phone] [measure]

<history-folder> holds recorded games (<unix>-<nnn>.rec); they are copied into a scratch config folder as the history of
a made-up machine, so no real machine's games are touched. Writes <prefix>_network_history.png and, where the code has
the page, <prefix>_play_stats.png and <prefix>_play_stats_rest.png. "measure" prints how long the page takes to show
its counts, first with nothing kept and then again.
"""

import glob
import json
import os
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

AT = "192.0.2.77"           # an address set aside for examples: no machine answers there
CARD = os.environ.get("PAD_SHOT_CARD") or "D:/Pinball/images/Stern/spike2/jurassic_park_le-1_16_0.Release.8G.sdcard.raw"
HINT = "pad.hint.mymachines"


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
    for p in glob.glob(os.path.join(games, "[0-9]*-[0-9]*.*")):
        shutil.copy2(p, store)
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
            button = page.get_by_role("button", name="Play statistics")
            if button.count():
                for turn in ("cold", "warm") if "measure" in flags else ("open",):
                    t0 = time.time()
                    button.first.click()
                    page.wait_for_selector(".ps-sheet .ps-shots", timeout=20000)
                    print("%s: %.2f s to the first counts" % (turn, time.time() - t0), flush=True)
                    page.wait_for_function("!document.querySelector('.ps-sheet .mh-state').textContent", timeout=20000)
                    print("%s: %.2f s to all of them" % (turn, time.time() - t0), flush=True)
                    if turn == "cold":
                        page.keyboard.press("Escape")
                        page.wait_for_selector(".ps-sheet", state="detached")
                time.sleep(1.5)
                page.screenshot(path=name("play_stats"))
                page.evaluate("""() => { for (const e of document.querySelectorAll('.mh-wrap'))
                                       if (e.scrollHeight > e.clientHeight + 40 &&
                                           /auto|scroll/.test(getComputedStyle(e).overflowY)) e.scrollTop = 1e6 }""")
                time.sleep(.4)
                page.screenshot(path=name("play_stats_rest"))
                page.locator(".ps-card").last.screenshot(path=name("ball_map"))
            print("page errors:", errors)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
