"""PAD-1915 proof shot: the dialog a Send to the machine shows when the build doesn't fit its game partition.

    python scripts/shot_pad1915.py <repo to run> <out dir> --prefix before|after

Serves <repo> on a COPY of the saved settings, with the stand-in machine of scripts/shot_pad1915_hook (a one-game
Godzilla card on a 32 GB SD card, 6.4 GB game partition with 0.8 GB free), and sends the Godzilla V2.3 Kaiju
Edition build to it from the app: <prefix>_send_no_room.png is the dialog that comes up.
"""
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1500, 900
CARD = r"D:\Pinball\images\Stern\spike2\Godzilla Premium 1.16 Heisei Custom V1.5 Standard Edition.raw"
IMAGE = os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\Godzilla Premium 1.16 Heisei Custom V2.3 Kaiju Edition (1).raw")


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    webui_shot.REPO = repo
    scratch = tempfile.mkdtemp(prefix="pad1915-")
    hook = os.path.join(HERE, "shot_pad1915_hook")
    env = {"PYTHONPATH": os.pathsep.join([hook, repo, site.getusersitepackages()]), "PAD1915_CARD": CARD}
    proc, url = webui_shot.start_server(os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json"), scratch,
                                        extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            page.add_init_script("try { localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            print("send:", api("ui.call_back", "on_send_image", IMAGE, "192.168.1.50"), flush=True)
            box = page.get_by_role("button", name=re.compile("^(OK|Yes)$")).last
            try:
                box.wait_for(timeout=40000)
            except Exception:
                page.screenshot(path=os.path.join(out, "%s_debug.png" % prefix))
                print("no dialog; page says:", page.locator("body").inner_text()[-2500:].encode(
                    "ascii", "replace").decode(), flush=True)
                raise
            time.sleep(1.5)
            page.screenshot(path=os.path.join(out, "%s_send_no_room.png" % prefix))
            browser.close()
    finally:
        proc.terminate()
    print("server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
