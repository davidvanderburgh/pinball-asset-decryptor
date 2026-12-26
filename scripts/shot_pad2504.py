"""PAD-2504 screenshots: Flash for a Spooky pinHeck game, and direct card access on Chicago Gaming.

    python scripts/shot_pad2504.py <repo> <out dir> <pinHeck update zip> <CGC image> [--prefix before|after]

Serves the app from <repo> on scratch settings. The drive list is a stand-in: one card reader whose
device is the CGC image, so nothing on this PC is read as a drive. Nothing is written to a card.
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
    drive = drives.PhysicalDrive(device_path=card, model="Generic SD Reader", size_bytes=15931539456,
                                 bus_type="USB")
    drives.list_physical_drives = lambda *a, **k: [drive]
    sys.argv = [os.path.join(repo, "Pinball Asset Decryptor.pyw")] + sys.argv[4:]
    runpy.run_path(sys.argv[0], run_name="__main__")


def project(scratch, name):
    folder = os.path.join(scratch, name)
    os.makedirs(folder)
    with open(os.path.join(folder, ".checksums.md5"), "w", encoding="utf-8"):
        pass
    return folder


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import webui_shot
    repo, out, zipped, card = (os.path.abspath(a) for a in sys.argv[1:5])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    for key, original in (("spooky", zipped), ("cgc", card)):
        scratch = tempfile.mkdtemp(prefix="pad2504-")
        folder = project(scratch, "My project")
        settings = os.path.join(scratch, "settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"disclaimer_accepted": True, "last_manufacturer": key, "manufacturers": {key: {
                "extract_input": original, "write_upd": original, "extract_output": folder,
                "write_assets": folder}}}, f)
        proc, url = webui_shot.start_server(
            settings, scratch, app_cmd=[sys.executable, os.path.abspath(__file__), "--serve", repo, card],
            extra_env={"PYTHONPATH": site.getusersitepackages(),
                       "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                       "PAD_TITLE_CACHE": os.path.join(scratch, "titles.json")})
        api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge")
                page = browser.new_page(viewport={"width": W, "height": H})
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                api("ui.pick_manufacturer", key)
                time.sleep(2)
                shot = lambda name: page.screenshot(path=os.path.join(          # noqa: E731
                    out, "%s_%s-%s.png" % (prefix, key, name)))

                def calm():
                    tip = page.get_by_text("Got it", exact=True)
                    if tip.count():
                        tip.first.click()
                    time.sleep(1)
                calm()
                st = webui_shot.state(url)
                w = st["write"]
                print(key, "| original:", w.get("upd") or w.get("write_upd"), "| button:", w["primary_label"],
                      "| flash:", w["flash"], "| direct:", w["direct"], flush=True)
                api("ui.select_tab", "card")
                calm()
                shot("select-card")
                if key == "cgc" and w["direct"]:
                    api("extract.set_source", "ssd")
                    calm()
                    shot("select-card-direct")
                    api("extract.set_source", "iso")
                api("ui.select_tab", "write")
                calm()
                shot("write")
                if key == "cgc" and w["direct"]:
                    api("write.set_source", "ssd")
                    calm()
                    shot("write-direct")
                if key == "spooky" and w["flash"]:
                    api("write.primary")
                    time.sleep(3)
                    shot("flash-dialog")
                print("page errors:", errors, flush=True)
                browser.close()
        finally:
            proc.terminate()


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        serve(sys.argv[2], sys.argv[3])
    else:
        main()
