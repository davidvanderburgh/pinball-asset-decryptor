"""PAD-2756's pictures: the Network tab's Score feed page on a Stern SAM game (Metallica), or a Whitestar one
with ``--era whitestar`` (The Lord of the Rings).

    python scripts/shot_pad2756.py <repo> <out-dir> --game <MTL170.BIN> --project <its extracted project>
                                   [--prefix before] [--help-page]

Before, SAM had no Network tab, so that picture is the project's Extract page with the left menu. The game file is only
read; the project gets the settings, so give a copy. ``--help-page`` takes the tab's Help at the SAM section, and the
Write tab's picture shows what the build will put on."""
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


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2756-")
    proj, card = (os.path.abspath(sys.argv[sys.argv.index(a) + 1]) for a in ("--project", "--game"))
    from pinball_decryptor.core import extract_source
    extract_source.write_extract_source(proj, card)
    era = sys.argv[sys.argv.index("--era") + 1] if "--era" in sys.argv else "sam"
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", era)
        api("ui.set", "extract", "input", card)
        api("ui.set", "extract", "output", proj)
        api("ui.set", "write", "assets", proj)
        time.sleep(3)
        help_page = "--help-page" in sys.argv
        if prefix == "before" and not help_page:
            api("ui.select_tab", "extract")
        else:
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
            if help_page:
                page.locator(".topbar .sx-help").click()
                time.sleep(2)
                page.get_by_text("Score feed on Stern " + {"sam": "SAM"}.get(era, "Whitestar"), exact=True).last.click()
                time.sleep(1)
                page.get_by_text("level converter" if era == "sam" else "anything is plugged into J3").last.scroll_into_view_if_needed()
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_help-%s-score-feed.png" % (prefix, era)))
                print("page errors:", errors, flush=True)
                browser.close()
                return
            page.screenshot(path=os.path.join(out, "%s_network-%s.png" % (prefix, era)))
            if prefix != "before":
                api("ui.select_tab", "write")
                time.sleep(4)
                page.screenshot(path=os.path.join(out, "%s_write-%s.png" % (prefix, era)))
                api("network.open_sub", "feed")
                time.sleep(2)
                page.click(".net-contract-hd")
                time.sleep(1)
                page.screenshot(path=os.path.join(scratch, "contract.png"), full_page=True)
                print("contract picture:", os.path.join(scratch, "contract.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
