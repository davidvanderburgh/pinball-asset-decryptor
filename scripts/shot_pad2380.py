"""PAD-2380 proof shots: a Spike 3 test card's Send, the menu's TEST CARD entry, and the flash window's network tick.

    python scripts/shot_pad2380.py <repo to serve> <out_dir> <prefix> <Spike 3 card image> <project folder>

writes <prefix>_testcard-send.png, _multiboot-test-entry.png and _flash-dialog.png. The card image is only read (its
first 80 MB are enough: the partition table says what it is); the project is one whose Network tab has remote access
on. The machine is a made-up address no network has, and nothing is built, sent or flashed.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

HOST = r'''
import os, sys, threading, time
sys.path.insert(0, %(repo)r)
from pinball_decryptor.core import pad_ssh_key
pad_ssh_key.last_address = lambda: "192.0.2.10"
from pinball_decryptor.webui import host, multiboot_panel as mp
from pinball_decryptor.webui.tabs import multiboot as mbtab, write
mbtab.multiboot_platform = lambda mfr: "s3"
shown = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    if not getattr(self, "_pad2380_done", False):
        self._pad2380_done = True
        self.set_platform("s3")
        if hasattr(self, "_test_entry_var"):
            self._test_entry_var.set(True)
    return shown(self, *a, **k)
mp.WebMultibootPanel.on_shown = on_shown
first = write.WriteTab.__init__
def init(self, *a, **k):
    first(self, *a, **k)
    def wait():
        while not os.path.isfile(%(flag)r):
            time.sleep(0.2)
        self.ctx.loop.post(lambda: self._open_flash_dialog(initial_image=%(card)r, opened_file=True))
    threading.Thread(target=wait, daemon=True).start()
write.WriteTab.__init__ = init
sys.exit(host.main(sys.argv[1:]))
'''


def main():
    repo, out_dir, prefix, card, project = sys.argv[1:6]
    repo, out_dir, card, project = (os.path.abspath(p) for p in (repo, out_dir, card, project))
    os.makedirs(out_dir, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright

    scratch = tempfile.mkdtemp(prefix="pad2380-")
    flag, launcher = os.path.join(scratch, "flash"), os.path.join(scratch, "host2380.py")
    settings, cfg = os.path.join(scratch, "settings.json"), os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfg, exist_ok=True)
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": repo, "flag": flag, "card": card})
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    with open(os.path.join(cfg, "testcard.json"), "w", encoding="utf-8") as f:
        json.dump({"items": [], "source": card, "out": "", "network": {"ssh": True}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 900})
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.set_era", "spike3")

            def shoot(name, words=None, hover=None):
                for label in ("Got it", "Hide log"):
                    b = page.get_by_role("button", name=label)
                    if b.count() and b.first.is_visible():
                        b.first.click()
                        time.sleep(0.4)
                if words:
                    at = page.get_by_text(words, exact=False)
                    if at.count():
                        at.last.evaluate("e => e.scrollIntoView({block: 'center'})")
                    else:
                        print(prefix, name, "has no", repr(words), flush=True)
                        last = page.get_by_text("Start the network while", exact=False)
                        if last.count():        # the window's last box in the older app: show there is nothing below
                            last.last.evaluate("e => e.scrollIntoView({block: 'start'})")
                if hover:
                    b = page.get_by_role("button", name=hover).first
                    print(prefix, hover, "enabled:", b.is_enabled(), flush=True)
                    b.hover(force=True)
                time.sleep(1.2)
                page.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (prefix, name)))

            webui_shot.api(url, "ui.select_tab", "testcard")
            time.sleep(4)
            shoot("testcard-send", "Made from:", "Send to machine")
            webui_shot.api(url, "ui.select_tab", "multiboot")
            time.sleep(4)
            page.get_by_role("button", name="Menu settings").first.click()
            time.sleep(2)
            shoot("multiboot-test-entry", "Add a TEST CARD entry")
            page.keyboard.press("Escape")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(2)
            open(flag, "w").close()
            time.sleep(4)
            shoot("flash-dialog", "Keep my network settings")
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
