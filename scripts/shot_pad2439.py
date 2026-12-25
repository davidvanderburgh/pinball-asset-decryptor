"""PAD-2439 screenshots: a Rob Zombie SD card in the Partition Explorer, and Save card as image on Select card.

    python scripts/shot_pad2439.py <repo> <out dir> <Rob Zombie card image> [--prefix before|after]

Serves the app from <repo> on scratch settings (Spooky). The drive list is a stand-in: one card reader
whose device is the card image, so nothing on this PC is read as a drive. The card is only read.
"""
import json
import os
import runpy
import site
import sys
import tempfile
import time

W, H = 1500, 950


def serve(repo, card):
    """The app from *repo* with the stand-in drive list."""
    sys.path.insert(0, repo)
    from pinball_decryptor.core import drives
    drive = drives.PhysicalDrive(device_path=card, model="Generic SD Reader", size_bytes=os.path.getsize(card),
                                 bus_type="USB")
    drives.list_physical_drives = lambda *a, **k: [drive]
    sys.argv = [os.path.join(repo, "Pinball Asset Decryptor.pyw")] + sys.argv[4:]
    runpy.run_path(sys.argv[0], run_name="__main__")


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import webui_shot
    repo, out, card = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2439-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky", "manufacturers": {"spooky": {}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.abspath(__file__), "--serve", repo, card],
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
            api("ui.pick_manufacturer", "spooky")
            time.sleep(2)
            tip = page.get_by_text("Got it", exact=True)
            if tip.count():
                tip.first.click()
            shown = {t["ns"]: t["label"] for t in webui_shot.state(url)["shell"]["tabs"] if t["visible"]}
            print("visible tabs:", ", ".join(shown.values()), flush=True)
            shot = lambda name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))   # noqa: E731
            api("ui.select_tab", "card")
            time.sleep(1)
            shot("select-card")
            if webui_shot.state(url)["extract"].get("read_card"):
                api("extract.open_read_card")
                time.sleep(4)
                print("save to:", webui_shot.state(url)["extract"].get("rc_image"), flush=True)
                shot("save-card")
                api("extract.rc_cancel")
                time.sleep(1)
            if "partitions" in shown:       # before: the FAT row was greyed out
                api("ui.select_tab", "partitions")
                try:
                    api("partitions.open_image", card)
                except OSError:             # before: it waits on a message box
                    shot("partitions")
                    return
                time.sleep(3)
                pst = webui_shot.state(url)["partitions"]
                print("partitions:", [x["label"] for x in pst["parts"]], "| shown:", pst.get("part"), flush=True)
                for path in ("/DMD", "/DMD/_DA"):
                    try:
                        api("partitions.toggle", path)
                    except Exception as e:                          # noqa: BLE001
                        print("tree:", e, flush=True)
                    time.sleep(1)
                shot("partitions")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        serve(sys.argv[2], sys.argv[3])
    else:
        main()
