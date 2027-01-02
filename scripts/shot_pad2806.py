"""PAD-2806: the Network tab's Score feed page for a Stern Spike 3 project, "What your server receives" open at the live events.

    python scripts/shot_pad2806.py <repo> <out-dir> --game <a Spike 3 card's .raw> [--prefix before]

Settings and project are throwaway; the card is only named, never written, and nothing talks to a machine."""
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

VIEW = {"width": 1360, "height": 1000}


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="PAD-2806-")
    card, proj = os.path.abspath(sys.argv[sys.argv.index("--game") + 1]), os.path.join(scratch, "project")
    os.makedirs(proj)
    from pinball_decryptor.core import extract_source
    extract_source.write_extract_source(proj, card)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_input": card, "extract_output": proj, "write_assets": proj, "write_upd": card}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike3")
        time.sleep(3)
        api("ui.select_tab", "network")
        api("network.open_sub", "feed")
        api("modes.set_score_feed", True, "http://192.168.1.50:8080/scores")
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
            time.sleep(3)
            page.locator(".net-contract-hd", has_text="What your server receives").click()
            time.sleep(1)
            page.evaluate("""() => { const b = document.querySelector('.net-contract-bd');
                const hit = [...b.querySelectorAll('*')].filter((e) => !e.children.length
                    && e.textContent.trim() === 'names').pop();
                (hit || b).scrollIntoView({block: 'center'}); }""")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_spike3_live_fields.png" % prefix))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
