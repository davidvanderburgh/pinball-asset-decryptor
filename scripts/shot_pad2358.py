"""PAD-2358 screenshots: music modes, attract items, random clips and light shows on BoF, AP and DP.

    python scripts/shot_pad2358.py <repo> <out dir> [--prefix before|after] [--only bof,ap,dp]

Serves the app from <repo> on scratch settings and scratch mode folders, one maker at a time, with a scratch project
of test tones and test clips at the game's own names (made here; nothing of a maker's is copied). Shoots
<prefix>_audio_<maker>.png (the right-click menu of a song), <prefix>_video_<maker>.png (of a clip; not AP),
<prefix>_attract_<maker>.png, <prefix>_lights_bof.png and <prefix>_videomode_bof.png (the Modes tab). A tab the maker does not have is shot as the page the app
opens in its place. Nothing is written to a card.
"""
import hashlib
import json
import os
import re
import site
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2134 import tone  # noqa: E402
from shot_pad2136 import SAMPLE, make_samples  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGES = os.environ.get("PAD_SHOT_IMAGES") or r"E:\D-drive backup 2026-12-23\Pinball\images"
MAKERS = {
    "bof": {"card": r"BoF\lab.fun", "label": "labyrinth-2026.01.30", "sounds": 6,
            "video": "pck/assets/videos/ball_start/player_1_ball_start.ogv"},
    "ap": {"card": r"AP\houdini-gamecode_21.10.25.pkg", "label": "houdini-21.10.25", "sounds": 6, "video": ""},
    "dp": {"card": r"Dutch Pinball\TBL-v1.15.zip", "label": "big_lebowski-1.15", "sounds": 6,
           "video": "1.15/assets/sequences/zero_clip6/zero_clip6.cdmd"},
}


def port_of(maker, label):
    d = os.path.join(HERE, "tools", *(("bof_emu", "modes") if maker == "bof" else ("proc_modes",)), "ports")
    with open(os.path.join(d, label + ".json"), encoding="utf-8") as f:
        return json.load(f)


