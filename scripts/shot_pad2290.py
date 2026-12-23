"""PAD-2290 proof shots: a small clip and a small picture on the Video and Images pages, plain and with Sharpen with AI.

    python scripts/shot_pad2290.py <repo to run> <project> <out dir> --prefix before|after

<project> is a scratch project folder whose saved picks already hold one small clip (video/ATTRACT_LOOP1.mov) and one
small picture; the pages open with that pick selected. "after" ticks Sharpen with AI, shoots the page while it works
(<prefix>_<screen>_working.png) and when it is ready (<prefix>_<screen>.png), and prints how long it took. The tool is
downloaded to the project's own payload folder unless PAD_PAYLOAD_DIR names one.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1500, 1250
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, project, out = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        picks = json.load(f)
    scratch = tempfile.mkdtemp(prefix="pad2290-")
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": "", "extract_input": "", "era": "spike2"}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
           "PAD_PAYLOAD_DIR": os.environ.get("PAD_PAYLOAD_DIR") or os.path.join(scratch, "payloads")}
    from playwright.sync_api import sync_playwright
    try:
        url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)[1]
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_context(viewport={"width": W, "height": H}).new_page()
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.set_era", "spike2")
            time.sleep(1)
            for tab, kind, screen in (("video", "video", "video_sharpen"), ("images", "image", "images_sharpen")):
                rel = next(iter(picks[kind]))
                webui_shot.api(url, "ui.select_tab", tab)
                time.sleep(1)
                webui_shot.api(url, tab + ".scan")
                page.get_by_text(os.path.basename(rel)).first.wait_for(timeout=60000)
                page.get_by_text(os.path.basename(rel)).first.click()
                got_it = page.get_by_role("button", name="Got it")
                if got_it.count():
                    got_it.first.click()
                time.sleep(6)
                if prefix == "after":
                    row = page.locator(".sharp-row")
                    print(tab, "row:", row.inner_text())
                    page.screenshot(path=os.path.join(out, "after_%s_off.png" % screen))
                    row.locator("input").first.click()
                    time.sleep(1.5)
                    if page.locator(".scrim").count():
                        page.screenshot(path=os.path.join(out, "after_%s_ask.png" % screen))
                        page.get_by_role("button", name="Yes", exact=True).click()
                    t0, shot = time.time(), False
                    while time.time() - t0 < 600:
                        time.sleep(0.4)
                        said = row.inner_text()
                        if not shot and "%" in said:
                            shot = True
                            page.screenshot(path=os.path.join(out, "after_%s_working.png" % screen))
                            print(tab, "working:", said)
                        if row.locator(".sharp-prog").count() == 0 and time.time() - t0 > 2:
                            break
                    print(tab, "done in %.1f s:" % (time.time() - t0), row.inner_text())
                    time.sleep(6)
                page.mouse.move(5, 5)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, screen)))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
