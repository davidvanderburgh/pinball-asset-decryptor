"""PAD-2794 proof shots: the boot menu of a Stern Spike 1 and a Chicago Gaming card, with its sounds.

    python scripts/shot_pad2794.py <out-dir> <before|after>

writes <prefix>_multiboot-<s1|cgc>.png (the Multi-boot tab) and <prefix>_menu-settings-<s1|cgc>.png
(Menu settings).  The images are empty stand-ins, so nothing here can build a card.  The server runs
from THIS tree against a scratch settings folder.
"""

import json
import os
import site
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
SPEC = json.load(open(%(spec)r))
mbtab.multiboot_platform = lambda mfr: SPEC["platform"]
_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    if not getattr(self, "_shot_done", False):
        self._shot_done = True
        self.set_platform(SPEC["platform"])
        for s in SPEC["rows"]:
            self.add_image(s["path"])
            row = self._rows[-1]
            row.title, row.subtitle = s["title"], s["sub"]
        self._out_var.set(SPEC["out"])
        self._soundtrack_var.set(SPEC["song"])
        self._refresh_tree(select=1)
    return _orig(self, *a, **k)
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''

CASES = {
    "s1": ("stern", (("GOT_LE-1_37.iso", "GOT LE", "Version 1.37"), ("GOT_LE-1_37-mine.iso", "GOT LE", "My music"))),
    "cgc": ("cgc", (("MedievalMadness300Installer.img", "MEDIEVAL MADNESS", "Version 3.00"),
                    ("MedievalMadness300-mine.img", "MEDIEVAL MADNESS", "My callouts"))),
}


def shoot(out_dir, prefix, key):
    maker, games = CASES[key]
    scratch = tempfile.mkdtemp(prefix="pad2794-", dir="C:/tmp/PAD-2794")
    rows = []
    for name, title, sub in games:
        path = os.path.join(scratch, name)
        with open(path, "wb") as f:
            f.write(b"\0" * 4096)
        rows.append({"path": path, "title": title, "sub": sub})
    spec, host = os.path.join(scratch, "spec.json"), os.path.join(scratch, "host.py")
    settings = os.path.join(scratch, "settings.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "out": os.path.join(scratch, "multi.img"), "platform": key,
                   "song": os.path.join(scratch, "menu theme.mp3")}, f)
    with open(os.path.join(scratch, "menu theme.mp3"), "wb") as f:
        f.write(b"\0" * 64)
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "spec": spec})
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    env = {"PYTHONPATH": site.getusersitepackages(),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, host], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", maker)
        webui_shot.api(url, "ui.select_tab", "multiboot")
        time.sleep(3)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
                time.sleep(1)
            page.screenshot(path=os.path.join(out_dir, "%s_multiboot-%s.png" % (prefix, key)))
            page.get_by_text("Menu settings", exact=False).first.click(timeout=8000)
            time.sleep(2)
            page.screenshot(path=os.path.join(out_dir, "%s_menu-settings-%s.png" % (prefix, key)))
            print("shot", prefix, key, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    os.makedirs(sys.argv[1], exist_ok=True)
    for k in sys.argv[3:] or sorted(CASES):
        shoot(os.path.abspath(sys.argv[1]), sys.argv[2], k)
