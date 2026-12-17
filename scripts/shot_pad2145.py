r"""PAD-2145 proof shots: the Audio tab on a Spike 3 project - the Advanced Audio Options dialog
(its loudness choices) and the More menu (Profile vs stock).

    python scripts/shot_pad2145.py <app tree> <out dir> <prefix> <project>

Serves <app tree> on scratch settings (PAD_UI_NO_RIG) and shoots <prefix>_advanced.png and
<prefix>_more.png.
"""
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out, prefix, project = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                                  sys.argv[3], os.path.abspath(sys.argv[4]))
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"write_assets": project, "extract_output": project,
                                               "current_era": "spike3"}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env,
                                        app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike3")
            api("ui.select_tab", "audio")
            time.sleep(4)
            print("STATE adv_full=%s adv_profile=%s" % (
                webui_shot.state(url).get("audio", {}).get("adv_full"),
                webui_shot.state(url).get("audio", {}).get("adv_profile")))
            page.get_by_role("button", name="Advanced").first.click()
            time.sleep(2)
            path = os.path.join(out, "%s_advanced.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            page.keyboard.press("Escape")
            time.sleep(1)
            page.get_by_role("button", name="More").last.click()
            time.sleep(1.5)
            path = os.path.join(out, "%s_more.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
