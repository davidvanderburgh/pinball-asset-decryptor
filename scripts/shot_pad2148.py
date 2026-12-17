"""PAD-2148 proof shots: the Spike 3 Multi-boot tab and its Edit image dialog (the Spike 2 extras on Spike 3).

    python scripts/shot_pad2148.py <out-dir> <prefix> <Spike 3 .raw> [<Spike 3 .raw> ...]

writes <out-dir>/<prefix>_multiboot.png (the Multi-boot tab on the Spike 3 platform with
the images named, the last one given a high-score table of its own) and
<prefix>_edit_image.png (the Edit image dialog of that image).  Before PAD-2148 a Spike 3
card offers no From SD card / Recover images / Compact build, no menu sound, no machine
volume, no settings tile and no settings of an image's own.  The server runs from
THIS tree against a scratch settings folder (the shot_pad980.py rig).
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import json, sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import multiboot_panel as mp
from pinball_decryptor.webui.tabs import multiboot as mbtab
from pinball_decryptor.webui import host
IMAGES = json.load(open(%(spec)r))
mbtab.multiboot_platform = lambda mfr: "s3"
_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    if not getattr(self, "_pad2148_done", False):
        self._pad2148_done = True
        self.set_platform("s3")
        for p in IMAGES:
            self.add_image(p)
        last = self._rows[-1]
        last.title, last.subtitle, last.hiscores = "POKEMON LE CUSTOM", "League rules", "custom"
        self._refresh_tree(select=len(self._rows) - 1)
    return _orig(self, *a, **k)
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''


def shoot(out_dir, prefix, images, wait):
    scratch = tempfile.mkdtemp(prefix="pad2148-")
    spec = os.path.join(scratch, "spec.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump(images, f)
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "spec": spec})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, host],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "multiboot")
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
                time.sleep(1)
            out = os.path.join(out_dir, "%s_multiboot.png" % prefix)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            # the Menu settings dialog: sounds, the machine's volume, the settings tile
            page.get_by_text("Menu settings", exact=False).first.click()
            time.sleep(wait)
            out = os.path.join(out_dir, "%s_menu_settings.png" % prefix)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            # ...and its lower half: the dialog's body scrolled to the bottom
            page.evaluate("""() => { for (const el of document.querySelectorAll('*')) {
                const cs = getComputedStyle(el);
                if ((cs.overflowY === 'auto' || cs.overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 20
                    && el.closest('[role=dialog], .modal, .dialog')) el.scrollTop = el.scrollHeight; } }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s_menu_settings_lower.png" % prefix)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            page.keyboard.press("Escape")
            time.sleep(1)
            # the Edit image dialog of the last image: a double-click on its row
            page.get_by_text("POKEMON LE CUSTOM", exact=True).last.dblclick()
            time.sleep(wait)
            out = os.path.join(out_dir, "%s_edit_image.png" % prefix)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    images = [os.path.abspath(p) for p in sys.argv[3:]]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, prefix, images, float(os.environ.get("PAD2148_WAIT", "3")))


if __name__ == "__main__":
    main()
