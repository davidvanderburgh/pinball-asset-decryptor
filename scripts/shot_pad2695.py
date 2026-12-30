"""PAD-2695's pictures: the Network tab's Score feed page on a Spike 1 game (Ghostbusters) with its initials ticked: the
sounds of the page as they come, then with a file of the owner's for the music and no sound for choosing.

    python scripts/shot_pad2695.py <repo> <out-dir> <a sound file> [--prefix after]

The project is a throwaway one that names the card and holds nothing of it."""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webui_shot                                              # noqa: E402

VIEW = {"width": 1360, "height": 1000}
CARD = "ghostbusters_le-1_17.iso"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2695-")
    proj = os.path.join(scratch, "Ghostbusters")
    os.makedirs(proj)
    card = os.path.join(scratch, CARD)
    open(card, "wb").close()
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": CARD}, f)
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
        api("ui.set", "write", "assets", proj)
        time.sleep(3)
        api("network.open_sub", "feed")
        time.sleep(2)
        api("modes.set_score_feed", True, "http://192.168.1.50:8080/scores")
        api("modes.set_score_feed_initials", True)
        time.sleep(2)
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
            page.screenshot(path=os.path.join(out, "%s_network-spike1-initials.png" % prefix))
            if prefix != "before":
                from pinball_decryptor.plugins.stern import spike1_initials_sounds as IS
                IS.choose(proj, "tune", sys.argv[3])
                IS.choose(proj, "enter", IS.NONE)
                api("modes.set_score_feed_initials", True)
                time.sleep(2)
                page.screenshot(path=os.path.join(out, "%s_network-spike1-own-sounds.png" % prefix))
                page.locator(".net-sounds select").first.hover()
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "tip.png"))
                page.locator(".net-sounds button", has_text="Play").click()
                time.sleep(1)
                print("play button now says:", page.locator(".net-sounds button").first.inner_text())
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
