"""PAD-1893 proof shots: the EQ window's "Apply to all shown" and one music mode's files.

    python scripts/shot_pad1893.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (Stern, Spike 2) with a scratch three-sound project whose two songs have
files for music modes 2 and 3 (the plugin's music-mode answer is stubbed: no card).  Types +4 in the
song (which has a replacement of its own) picked, opens its EQ window, sets a high-pass and clicks
"Apply to all shown":

* <prefix>_eq_apply_all.png - what that click offers (main: a yes/no for every file listed;
  PAD-1893: which files, every one, the shown sounds' own, one music mode's or every music mode's);
* after only: after_eq_apply_mode.png - the yes/no for mode 3's files alone.

Nothing is built and nothing talks to a machine.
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
SONGS = ("audio/idx0001 - Jackpot.wav", "audio/idx0003 - music loop.wav")
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.plugins.stern import sound_modes as SMo
SMo.offer = lambda project, rels, probe=True: ("", {rel: "" for rel in rels})
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1893-")
    sys.path.insert(0, repo)
    from tests.test_webui_audio import _wav
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for i, rel in enumerate(("audio/idx0001 - Jackpot.wav", "audio/idx0002.wav", "audio/idx0003 - music loop.wav")):
        _wav(os.path.join(project, rel), seconds=0.2 + 0.1 * i)
    checksums.generate_checksums(project)
    slots = {}
    for rel in SONGS:
        base = os.path.basename(rel)[:-4].split(" - ")[-1]
        for m, style in ((2, "Orchestral"), (3, "Retro")):
            f = os.path.join(scratch, "mine", "%s %s.wav" % (style, base))
            _wav(f)
            slots.setdefault(rel, {})[str(m)] = f
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        own = os.path.join(scratch, "mine", "own loop.wav")
        _wav(own)
        json.dump({"audio": {SONGS[1]: own}, "sound_modes": {"names": ["Standard", "Orchestral", "Retro"], "slots": slots}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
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
            time.sleep(6)
            api("audio.select", [SONGS[1]])
            time.sleep(2)
            try:
                page.get_by_role("button", name=re.compile(r"^EQ")).first.click(timeout=15000)
            except Exception:
                shot(page, "debug")
                print("page errors:", errors, flush=True)
                raise
            time.sleep(1.5)
            page.get_by_label("High-pass").first.fill("120") if page.get_by_label("High-pass").count() else None
            time.sleep(1)
            page.get_by_role("button", name="Apply to all shown").last.click()
            time.sleep(1.5)
            shot(page, "eq_apply_all")
            if prefix == "after":
                page.get_by_text(re.compile(r"^Mode 3 \(Retro\)'s files \(")).first.click()
                time.sleep(1.5)
                shot(page, "eq_apply_mode")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
