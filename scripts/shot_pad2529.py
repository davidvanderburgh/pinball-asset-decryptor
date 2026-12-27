"""PAD-2529's pictures: the Network tab on a Jersey Jack and a Chicago Gaming game, and its Room lights page.

    python scripts/shot_pad2529.py <repo> <out-dir> <a Jersey Jack .iso> [--prefix before]

<repo> is the code to photograph.  Settings, project and mode folder are throwaway; the light is tests/wled_stand_in.py."""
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


def shoot(p, repo, out, prefix, maker, image):
    scratch = tempfile.mkdtemp(prefix="pad2529-")
    proj = os.path.join(scratch, "Monster Bash")
    if maker == "cgc":
        os.makedirs(os.path.join(proj, "mbdata"))
    own = {"extract_input": image} if image else {"extract_output": proj, "write_assets": proj}
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker, "manufacturers": {maker: own}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_JJP_MODES_DIR": os.path.join(scratch, "modes")})
    strip = Wled()
    strip.start()
    try:
        browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
        page = browser.new_context(viewport=VIEW, reduced_motion="reduce").new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        webui_shot.api(url, "ui.pick_manufacturer", maker)
        if image:
            webui_shot.api(url, "ui.set", "extract", "input", image)
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(6)
        webui_shot.api(url, "ui.select_tab", "network")
        webui_shot.api(url, "network.open_sub", "")
        time.sleep(2)
        hint = page.get_by_role("button", name="Got it")
        if hint.count():
            hint.first.click()

        def shot(name):
            page.mouse.move(2, 2)
            time.sleep(0.6)
            page.screenshot(path=os.path.join(out, "%s_%s-%s.png" % (prefix, maker, name)))

        shot("network-tab")
        if prefix != "before":
            webui_shot.api(url, "network.open_sub", "lights")
            time.sleep(1)
            page.get_by_placeholder("192.168.1.50").fill(strip.address)
            page.get_by_role("button", name="Add", exact=True).last.click()
            time.sleep(4)
            shot("room-lights")
            print(maker, json.dumps(webui_shot.state(url)["network"]["lights"])[:700])
        print("errors", errors)
        browser.close()
    finally:
        strip.stop()
        proc.kill()


def main():
    repo, out, iso = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        shoot(p, repo, out, prefix, "jjp", iso)
        shoot(p, repo, out, prefix, "cgc", "")


main()
