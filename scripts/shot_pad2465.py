"""PAD-2465's pictures: the Network tab's own page and its Room lights page, with two stand-in lights on it.

    python scripts/shot_pad2465.py <repo> <out-dir> [--prefix before]

<repo> is the code to photograph (an export of the old code for the before picture, which has the tab's own page only).
The project is a throwaway one, and the lights are tests/wled_stand_in.py on this computer."""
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
from tests.wled_stand_in import Wled                           # noqa: E402

VIEW = {"width": 1360, "height": 1000}


def main():
    repo, out = os.path.abspath(sys.argv[1]), sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="pad2465-")
    proj = os.path.join(scratch, "Godzilla")
    os.makedirs(proj)
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": os.path.join(proj, "godzilla_le-1_16_0.raw"), "input_name": "godzilla_le-1_16_0.raw"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": proj, "write_assets": proj}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    strip = Wled()
    strip.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_context(viewport=VIEW, reduced_motion="reduce").new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: m.type == "error" and errors.append(m.text))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "network")
            webui_shot.api(url, "network.open_sub", "")
            time.sleep(2)
            hint = page.get_by_role("button", name="Got it")
            if hint.count():
                hint.first.click()

            def shot(name):
                page.mouse.move(2, 2)
                time.sleep(0.6)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            shot("network-tab")
            if prefix != "before":
                webui_shot.api(url, "network.open_sub", "lights")
                time.sleep(1)
                shot("room-lights-empty")
                box = page.get_by_placeholder("192.168.1.50")
                box.fill(strip.address)
                page.get_by_role("button", name="Add", exact=True).last.click()
                time.sleep(2.5)
                page.get_by_text("Home Assistant", exact=True).first.click()
                page.get_by_placeholder("192.168.1.10:8123").fill("127.0.0.1:1")
                page.get_by_placeholder("light.living_room").last.fill("light.game_room, light.shelf")
                page.get_by_role("button", name="Add", exact=True).last.click()
                time.sleep(6)
                shot("room-lights")
                print("lights", json.dumps(webui_shot.state(url)["network"]["lights"])[:1500])
                page.get_by_role("button", name="Try").nth(2).click()
                time.sleep(8)
                print("strip", json.dumps(strip.changes)[:1200], strip.bad)
            print("errors", errors)
            browser.close()
    finally:
        strip.stop()
        proc.kill()


main()
