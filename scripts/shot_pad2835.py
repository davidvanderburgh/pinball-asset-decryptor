"""PAD-2835 proof shots: a light show that plays in attract mode, and the one press that brings the game's own in.

    python scripts/shot_pad2835.py <repo> <out_dir> before|after [<recording.bin> <its .json>]

Serves <repo> on a scratch project of a Fallout LE 0.83 extract (shot_pad2643.py's, its card read in place) with one show
that has no song. Shots: its "Plays with" list open (<when>_plays-with.png), the Record menu open
(<when>_record-menu.png). After, with the recording the rig made: the attract show as the tab shows it
(after_attract-show.png) and playing (after_attract-show-motion.gif).
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2643 as S43  # noqa: E402
import webui_shot  # noqa: E402


def main():
    repo, out_dir, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    rec = sys.argv[4:6]
    base = os.path.splitdrive(S43.PROJECT)[0] + os.sep + "PAD-2835"
    os.makedirs(base, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    project = S43._project(repo, scratch)
    shows = [{"name": "Attract lights", "slot": None, "loop": True,
              "blades": [{"fx": "rainbow", "ms": 8000, "rate": 200}], "speakers": [{"fx": "rainbow", "ms": 8000, "rate": 150}]}]
    if rec:
        from pinball_decryptor.plugins.stern import cab_rec as CR
        with open(rec[0], "rb") as f, open(rec[1], encoding="utf-8") as g:
            meta = json.load(g)
            CR.save(project, meta["name"], meta["source"], meta["places"], f.read())
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"cab_shows": {"shows": shows}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(S43.LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "extract_input": S43.CARD, "extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    lights = lambda: webui_shot.state(url).get("lights") or {}  # noqa: E731
    shot = lambda n: os.path.join(out_dir, n)               # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport={"width": 1600, "height": 950}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "lights")
            deadline = time.time() + 300
            while time.time() < deadline:
                x = lights()
                if not x.get("reading") and x.get("songs") and (x.get("stock") or x.get("stock_why") or x.get("why")):
                    break
                time.sleep(1)
            time.sleep(3)
            for b in page.get_by_role("button", name="Got it").all():
                b.click()
            time.sleep(1)
            page.locator(".xl-edit .xl-grid .ss, .xl-edit .xl-grid [aria-haspopup]").first.click()
            time.sleep(1.5)
            page.screenshot(path=shot("%s_plays-with.png" % when))
            page.keyboard.press("Escape")
            time.sleep(0.5)
            page.locator(".xl-list-acts").get_by_role("button", name="Record").click()
            time.sleep(1)
            page.screenshot(path=shot("%s_record-menu.png" % when))
            page.keyboard.press("Escape")
            if rec:
                i = webui_shot.api(url, "lights.from_rec", meta["name"], "attract")
                print("show", i, flush=True)
                time.sleep(2)
                page.locator(".xl-list .xl-li").nth(1).click()
                time.sleep(2)
                page.get_by_role("button", name="Play", exact=True).first.click()
                time.sleep(4)
                page.screenshot(path=shot("after_attract-show.png"))
                S43._gif(page, shot("after_attract-show-motion.gif"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
