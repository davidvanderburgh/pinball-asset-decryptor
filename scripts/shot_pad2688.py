"""PAD-2688 screenshots: light by light patterns on a JJP, a Spooky, a Barrels of Fun and a Pinball Brothers game.

    python scripts/shot_pad2688.py <repo> <out dir> before|after <gnr|elton|spooky|bof|pb>

Serves the app from <repo> on scratch settings, a scratch project (one made-up tune) and a scratch mode folder. Shoots a
show's step (before: no way to its single lights), then turns the step into frames, colors a few lights and shoots the
editor; for gnr it also records the editor playing. Nothing is written to a card. The games' updates are read in place."""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2637 import _tune  # noqa: E402
from shot_pad2639 import BOF_SONG, GAMES, IMAGES  # noqa: E402
from shot_pad2683 import _drag, _gif  # noqa: E402

G = {"gnr": ("jjp", r"JJP\GunsNRoses-v03.03.iso",
             "sound/music/SongSelect/BG_GnR_SongSelection_2ndHalf_ParadiseCity_Section_DrumBass_LOOP.wav"),
     "elton": ("jjp", r"JJP\EltonJohn-v02.03.iso", "sound/music/BG_Song.wav"),
     "spooky": ("spooky",) + GAMES["spooky"], "bof": ("bof",) + GAMES["bof"], "pb": ("pb",) + GAMES["pb"]}


def _frames(page, shot, game):
    do = lambda name: page.locator(".xl-fr button", has_text=name).first.click()   # noqa: E731
    page.locator(".xl-edit button", has_text="Turn into frames").click()
    page.wait_for_selector(".xl-fr-lines canvas", timeout=60000)
    page.set_viewport_size({"width": 1600, "height": 1180})             # the whole editor in one picture
    time.sleep(2)
    page.screenshot(path=shot("scratch_open_%s.png" % game))
    _drag(page, ".xl-fr-lines", 0.25, 0.08, 0.6, 0.25)                 # a few lights, over a part of the time
    page.locator(".xl-fr .xl-swatch").nth(11).click()
    do("Set color")
    _drag(page, ".xl-fr-lines", 0.35, 0.80, 0.7, 0.95)
    page.locator(".xl-fr .xl-swatch").nth(6).click()
    do("Set color")
    time.sleep(0.5)
    page.screenshot(path=shot("after_lights-frames_%s.png" % game))
    do("Save")
    time.sleep(1.5)
    if game == "gnr":
        do("Play")
        _gif(page, ".xl-fr-cols", shot("after_lights-frames-motion.gif"))
        page.locator(".xl-fr button").filter(has_text="Play").or_(page.locator(".xl-fr button").filter(has_text="Pause")).first.click()
    do("Close")
    page.set_viewport_size({"width": 1600, "height": 1000})
    time.sleep(1)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, when, game = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
    mk, card, rel = G[game]
    base = r"C:\tmp\PAD-2688"
    os.makedirs(base, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    project, card = os.path.join(scratch, game), os.path.join(IMAGES, card)
    song = os.path.join(project, *rel.split("/"))
    os.makedirs(os.path.dirname(song))
    _tune(song, 40, 262)
    if mk == "bof":
        side = os.path.join(project, "pck", *(BOF_SONG + ".import").split("/"))
        os.makedirs(os.path.dirname(side))
        with open(side, "w", encoding="utf-8") as f:
            f.write('[remap]\nimporter="wav"\n\n[deps]\nsource_file="res://%s"\n' % BOF_SONG)
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    write_extract_source(project, card)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mk, "manufacturers": {mk: {
            "extract_input": card, "extract_output": project, "write_assets": project}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_%s_MODES_DIR" % mk.upper(): os.path.join(scratch, "modes")}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
                                        extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    shot = lambda n: os.path.join(out, n)                           # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            api("ui.pick_manufacturer", mk)
            time.sleep(1)
            api("ui.select_tab", "lights")
            x, end = {}, time.time() + 60
            while time.time() < end and not (x.get("why") or (x.get("lights") and x.get("songs"))):
                time.sleep(1)
                x = webui_shot.state(url).get("lights") or {}
            stem = os.path.splitext(os.path.basename(BOF_SONG if mk == "bof" else rel))[0]
            own = next((str(s.get("id", s.get("slot"))) for s in x.get("songs") or []
                        if stem == str(s.get("label") or s.get("name"))), None)
            print(game, "lights", len(x.get("lights") or []), "why", x.get("why"), "song", own,
                  "rows", [(r["label"], len(r["idx"])) for r in x.get("rows") or []], flush=True)
            api("lights.new_show", "rainbow", own)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            page.locator(".xl-tl-row .xl-bar").first.click()
            time.sleep(1)
            page.set_viewport_size({"width": 1600, "height": 1180})
            time.sleep(0.7)
            page.screenshot(path=shot("%s_lights-step_%s.png" % (when, game)))
            if game == "gnr":
                page.locator("button", has_text="New show").first.click()
                time.sleep(0.8)
                page.screenshot(path=shot("%s_lights-new-show_%s.png" % (when, game)))
                page.keyboard.press("Escape")
                time.sleep(0.5)
            if when == "after":
                _frames(page, shot, game)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
