"""PAD-2385 screenshots: a Stern Spike 1 card in the Partition Explorer and in Extract's card reader row.

    python scripts/shot_pad2385.py <repo> <out dir> <Spike 1 card image> [--prefix before|after]

Serves the app from <repo> on scratch settings (Stern, the Spike 1 era). The drive list is a stand-in: one 4 GB
card reader whose device is the card image, so nothing on this PC is read as a drive. The card is only read.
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
    scratch = tempfile.mkdtemp(prefix="pad2385-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {}}}, f)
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
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike1")
            time.sleep(2)
            tip = page.get_by_text("Got it", exact=True)
            if tip.count():
                tip.first.click()
            shown = {t["ns"]: t["label"] for t in webui_shot.state(url)["shell"]["tabs"] if t["visible"]}
            print("visible tabs:", ", ".join(shown.values()), flush=True)
            api("ui.select_tab", "extract")
            api("extract.set_source", "ssd")
            time.sleep(4)
            st = webui_shot.state(url)["extract"]
            print("card row:", st.get("direct"), "| card line:", st.get("card_line"), flush=True)
            page.screenshot(path=os.path.join(out, prefix + "_spike1-card-reader.png"))
            api("ui.select_tab", next(ns for ns, label in shown.items() if label == "Select card"))
            time.sleep(2)
            page.screenshot(path=os.path.join(out, prefix + "_spike1-select-card.png"))
            if "partitions" in shown:
                api("extract.set_source", "iso")
                api("ui.select_tab", "partitions")
                api("partitions.open_image", card)
                time.sleep(3)
                pst = webui_shot.state(url)["partitions"]
                labels = [x if isinstance(x, str) else x.get("label", str(x)) for x in pst["parts"]]
                print("partitions:", labels, flush=True)
                games = [x for x in labels if x.startswith("sda6")]
                if games:
                    api("partitions.select_partition", games[0])
                    time.sleep(3)
                for path in ("/GOT_LE", "/GOT_LE/image.bin"):
                    try:
                        api("partitions.toggle" if path == "/GOT_LE" else "partitions.select", path)
                    except Exception as e:                          # noqa: BLE001
                        print("tree:", e, flush=True)
                    time.sleep(2)
            page.screenshot(path=os.path.join(out, prefix + "_spike1-partition-explorer.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        serve(sys.argv[2], sys.argv[3])
    else:
        main()
