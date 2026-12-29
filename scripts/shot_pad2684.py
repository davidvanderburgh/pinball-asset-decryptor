"""PAD-2684's pictures: the Write tab of a Spike 1 project (Game of Thrones) whose only change is the Network tab's
score feed: its list of changes, and the build it offers.

    python scripts/shot_pad2684.py <repo> <out-dir> [--prefix before]

The project is a throwaway one that names the card and holds nothing of it."""
import hashlib
import json
import os
import site
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webui_shot                                              # noqa: E402

VIEW = {"width": 1360, "height": 900}
CARD = r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike1\GOT_LE-1_37.iso"      # only read


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="PAD-2684-")
    proj = os.path.join(scratch, "Game of Thrones")
    os.makedirs(proj)
    card = CARD
    from pinball_decryptor.core import checksums, extract_source
    extract_source.write_extract_source(proj, card)
    with open(os.path.join(proj, "readme.txt"), "w", encoding="utf-8") as f:
        f.write("a file of the extract\n")
    with open(os.path.join(proj, checksums.CHECKSUMS_FILE), "w", encoding="utf-8") as f:
        f.write("%s *./readme.txt\n" % hashlib.md5(open(os.path.join(proj, "readme.txt"), "rb").read()).hexdigest())
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_S1M_MODES_DIR": os.path.join(scratch, "s1m_modes")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike1")
        api("ui.set", "extract", "input", card)
        api("ui.set", "extract", "output", proj)
        api("ui.set", "write", "upd", card)
        api("ui.set", "write", "assets", proj)
        time.sleep(3)
        api("modes.set_score_feed", True, "http://192.168.1.50:8080/scores")
        api("ui.select_tab", "write")
        time.sleep(3)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport=VIEW)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            page.screenshot(path=os.path.join(out, "%s_write-score-feed.png" % prefix))
            api("write.primary")
            api("write.flash_set", "write", False)
            api("write.flash_set", "build", True)
            time.sleep(1.5)
            if prefix == "before":              # nothing listed: Start asks; with a change listed it would build
                threading.Thread(target=lambda: _quiet(api, "write.flash_start"), daemon=True).start()
                time.sleep(2)
            page.screenshot(path=os.path.join(out, "%s_write-score-feed-build.png" % prefix))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


def _quiet(api, *a):
    try:
        api(*a)
    except Exception as e:                              # noqa: BLE001  the window closes on its open question
        print("start:", e, flush=True)


if __name__ == "__main__":
    main()