def make_project(root, maker, m):
    """The scratch project -> (the stem of the song to click, the clip's)."""
    port = port_of(maker, m["label"])
    if maker == "bof":
        music = [(k, v) for k, v in sorted(port["sound_paths"].items()) if "/music/" in v or "_music" in k]
        rest = [(k, v) for k, v in sorted(port["sound_paths"].items()) if (k, v) not in music]
        picks = [(k, v) for k, v in (music + rest)[:m["sounds"]]]
        rels = []
        for _k, res in picks:
            stem = os.path.splitext(os.path.basename(res))[0]
            h = hashlib.md5(("res://" + res).encode("utf-8")).hexdigest()[:6]
            rels.append("pck/_EDITABLE ASSETS/%s-%s.wav" % (stem, h))
            side = os.path.join(root, "pck", *res.split("/")) + ".import"
            os.makedirs(os.path.dirname(side), exist_ok=True)
            open(side, "w").close()
    elif maker == "ap":
        rels = ["assets/sounds/music/%s.wav" % n for n in port["music"][:m["sounds"]]]
    else:
        names = [n for n in port["sounds"] if n.endswith("_main")][:3] + list(port["sounds"])[:m["sounds"]]
        rels = ["1.15/assets/%s/%s/%s.wav" % ("music" if n.endswith("_main") else "sound", n, n) for n in names]
    for k, rel in enumerate(rels):
        tone(os.path.join(root, *rel.split("/")), 24 if k == 0 else 1, 330 + 60 * k)
    if m["video"]:
        dst = os.path.join(root, *m["video"].split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        sys.path.insert(0, HERE)
        make_samples()
        clip = os.path.join(SAMPLE, "our_team.mp4")
        if m["video"].endswith(".cdmd"):
            from pinball_decryptor.plugins.dp import cdmd
            cdmd.video_to_cdmd(clip, dst, 272, 102, 60)
        else:
            from pinball_decryptor.core import audio
            from pinball_decryptor.core.video import theora_args
            v = ["-c:v", "libtheora", "-q:v", "8"]
            subprocess.run([audio.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", clip,
                            *v, *theora_args(audio.find_ffmpeg(), v), "-an", dst], check=True)
    return (os.path.splitext(os.path.basename(rels[0]))[0],
            os.path.splitext(os.path.basename(m["video"]))[0] if m["video"] else "")


def menu_shot(page, name, path, sub):
    row = page.locator(".tr", has_text=name).first
    try:
        row.wait_for(timeout=40000)
    except Exception:                                       # noqa: BLE001
        page.screenshot(path=path)
        print("  no row", name, flush=True)
        return
    row.click()
    time.sleep(1)
    row.click(button="right")
    time.sleep(1.2)
    print("  menu:", [t.strip() for t in page.locator(".menu [role=menuitem]").all_inner_texts()], flush=True)
    it = page.locator(".menu [role=menuitem]", has_text=re.compile(sub))
    if it.count():
        it.first.hover()
        time.sleep(1)
    page.screenshot(path=path)


def shoot(repo, out, prefix, maker, pw):
    m = MAKERS[maker]
    scratch = tempfile.mkdtemp(prefix="pad2358-%s-" % maker)
    project = os.path.join(scratch, "project")
    song, clip = make_project(project, maker, m)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    card = os.path.join(IMAGES, m["card"])
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker,
                   "manufacturers": {maker: {"extract_input": card, "extract_output": project,
                                             "write_assets": project}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    for k in ("bof", "ap", "dp", "jjp", "spooky", "pb"):
        env["PAD_%s_MODES_DIR" % k.upper()] = os.path.join(scratch, k + "_modes")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)

    def api(name, *a):
        try:
            return webui_shot.api(url, name, *a)
        except Exception as e:                              # noqa: BLE001 - the before app has no such tab
            print("  api", name, "->", str(e)[:160], flush=True)
    pic = lambda s: os.path.join(out, "%s_%s_%s.png" % (prefix, s, maker))          # noqa: E731
    try:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0');"
                             " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", maker)
        api("ui.set", "extract", "input", card)
        api("ui.set", "write", "assets", project)
        time.sleep(2)
        got = page.get_by_text("Got it", exact=True)
        if got.count():
            got.first.click()
        print(maker, "rail:", page.locator("nav.rail").inner_text().replace("\n", " | ")[:300], flush=True)
        api("ui.select_tab", "audio")
        time.sleep(6)
        menu_shot(page, song, pic("audio"), "Music mode")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        if clip:
            api("ui.select_tab", "video")
            time.sleep(6)
            menu_shot(page, clip, pic("video"), "[Rr]andom")
            page.keyboard.press("Escape")
            page.keyboard.press("Escape")
        if maker == "bof":                                  # a mode that plays a video mode: its button, then one made
            api("ui.select_tab", "modes")
            time.sleep(5)
            new = page.get_by_role("button", name="New video mode", exact=True)
            print("  video mode buttons", new.all_inner_texts(), flush=True)
            if new.count():
                new.first.click()
                time.sleep(2)
                page.get_by_placeholder("Its name").fill("Goblin Chase")
                page.get_by_role("button", name="Make it", exact=True).click()
                time.sleep(5)
            page.screenshot(path=pic("videomode"))
            page.keyboard.press("Escape")
        if prefix == "before":                              # no such tab: the Make group's own page
            api("ui.select_tab", "modes")
            time.sleep(5)
            page.screenshot(path=pic("attract"))
            if maker == "bof":
                page.screenshot(path=pic("lights"))
        else:
            api("ui.select_tab", "attract")
            time.sleep(4)
            print("  add pic", api("attract.mk_add_files", [os.path.join(SAMPLE, "arcade_night.png")]), flush=True)
            print("  add text", api("attract.mk_add_text", "WELCOME TO|THE ARCADE"), flush=True)
            print("  add clip", api("attract.mk_add_files", [os.path.join(SAMPLE, "our_team.mp4")]), flush=True)
            print("  every", api("attract.mk_set_every", 45), flush=True)
            time.sleep(4)
            page.screenshot(path=pic("attract"))
            if maker == "bof":
                api("ui.select_tab", "lights")
                time.sleep(4)
                from pinball_decryptor.plugins import maker_lights as ML
                print("  new show", api("lights.new_show", "rainbow", ML.song_slot(song.rsplit("-", 1)[0])), flush=True)
                time.sleep(4)
                page.screenshot(path=pic("lights"))
        print(maker, "page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else list(MAKERS)
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, repo)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for maker in only:
            shoot(repo, out, prefix, maker, pw)


if __name__ == "__main__":
    main()
