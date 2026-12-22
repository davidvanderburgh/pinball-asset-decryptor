"""PAD-2260 proof: music modes through "Name songs from the DJ Mixer", and lost ones put back.

    python scripts/shot_pad2260.py seed <project copy> <card>      8 mixer songs get music modes
    python scripts/shot_pad2260.py run  <project copy> <repo> <out dir> <prefix> [--name] [--offer] [--menu]

<project copy> is a SCRATCH copy of a Stern project extracted before PAD-2118 (its top-level
files and audio/); <card> is the image its DJ Mixer is read off. "run" serves <repo> on it and
shoots the Music list as <prefix>_audio_music.png. --name names the songs from the DJ Mixer
first; --offer answers Yes to "Put music modes back?" first (<prefix>_offer.png). --menu opens More and
runs "Find lost music modes". The copy is
renamed in place, so never point it at a real project.
"""
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
W, H = 1400, 1250


def _slots(project):
    path = os.path.join(project, ".staged_changes.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return (json.load(f).get("sound_modes") or {}).get("slots") or {}


def report(project, what):
    slots = _slots(project)
    live = [r for r in slots if os.path.isfile(os.path.join(project, *r.split("/")))]
    print("%s: %d sounds with music modes in the project's settings, %d of them under the "
          "sound's current name" % (what, len(slots), len(live)), flush=True)


def seed(project, card):
    sys.path.insert(0, os.path.dirname(HERE))
    from pinball_decryptor.core import staged_changes
    from pinball_decryptor.plugins.stern import dj_mixer
    src = os.path.join(project, ".extract_source.json")
    with open(src, encoding="utf-8") as f:
        rec = json.load(f)
    rec.update(input_path=card, input_name=os.path.basename(card))
    with open(src, "w", encoding="utf-8") as f:
        json.dump(rec, f)
    got = dj_mixer.project_program(project, card)
    songs = sorted(s[1] for s in dj_mixer.project_songs(project, got[0])[1])[:8]
    files = sorted(os.listdir(os.path.join(project, "audio")))
    mods = os.path.join(project, "my music")
    os.makedirs(mods, exist_ok=True)
    slots = {}
    for i in songs:
        name = next(f for f in files if f.startswith("idx%04d" % i))
        rel = slots["audio/" + name] = {}
        for k, mode in (("2", "Metal"), ("3", "Heisei")):
            rel[k] = os.path.join(mods, "%s %04d.wav" % (mode, i))
            shutil.copyfile(os.path.join(project, "audio", name), rel[k])
    data = staged_changes.load(project)
    data["sound_modes"] = {"names": ["", "Metal", "Heisei"], "slots": slots,
                           "levels": {r: {"2": -3.0} for r in slots}}
    staged_changes.save(project, data)
    report(project, "seeded")


def run(project, repo, out, prefix, name, offer, menu=False):
    import webui_shot
    from playwright.sync_api import sync_playwright
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2260-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write("import sys\nsys.path.insert(0, %r)\nfrom pinball_decryptor.webui import host\n"
                "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n" % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project,
                                               "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})

    def api(m, *a):
        return webui_shot.api(url, m, *a)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            def shot(what):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, what)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            if offer:
                page.wait_for_selector("text=Put the music modes back?", timeout=120000)
                time.sleep(0.5)
                shot("offer")
                page.get_by_role("button", name="Yes").first.click()
            page.wait_for_selector("text=/idx0000/", timeout=120000)
            time.sleep(3)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
                time.sleep(0.5)
            api("audio.set_type", "Music")
            time.sleep(1)
            if name:
                page.get_by_role("button", name=re.compile(r"^More")).first.click()
                time.sleep(0.5)
                page.get_by_text("Name songs from the DJ Mixer…").first.click()
                page.wait_for_selector("text=/Name \\d+ song/", timeout=300000)
                page.get_by_role("button", name="Yes").first.click()
                page.wait_for_selector("text=/Named \\d+ song/", timeout=300000)
                page.get_by_role("button", name="OK").first.click()
                page.wait_for_selector("text=/BRIDGE ATTACK/", timeout=120000)
                time.sleep(3)
                api("audio.set_type", "Music")
                time.sleep(1)
            dismiss = page.get_by_role("button", name="Dismiss")
            if dismiss.count():                 # the seeded card is not the one extracted
                dismiss.first.click()
                time.sleep(0.5)
            if menu:
                page.get_by_role("button", name=re.compile(r"^More")).first.click()
                time.sleep(0.5)
                shot("more_menu")
                item = page.get_by_text("Find lost music modes…")
                if item.count():
                    item.first.click()
                    page.wait_for_selector("text=No lost music modes were found.", timeout=60000)
                    time.sleep(0.5)
                    shot("nothing_found")
                    page.get_by_role("button", name="OK").first.click()
                    time.sleep(0.5)
            shot("audio_music")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    report(project, prefix)


if __name__ == "__main__":
    if sys.argv[1] == "seed":
        seed(os.path.abspath(sys.argv[2]), sys.argv[3])
    else:
        run(*(os.path.abspath(a) for a in sys.argv[2:5]), sys.argv[5],
            "--name" in sys.argv, "--offer" in sys.argv,
            "--menu" in sys.argv)
