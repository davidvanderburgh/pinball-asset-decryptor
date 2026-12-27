r"""PAD-2484 proof: Emulate on a Showcase game, on every platform with an emulator.

    python scripts/shot_pad2484_emulate.py <out_dir> <before|after> <images folder>

Fills a scratch shelf with one made-up game per platform, each on a real image (only read), and presses Emulate
on every one in the running page.  Prints the tab that opened and the file in its field.
"""

import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = os.path.dirname(HERE)
sys.path[:0] = [TREE, HERE]
import webui_shot  # noqa: E402
from shot_pad2287_games import picture  # noqa: E402
from pinball_decryptor.core import custom_games as CG  # noqa: E402

#: title, maker, era, base, image, the tab to land on, its field
GAMES = [
    ("Night Shift", "stern", "spike2", "Metallica", "Stern/spike2/metallica_spike-1_05_0_spike2.Release.32G.sdcard.raw",
     "emulate", "card"),
    ("Wasteland Radio", "stern", "spike3", "Fallout LE",
     "Stern/spike3/fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw", "emulate", "card"),
    ("Soup Season", "stern", "spike1", "Can Crusher", "Stern/spike1/can_crusher-1_01_0.iso", "emulate_spike1", "card"),
    ("Gold Rush Remix", "jjp", "", "Dialed In", "JJP/DialedIn-v02.02.iso", "emulate_jjp", "iso"),
    ("Midnight Van", "spooky", "", "Scooby-Doo", "Spooky/v2025.12.01.09.scooby", "emulate_spooky", "file"),
    ("Jungle Heat", "pb", "", "Predator", "Pinball Brothers/pbpp_predator_game_1_0.upd", "emulate_pb", "file"),
    ("Goblin Disco", "bof", "", "Labyrinth", "BoF/lab.fun", "emulate_bof", "fun"),
    ("Deep Water", "ap", "", "Oktoberfest", "AP/okto-gamecode_22.09.19.pkg", "emulate_ap", "pkg"),
    ("Tea at Three", "dp", "", "Alice in Wonderland", "Dutch Pinball/AAIW_1.05_full_image.img", "emulate_dp", "img"),
    ("Saucer Season", "cgc", "", "Attack from Mars", "CGC/AttackFromMars100Installer.img", "emulate_cgc", "file"),
    # no emulator runs it: no button
    ("Encore", "spooky", "", "Total Nuclear Annihilation", "Spooky/tna-gamecode.pkg", "", ""),
]


def main():
    out, when, images = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    scratch = os.path.join(out, "_scratch_" + when)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    shelf = CG.Shelf(os.path.join(scratch, "cfg", "pinball_decryptor", "custom_games"))
    for n, (title, maker, era, base, image, _ns, _f) in reversed(list(enumerate(GAMES))):
        path = os.path.normpath(os.path.join(images, image))
        assert os.path.isfile(path), path
        col = ((90, 70, 190), (60, 150, 170), (180, 90, 60), (70, 140, 80))[n % 4]
        with open(picture(os.path.join(scratch, "p%d.png" % n), col, (255, 190, 90), n), "rb") as f:
            pic = CG.make_picture(f.read())
        shelf.put(CG.clean({"id": "example-%02d-00000000" % n, "title": title, "creator": "Example Creator",
                            "version": "1.0", "about": "Made up for this picture.", "maker": maker, "era": era,
                            "base": base, "page": ""}), pic, image=path)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False,
                   "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_UI_NO_UPDATE_CHECK": "1", "PAD_LIBRARY_URL": "http://127.0.0.1:9/index.json"}
    bad = 0
    try:
        url = webui_shot.start_server(settings, scratch, extra_env=env)[1]
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            page = b.new_page(viewport={"width": 1300, "height": 860})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.set_default_timeout(8000)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)

            def shot(name):
                page.mouse.move(2, 500)
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (when, name)))

            def open_game(title):
                page.click(".sx-cg-open")
                page.wait_for_selector(".cg .cg-tile")
                page.locator(".cg-tile", has_text=title).first.click()
                page.wait_for_selector(".cg-hero >> text=%s" % title)
                time.sleep(.3)

            for title, maker, era, _b, image, ns, field in GAMES:
                open_game(title)
                btn = page.locator(".cg-acts .btn", has_text="Emulate")
                there = btn.count() > 0
                if title == "Goblin Disco":
                    shot("showcase_game")
                if not there:
                    ok = not ns
                    print("%-4s %-7s %-7s no Emulate button" % ("ok" if ok else "BAD", maker, era))
                    page.keyboard.press("Escape")
                    page.evaluate("0")
                    webui_shot.api(url, "shellx.games_close")
                    bad += not ok
                    continue
                btn.first.click()
                want, st = os.path.normpath(os.path.join(images, image)), {}
                for _ in range(100):
                    st = webui_shot.state(url) or {}
                    if st.get("shell", {}).get("tab") == ns and st.get(ns, {}).get(field) == want:
                        break
                    time.sleep(.1)
                tab, got = st.get("shell", {}).get("tab"), st.get(ns, {}).get(field) if ns else None
                ok = tab == ns and got == want
                bad += not ok
                print("%-4s %-7s %-7s tab=%s %s=%s" % ("ok" if ok else "BAD", maker, era, tab, field, got))
                if title in ("Goblin Disco", "Wasteland Radio"):
                    time.sleep(3)
                    shot("emulate_" + ("bof" if maker == "bof" else "spike3"))
            b.close()
    finally:
        webui_shot.stop_all()
    print("%d wrong" % bad)
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
