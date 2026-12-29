"""PAD-2639 screenshots: a light show for each added song, on a JJP, a Spooky, a BoF and a Pinball Brothers game.

    python scripts/shot_pad2639.py <repo> <out dir> before|after [--only jjp,spooky,bof,pb]

Serves the app from <repo> on scratch settings, a scratch project (made-up tunes, one song with a Music Mode 2 file and
another that plays in turn) and a scratch mode folder per game, and shoots <when>_lights-songs_<maker>.png with the song
picker open. Nothing is written to a card. PAD_IMAGES: the folder of the makers' stock updates (read in place).
"""
import hashlib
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

IMAGES = os.environ.get("PAD_IMAGES", r"E:\D-drive backup 2026-12-23\Pinball\images")
BOF_SONG = "assets/sounds/music/Palms_of_Arrakis_5.22.25a.wav"
GAMES = {"jjp": (r"JJP\Godfather-v02.03.iso", "sound/music/BG_MainGameplay_ShooterGroove.wav"),
         "spooky": (r"Spooky\v2026.09.15.11.beetlejuice", "Audio/Music/music_ball_1_intro_loop.wav"),
         "bof": (r"BoF\dune.fun", "pck/_EDITABLE ASSETS/Palms_of_Arrakis_5.22.25a-%s.wav" % hashlib.md5(
             ("res://" + BOF_SONG).encode()).hexdigest()[:6]),
         "pb": (r"Pinball Brothers\pbpp_predator_game_1_0_1.upd", "audio/OOM/Raven_OOM_SL_General_MU_New_Loop.wav")}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, when = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else list(GAMES)
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2639-shot-")
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    makers = {}
    sys.path.insert(0, repo)
    from pinball_decryptor.core.extract_source import write_extract_source
    music = os.path.join(scratch, "My music")
    os.makedirs(music)
    added = [os.path.join(music, n + ".wav") for n in ("Night Drive", "Saturday Night")]
    for path, hz in zip(added, (220, 330)):
        _tune(path, 58, hz)
    for mk in only:
        card, rel = os.path.join(IMAGES, GAMES[mk][0]), GAMES[mk][1]
        project = os.path.join(scratch, mk)
        song = os.path.join(project, *rel.split("/"))
        os.makedirs(os.path.dirname(song))
        _tune(song, 64, 262)
        if mk == "bof":                                 # how the project says where the game keeps it
            side = os.path.join(project, "pck", *(BOF_SONG + ".import").split("/"))
            os.makedirs(os.path.dirname(side))
            with open(side, "w", encoding="utf-8") as f:
                f.write('[remap]\nimporter="wav"\n\n[deps]\nsource_file="res://%s"\n' % BOF_SONG)
        write_extract_source(project, card)
        with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
            json.dump({"sound_modes": {"names": ["The original", "Road trip"], "count": 2, "random": [],
                                       "slots": {rel: {"2": added[0]}}, "turns": {rel: [added[1]]}}}, f)
        makers[mk] = {"extract_input": card, "extract_output": project, "write_assets": project}
        env["PAD_%s_MODES_DIR" % mk.upper()] = os.path.join(scratch, mk + "_modes")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": only[0], "manufacturers": makers}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1600, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            for mk in only:
                api("ui.pick_manufacturer", mk)
                time.sleep(1)
                api("ui.select_tab", "lights")
                x, end = {}, time.time() + 60
                while time.time() < end:
                    x = webui_shot.state(url).get("lights") or {}
                    stem = os.path.splitext(os.path.basename(BOF_SONG if mk == "bof" else GAMES[mk][1]))[0]
                    names = [str(s.get("label") or s.get("name")) for s in x.get("songs") or []]
                    if x.get("why") or (x.get("lights") and any(n.startswith(stem + " - ") for n in names)):
                        break
                    if when == "before" and x.get("lights") and stem in names and time.time() > end - 45:
                        break
                    time.sleep(1)
                songs = x.get("songs") or []
                print(mk, "lights", len(x.get("lights") or []), "why", x.get("why"), "songs",
                      [s.get("label") or s.get("name") for s in songs][:5], [s.get("id") for s in songs][:3], flush=True)
                for s in songs:
                    s.setdefault("id", str(s.get("slot")))          # before the ticket: a song is its slot alone
                own = next((s["id"] for s in songs if stem == str(s.get("label") or s.get("name"))), None)
                print("  own show:", api("lights.new_show", "rainbow", own), flush=True)
                for s in songs:
                    if "|" in str(s["id"]):
                        print("  its show:", api("lights.new_show", "fire", s["id"]), flush=True)
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(3)
                for b in page.get_by_role("button", name="Got it").all():
                    b.click()
                page.locator(".xl-edit .field.pick").first.click(timeout=8000)
                time.sleep(1)
                page.keyboard.type(stem)                    # some makers' lists are long
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "%s_lights-songs_%s.png" % (when, mk)))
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
