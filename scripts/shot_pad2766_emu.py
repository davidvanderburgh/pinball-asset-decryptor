"""PAD-2766 proof shots: the emulator's "Make sharper videos" job on the Emulate tab.

    python scripts/shot_pad2766_emu.py <repo to run> <out dir> <card image> [--prefix before|after] [--seconds 30] [--era spike3]

Reads <card image> in place (read only), sets Sharper picture to 1080p (4K for a Spike 3 card, whose screen is
1080p already; opened with the key the app keeps for you), starts the job for real on this PC's graphics card
and stops it after --seconds.  The copies go to a scratch store that is deleted; no game is started.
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
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER  # noqa: E402
from shot_pad2766 import Reel, arg  # noqa: E402


def main():
    repo, out, card = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix, seconds = arg("--prefix", "after"), float(arg("--seconds", "30"))
    era = arg("--era", "spike2")
    shot = "emulate-job" if era == "spike2" else "emulate-job-" + era
    scratch = tempfile.mkdtemp(prefix="PAD-2766-emu-")
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card}, f)
    home = os.path.join(scratch, "home")
    os.makedirs(home)
    _proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PAD_HD_VIDEOS": os.path.join(scratch, "store"), "USERPROFILE": home, "HOME": home,
        "PAD_SPIKE3_KEYFILE": os.path.expanduser("~/.pad/spike3_padkeys.json")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    errors = []
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": 1500, "height": 1100})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", era)
            api("ui.select_tab", "emulate")
            time.sleep(1)
            api("ui.set", "emulate", "card", card)
            box = page.locator(".emu-hdv")
            box.wait_for(timeout=30000)
            print("size:", api("emulate.hdv_size", "1080" if era == "spike2" else "2160"))
            make = box.get_by_role("button", name="Make sharper videos")
            t0 = time.time()
            while time.time() - t0 < 200 and not (make.count() and make.is_enabled()):
                if "Unlock this card" in box.inner_text():
                    raise SystemExit("the card's key was not found")
                page.wait_for_timeout(300)
            print("listed in %.0f s:" % (time.time() - t0), box.locator("span.small.muted").last.inner_text())
            box.scroll_into_view_if_needed()
            make.click()
            page.get_by_role("button", name="Yes", exact=True).click()
            page.wait_for_timeout(1500)
            page.evaluate("document.querySelector('.emu-hdv').scrollIntoView({block: 'center'})")
            page.wait_for_timeout(300)
            r = box.bounding_box()
            rec = Reel(page, {"x": r["x"] - 12, "y": r["y"] - 8, "width": r["width"] + 24, "height": r["height"] + 90}) if prefix == "after" else None
            t0, said = time.time(), ""
            while time.time() - t0 < seconds:
                page.wait_for_timeout(1000)
                now = box.locator("span.small.muted").last.inner_text()
                if now != said:
                    said = now
                    print("%4.1f" % (time.time() - t0), now)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, shot)))
            if rec:
                rec.save(os.path.join(out, "after_%s-motion.gif" % shot), 700)
            box.get_by_role("button", name="Stop").click()
            page.wait_for_timeout(4000)
            print("after Stop:", box.locator("span.small.muted").last.inner_text(), "| film on page:", page.locator(".sharp-job").count())
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)
    print("page errors:", errors or "none")


if __name__ == "__main__":
    main()
