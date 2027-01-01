"""PAD-2712 proof shots: the Audio and Write tabs of a Data East, Sega, Whitestar or Capcom game.

    python scripts/shot_pad2712.py <out dir> <before|after> <maker key> <shot name> <rom zip> <project folder> [<replacement wav> or <sound in the project>=<wav> ...]

before: the window as it was, with no Audio and no Write tab.  after: the Audio tab with the WAVs put on the longest
sounds (its room chip open) and the Write tab.  The project folder is used as it is: give it a scratch one.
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
import webui_shot  # noqa: E402


def put_on(project, wavs):
    """The WAVs as picks for the project's longest song, then its longest sounds, as choosing them on the Audio tab
    saves it."""
    sys.path.insert(0, os.path.dirname(HERE))
    from pinball_decryptor.core import staged_changes

    def longest(rel):
        folder = os.path.join(project, *rel.split("/"))
        names = [n for n in os.listdir(folder) if n.endswith(".wav")] if os.path.isdir(folder) else []
        return ["%s/%s" % (rel, n) for n in sorted(names, key=lambda n: -os.path.getsize(os.path.join(folder, n)))]
    rels = longest("audio/songs")[:1] + (longest("audio/sounds") or longest("audio"))
    data = staged_changes.load(project) or {}
    named = dict(w.split("=", 1) for w in wavs if "=" in w)
    data["audio"] = named or dict(zip(rels, wavs))
    staged_changes.save(project, data)


def main():
    from playwright.sync_api import sync_playwright
    out, prefix, maker, tag, rom, project = sys.argv[1:7]
    wavs = [p if "=" in p else os.path.abspath(p) for p in sys.argv[7:]]
    scratch = tempfile.mkdtemp(prefix="PAD-2712-shot-")
    if wavs:
        put_on(project, wavs)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "theme": "dark",
                   "manufacturers": {maker: {
                       "extract_input": os.path.abspath(rom), "extract_output": os.path.abspath(project)}}}, f)
    _proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_HIDDEN": "1"})
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_selector(".app", timeout=60000)
            time.sleep(3)
            tip = page.get_by_role("button", name="Got it")
            if tip.count():
                tip.first.click()

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s-%s.png" % (prefix, name, tag)))
                print("shot", name, flush=True)
            if prefix == "before":
                shot("audio")
                shot("write")
                return
            webui_shot.api(url, "ui.select_tab", "audio")
            chip = page.get_by_text(re.compile(r"^(Songs fit at|Too long:|No room for|Room for new songs|\d+ sounds? will be cut)")).first
            try:
                chip.wait_for(timeout=30000)
            except Exception:                            # Capcom has no songs, so no room to tell
                chip = None
            page.get_by_text("Changed", exact=True).first.click()
            time.sleep(2)
            shot("audio")
            if chip:
                chip.hover()
                time.sleep(1)
                shot("audio-room")
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(3)
            page.get_by_role("button", name="Build ROM zip").click()
            time.sleep(2)
            yes = page.get_by_role("button", name=re.compile("^(Build|Continue|Yes|OK)$"))
            if yes.count():
                yes.first.click()
            try:
                page.get_by_text(re.compile("Chips to burn")).first.wait_for(timeout=45000)
            finally:
                time.sleep(1)
                shot("built")
                for name in ("OK", "Close", "OK"):       # the result, and the shelter window in front or behind
                    button = page.get_by_role("button", name=name, exact=True)
                    if button.count():
                        button.last.click()
                    time.sleep(1)
                shot("write")
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
