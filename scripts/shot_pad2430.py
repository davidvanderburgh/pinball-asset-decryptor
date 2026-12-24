r"""PAD-2430 proof shots: where the project's files are stored, on a scratch Stern project whose picks sit in several
folders (a replacement, random clips, music mode files, a sound in turn, a custom mode).

    python scripts/shot_pad2430.py <app tree> <out dir> <prefix>

Nothing real is touched: scratch settings, a scratch project, and Explorer is never opened.
"""
import json
import os
import re
import shutil
import site
import subprocess
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host, shellx_common
shellx_common.reveal = shellx_common.reveal_in_file_manager = lambda p, *a, **k: print('REVEAL', p)
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def clip(path, colour):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=%s:s=320x180:d=2:r=15" % colour,
                    "-pix_fmt", "yuv420p", path], check=True)
    return path


def tone(path, n=22050):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(bytes((i * 7) % 200 if i % 2 == 0 else (i // 50) % 20 for i in range(n * 2)))
    return path


def make_project(project, lib):
    from pinball_decryptor.core import staged_changes
    for n, c in (("attract/GZ_Intro", "navy"), ("modes/GZ_Mecha", "maroon"), ("modes/GZ_Tank", "olive")):
        clip(os.path.join(project, "video", *(n + ".mp4").split("/")), c)
    for n in ("music/main_theme", "music/battle_theme", "sfx/roar"):
        tone(os.path.join(project, "audio", *(n + ".wav").split("/")))
    v, a = os.path.join(lib, "Clips"), os.path.join(lib, "Music")
    gone = tone(os.path.join(a, "old drive", "siren.wav"))
    staged_changes.save(project, {
        "video": {"video/attract/GZ_Intro.mp4": clip(os.path.join(v, "intro v3.mp4"), "teal")},
        "video_variants": {"video/attract/GZ_Intro.mp4": [clip(os.path.join(v, "city", "tokyo night.mp4"), "purple"),
                                                          clip(os.path.join(v, "sea", "harbour.mp4"), "green")]},
        "audio": {"audio/music/main_theme.wav": tone(os.path.join(a, "surf rock.wav"))},
        "sound_modes": {"names": ["Stock", "Metal", "Synth"],
                        "slots": {"audio/music/main_theme.wav": {"2": tone(os.path.join(a, "metal", "heavy.wav")),
                                                                 "3": tone(os.path.join(a, "synth", "neon.wav"))}},
                        "turns": {"audio/music/battle_theme.wav": [tone(os.path.join(a, "battle two.wav")), gone]},
                        "random": ["audio/music/battle_theme.wav"]},
    })
    os.remove(gone)
    d = os.path.join(project, "modes", "tail-attack")
    tone(os.path.join(d, "music.wav"))
    clip(os.path.join(d, "start.mp4"), "red")
    with open(os.path.join(d, "mode.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "Tail Attack", "clip": "file", "clip_file": "start.mp4", "music": "music.wav"}, f)


def drive(page, shot):
    """The rest of the window, checked in the real page."""
    names = lambda: [t.split("\n")[0].strip() for t in page.locator(".sx-files .sx-file").all_inner_texts()]  # noqa: E731
    total = len(names())
    find = page.locator(".sx-files input").first
    find.fill("city")
    time.sleep(0.4)
    print("search a folder:", names())
    find.fill("")
    page.locator(".sx-files").get_by_text("Video", exact=True).first.click()
    time.sleep(0.4)
    print("video only:", names())
    page.locator(".sx-files").get_by_text("All", exact=True).first.click()
    time.sleep(0.4)
    page.locator(".sx-files .sx-file").first.click(button="right")
    time.sleep(0.4)
    print("right-click:", page.locator(".menu button.mi").all_inner_texts())
    page.keyboard.press("Escape")
    page.locator(".sx-files .sx-file", has_text="siren").dblclick()
    page.get_by_text("isn't there any more").wait_for(timeout=8000)
    print("missing file: said so")
    page.get_by_role("button", name="OK").last.click()
    time.sleep(0.5)
    page.locator(".sx-files").get_by_role("button", name="Close").last.click()
    time.sleep(0.5)
    page.get_by_text(re.compile("main_theme")).first.click(button="right")
    time.sleep(0.8)
    page.locator(".menu button.mi", has_text="File locations").click()
    page.locator(".sx-files .sx-file").first.wait_for(timeout=15000)
    time.sleep(0.8)
    print("one row's files:", names(), "of", total)
    shot(page, "one_sound_files")
    page.get_by_text("Show every file").click()
    time.sleep(0.4)
    print("every file:", len(names()) == total)


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    sys.path.insert(0, tree)
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(os.environ.get("TEMP", out), "pad2430_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SOURCE_ALIASES": os.path.join(scratch, "source_aliases.json")}
    os.environ.update(env)
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    from playwright.sync_api import sync_playwright

    def shot(page, name):
        path = os.path.join(out, "%s_%s.png" % (prefix, name))
        page.screenshot(path=path)
        print("shot", path)

    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1000, "height": 860})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "shellx.project_new_create", scratch, "Godzilla retheme", "stern", "")
            project = os.path.join(scratch, "Godzilla retheme")
            make_project(project, os.path.join(scratch, "My media"))
            webui_shot.api(url, "ui.call_back", "on_open_recent_project", project)
            time.sleep(3)
            for tab, row, item, name in (("Video", "GZ_Intro", "Random clips", "video_random_clips"),
                                         ("Audio", "main_theme", "Music modes", "audio_music_modes")):
                webui_shot.api(url, "ui.select_tab", tab.lower())
                try:
                    r = page.get_by_text(re.compile(row)).first
                    r.wait_for(timeout=25000)
                    time.sleep(1.5)
                    r.click(button="right")
                    time.sleep(1)
                    page.get_by_text(re.compile("^" + item)).last.hover()
                    time.sleep(1.2)
                except Exception as e:
                    print("FAILED", name, str(e)[:300])
                shot(page, name)
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                time.sleep(0.5)
            page.locator("[aria-label=\"Project menu\"]").first.click()
            time.sleep(1)
            it = page.locator(".menu button.mi", has_text="File locations")
            if it.count():
                it.first.hover()
                time.sleep(1.5)
            shot(page, "project_menu")
            if it.count():
                it.first.click()
                page.locator(".sx-files .sx-file").first.wait_for(timeout=15000)
                time.sleep(1.5)
                page.locator(".sx-files .sx-file").nth(1).click()
                page.mouse.move(990, 850)
                time.sleep(0.5)
                shot(page, "file_locations")
                drive(page, shot)
            print("js errors", errors)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
