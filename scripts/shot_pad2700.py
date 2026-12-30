"""PAD-2700's pictures: the Network tab's Score feed page on a Spike 1 game (Ghostbusters) with its initials ticked: the
playfield lights of the page, as they come (Fire), with a color, and with the speeds listed and the slowest picked.

    python scripts/shot_pad2700.py <repo> <out-dir> [--prefix after]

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
    scratch = tempfile.mkdtemp(prefix="pad2700-")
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
            box = page.locator(".goto-score-feed")
            box.screenshot(path=os.path.join(out, "%s_score-feed-lights.png" % prefix))
            speed = page.locator(".net-lights .net-speed select, .net-lights select.net-speed").first
            speed.select_option(index=0)
            time.sleep(1.5)
            speed.evaluate("e => { e.size = e.options.length; e.style.height = 'auto'; e.style.overflow = 'hidden'; }")   # the list, open
            box.screenshot(path=os.path.join(out, "%s_score-feed-speeds.png" % prefix))
            speed.evaluate("e => { e.size = 0; e.style.height = ''; }")
            if prefix != "before":
                page.locator(".net-lights select").first.select_option("pulse")
                time.sleep(1.5)
                box.screenshot(path=os.path.join(out, "%s_score-feed-lights-color.png" % prefix))
                page.locator(".net-lights select").first.hover()
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, "tip.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
