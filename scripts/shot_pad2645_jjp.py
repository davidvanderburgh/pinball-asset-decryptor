"""PAD-2645's pictures: the Network tab's Score feed page on Guns N' Roses, with the tick that asks the players for their
initials once there is one.

    python scripts/shot_pad2645_jjp.py <repo> <out-dir> [--prefix before]

Settings and mode folder are throwaway; the .iso is an empty file with the card's name."""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import webui_shot                                              # noqa: E402
from shot_pr101 import LAUNCHER                                # noqa: E402

VIEW = {"width": 1360, "height": 1080}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2645-")
    iso = os.path.join(scratch, "GunsNRoses-v03.03.iso")
    open(iso, "wb").close()
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "manufacturers": {"jjp": {"extract_input": iso}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
        "PAD_JJP_MODES_DIR": os.path.join(scratch, "modes")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "jjp")
        api("ui.set", "extract", "input", iso)
        api("ui.select_tab", "modes")
        time.sleep(6)
        api("ui.select_tab", "network")
        api("network.open_sub", "feed")
        api("modes.set_score_feed", True, "http://192.168.1.50:8080/scores")
        if prefix != "before":
            api("modes.set_score_feed_initials", True)
        time.sleep(2)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport=VIEW)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            page.screenshot(path=os.path.join(out, "%s_network-jjp-initials.png" % prefix))
            page.click(".net-contract-hd")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_network-jjp-contract.png" % prefix))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
