"""PAD-2379 screenshots: Practice Mode and Sounds on shots on a Spike 3 card, before and after.

    python scripts/shot_pad2379.py <repo> <out dir> <before|after> [card]

Serves the app from <repo> on scratch settings (Stern, the Spike 3 era) with a scratch project that names the card and
holds a few made tones, and shoots <prefix>_practice.png (the Start menu tab's map, Practice Mode ticked) and
<prefix>_shot-sounds.png (the Audio tab after a click on Sounds on shots). Nothing is written to a card.
"""
import json
import math
import os
import site
import struct
import sys
import tempfile
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1400, 900
CARD = r"D:\Pinball\images\Stern\spike3\fallout_le-0_83_0_spike3.Release.64G.sdcard-secure.raw"


def tone(path, hz, secs):
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * hz * i / 44100)))
                               for i in range(int(44100 * secs))))


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    card = sys.argv[4] if len(sys.argv) > 4 else CARD
    scratch = tempfile.mkdtemp(prefix="pad2379-")
    project = os.path.join(scratch, "project")
    os.makedirs(os.path.join(project, "audio"))
    for i, (hz, secs) in enumerate(((440, 1.2), (660, 0.8), (520, 2.0), (880, 0.5), (330, 3.1)), 101):
        tone(os.path.join(project, "audio", "idx%04d.wav" % i), hz, secs)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"service_menu": {"on": ["mode_select"]}}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card, "current_era": "spike3"}}}, f)
    userbase = os.path.join(scratch, "userbase")
    os.makedirs(userbase)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase, "PAD_UI_NO_RIG": "1",
                   "PAD_UI_NO_PREREQS": "1", "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
                   "PAD_SPIKE3_KEYFILE": os.path.expanduser(r"~\.pad\spike3_padkeys.json")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": W, "height": H})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike3")
            time.sleep(2)
            api("ui.select_tab", "attractmenu")
            time.sleep(3)
            for _ in range(40):                             # the card's program is read off its games volume
                was = page.inner_text("body")
                time.sleep(1.5)
                if page.inner_text("body") == was:
                    break
            got = page.locator("button", has_text="Got it")
            if got.count():
                got.first.click()
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_practice.png" % prefix))
            api("ui.select_tab", "audio")
            btn = page.get_by_role("button", name="Sounds on shots").first
            btn.wait_for(timeout=60000)
            btn.click()
            time.sleep(2)
            page.screenshot(path=os.path.join(out, "%s_shot-sounds.png" % prefix))
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
