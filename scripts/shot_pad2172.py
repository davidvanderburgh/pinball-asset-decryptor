"""PAD-2172 proof shots: More > Name songs from the DJ Mixer on the Audio tab.

    python scripts/shot_pad2172.py <repo to run> <out dir> <project copy> --prefix before|after

Serves <repo> on <project copy>, a SCRATCH copy of a Stern project extracted before PAD-2118
(its top-level files and audio/; the card its .extract_source.json names must be on this
computer). Shoots <prefix>_audio_more_menu.png (the More menu) and <prefix>_audio_music.png
(Type: Music). With --run it also presses the new item, answers Yes, shoots the result as
<prefix>_mixer_done.png and then the Music list again. The copy is renamed in place, so
never point it at a real project.
"""
import json
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1400, 900


def main():
    repo, out, project = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    run = "--run" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2172-")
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
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    shot = lambda page, name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "audio")
            time.sleep(20)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
                time.sleep(0.5)
            api("audio.set_type", "Music")
            time.sleep(2)
            page.get_by_role("button", name=re.compile(r"^More")).first.click()
            time.sleep(1)
            shot(page, "audio_more_menu")
            page.keyboard.press("Escape")
            time.sleep(0.5)
            if run:
                page.get_by_role("button", name=re.compile(r"^More")).first.click()
                time.sleep(0.5)
                page.get_by_text("Name songs from the DJ Mixer…").first.click()
                page.wait_for_selector("text=/Name \\d+ song/", timeout=120000)
                time.sleep(0.5)
                shot(page, "mixer_confirm")
                page.get_by_role("button", name="Yes").first.click()
                page.wait_for_selector("text=/Named \\d+ song|already has its name/",
                                       timeout=120000)
                time.sleep(0.5)
                shot(page, "mixer_done")
                page.get_by_role("button", name="OK").first.click()
                time.sleep(20)
                api("audio.set_type", "Music")
                time.sleep(2)
            shot(page, "audio_music")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
