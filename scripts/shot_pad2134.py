"""PAD-2134 screenshots: the Audio tab's right-click menu on a sound, Jersey Jack, Pinball Brothers and Spooky.

    python scripts/shot_pad2134.py <repo> <out dir> [--prefix before|after] [--only jjp|pb|spooky]

Serves the app from <repo> on scratch settings, one maker at a time, with a scratch project of a few test tones at the
game's own paths (made here; nothing of the maker's is copied). Right-clicks the song's row and, when the menu has it,
opens Music modes. Shoots <prefix>_audio_<mfr>.png. Nothing is written to a card.
"""
import json
import math
import os
import re
import site
import struct
import sys
import tempfile
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

MAKERS = [
    # sound names from the titles' port reports, so the tab can tell the game (Wonka, ABBA, Scooby-Doo)
    ("jjp", ["sound/BG_wonka_GameOver_189_BPM.wav", "sound/BG_wonka_OompaHurryup.wav",
             "sound/BG_wonka_EasterEgg_212BPM.wav", "sound/BG_wonka_2x_wonkabars_149_BPM.wav"],
     "BG_wonka_GameOver_189_BPM", {}),
    ("pb", ["opt/game/media/Sounds/ABBA_DancingQueen_FM_MU_Loop.wav", "opt/game/media/Sounds/ABBA_Chiquitita_FM_MU_Loop.wav",
            "opt/game/media/Sounds/ABBA_Chiquitita_30fps_MU_Loop.wav", "opt/game/media/Sounds/ABBA_DancingQueen_30fps_MU_Loop.wav"],
     "ABBA_DancingQueen_FM_MU_Loop", {}),
    ("spooky", ["sound/music/main_theme.wav", "sound/voice/jackpot.wav"], "main_theme",
     {".spooky_meta": json.dumps({"game": "Scooby-Doo"}), "version.txt": "2025.12.01.09\n"}),
]

def tone(path, seconds, freq, rate=22050):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
                               for i in range(int(seconds * rate))))


def make_project(root, rels, extra):
    for k, rel in enumerate(rels):
        tone(os.path.join(root, *rel.split("/")), 3 if k == 0 else 1, 330 + 220 * k)
    for k, v in extra.items():
        q = os.path.join(root, *k.split("/"))
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "w", encoding="utf-8") as f:
            f.write(v)


def shoot(repo, out, prefix, mfr, rels, name, extra):
    scratch = tempfile.mkdtemp(prefix="pad2134-%s-" % mfr)
    project = os.path.join(scratch, "project")
    make_project(project, rels, extra)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_SPOOKY_MODES_DIR": os.path.join(scratch, "spooky_modes"),
                   "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp_modes"),
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", mfr)
            api("ui.set", "write", "assets", project)
            time.sleep(1)
            api("ui.select_tab", "audio")
            time.sleep(6)
            row = page.locator(".tr", has_text=name).first
            try:
                row.wait_for(timeout=30000)
            except Exception:
                page.screenshot(path=os.path.join(out, "debug_%s_%s.png" % (prefix, mfr)))
                raise
            row.click()
            time.sleep(1)
            row.click(button="right")
            time.sleep(1)
            items = [t.strip() for t in page.locator(".menu [role=menuitem]").all_inner_texts()]
            print(mfr, "menu:", items, flush=True)
            mm = page.locator(".menu [role=menuitem]", has_text=re.compile("Music mode"))
            if mm.count():
                mm.first.hover()
                time.sleep(1)
                print(mfr, "submenu:", [t.strip() for t in page.locator(".menu [role=menuitem]").all_inner_texts()],
                      flush=True)
            page.screenshot(path=os.path.join(out, "%s_audio_%s.png" % (prefix, mfr)))
            print(mfr, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    for m in MAKERS:
        if not only or m[0] == only:
            shoot(repo, out, prefix, *m)


if __name__ == "__main__":
    main()
