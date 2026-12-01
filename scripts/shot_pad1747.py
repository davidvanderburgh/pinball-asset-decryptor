r"""PAD-1747 proof shots: the Attract tab on a Godzilla LE 1.16 project whose attract items and flipper code set carry
sound: a clip with its own sound, a photo with a sound file of the owner's, a silent text card.

    python scripts/shot_pad1747.py <app tree> <out png> [--card NAME]

A scratch project made from the library card, its record seeded with a code (left, left, right, right) and a set of
two clips and a text card, served by <app tree> (the ticket's base for the before shot, its branch for the after).
The shot is the top of the page, where the Flipper code card sits.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LIB = r"D:\Pinball\images\Stern\spike2"
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core import preview
preview.enabled = lambda feature: True
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    card = os.path.join(LIB, _arg("--card", "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"))
    scratch = tempfile.mkdtemp(prefix="pad1747-")
    project = os.path.join(scratch, "project")
    clips = os.path.join(scratch, "clips")
    os.makedirs(project)
    os.makedirs(clips)
    names = ["Making of Godzilla 1954.mp4", "Suit actors on set.mp4", "Godzilla theme.mp3", "Tokyo 1954.jpg"]
    for n in names:                                  # stand-ins: the page only names them
        with open(os.path.join(clips, n), "wb") as f:
            f.write(b"\0" * 64)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"attract_items": {"items": [
            {"kind": "clip", "entry": 0, "where": "after", "seconds": 0, "sound": "own",
             "file": os.path.join(clips, names[0])},
            {"kind": "photo", "entry": 0, "where": "after", "seconds": 6, "sound": os.path.join(clips, names[2]),
             "file": os.path.join(clips, names[3])}], "champions": True, "code": {
            "keys": "LLRR", "loop": True, "items": [
                {"kind": "clip", "entry": 0, "where": "after", "seconds": 0, "sound": "own",
                 "file": os.path.join(clips, names[0])},
                {"kind": "clip", "entry": 0, "where": "after", "seconds": 0, "file": os.path.join(clips, names[1])},
                {"kind": "text", "entry": 0, "where": "after", "seconds": 8,
                 "text": "BEHIND THE SCENES\nPRESS ACTION TO RETURN"}]}}}, f)
    launcher = os.path.join(scratch, "launch1747.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {
                       "extract_input": card, "write_original": card,
                       "extract_output": project, "write_assets": project,
                       "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1500, "height": 1300})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(2)
            webui_shot.api(url, "ui.select_tab", "attract")
            for _ in range(120):                 # the card's program read
                time.sleep(1)
                if page.locator(".at-seq").count() or "Nothing to edit here" in page.inner_text("body"):
                    break
            time.sleep(2)
            for line in page.inner_text("body").splitlines():
                low = line.lower()
                if any(w in low for w in ("flipper", "code", "sound", "behind", "making", "silent")):
                    print("page:", line.strip()[:240], flush=True)
            page.screenshot(path=out, full_page=True)
            print("shot", out, "| page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
