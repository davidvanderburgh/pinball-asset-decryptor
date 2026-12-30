"""PAD-2734 screenshots: Save machine logs on Select card, for a maker with a file box and one with a drive list.

    python scripts/shot_pad2734.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings.  The drive list is a stand-in: nothing on this PC is read as a drive.
"""
import json
import os
import runpy
import site
import sys
import tempfile
import time

W, H = 1400, 860
#: (maker, its drive mode, the name of the shot)
SCREENS = (("pb", False, "pinball-brothers"), ("jjp", True, "jjp-from-ssd"), ("spooky", False, "spooky"))


def serve(repo):
    sys.path.insert(0, repo)
    from pinball_decryptor.core import drives
    found = [drives.PhysicalDrive(device_path="\\\\.\\PHYSICALDRIVE9", model="USB SATA Adapter", size_bytes=240057409536,
                                  bus_type="USB"),
             drives.PhysicalDrive(device_path="\\\\.\\PHYSICALDRIVE8", model="Generic SD Reader", size_bytes=31914983424,
                                  bus_type="USB")]
    drives.list_physical_drives = lambda *a, **k: list(found)
    sys.argv = [os.path.join(repo, "Pinball Asset Decryptor.pyw")] + sys.argv[3:]
    runpy.run_path(sys.argv[0], run_name="__main__")


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import webui_shot
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="PAD-2734-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb", "manufacturers": {}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.abspath(__file__), "--serve", repo],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles.json")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            shot = lambda name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))   # noqa: E731
            for maker, ssd, name in SCREENS:
                api("ui.pick_manufacturer", maker)
                time.sleep(2)
                tip = page.get_by_text("Got it", exact=True)
                if tip.count():
                    tip.first.click()
                api("ui.select_tab", "card")
                if ssd:
                    api("extract.set_source", "ssd")
                time.sleep(3)
                shot(name)
                st = webui_shot.state(url)["extract"]
                print(maker, "read_card", st.get("read_card"), "card_logs", st.get("card_logs"), flush=True)
                if st.get("card_logs"):
                    api("extract.open_read_card", True)
                    time.sleep(3)
                    shot(name + "-dialog")
                    api("extract.rc_cancel")
                    time.sleep(1)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        serve(sys.argv[2])
    else:
        main()
