"""PAD-2784 proof shots: what the Network tab and the Write tab's Send button say a Send does to a running game.

    python scripts/shot_pad2784.py <repo to run> <out dir> <scratch project> <stock card> --prefix before|after"""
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


def main():
    repo, out, project, card = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    scratch = tempfile.mkdtemp(prefix="pad2784-")
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_input": card, "extract_output": project,
                                               "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "stern")
        time.sleep(4)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1360, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.select_tab", "network")
            api("network.open_sub", "remote")
            time.sleep(3)
            page.locator("p.net-does").first.scroll_into_view_if_needed()
            print("intro:", page.locator("p.net-does").all_inner_texts(), flush=True)
            page.screenshot(path=os.path.join(out, "%s_network-remote-access.png" % prefix))
            api("ui.select_tab", "write")
            time.sleep(3)
            b = page.get_by_role("button", name="Send to machine").first
            b.hover()
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, "%s_send-button.png" % prefix))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
    os._exit(0)
