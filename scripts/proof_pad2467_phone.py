"""PAD-2467 emulator proof, the phone: a phone-size browser on the real page types the names, and clears them later.

    python scripts/proof_pad2467_phone.py <port> <out dir> Ann Bob ...

Waits for the server, types and saves, then clears the names when <out dir>/clear appears; ends at <out dir>/done."""
import os
import sys
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

port, out, names = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
url = "http://127.0.0.1:%d/p" % port
end = time.time() + 5400


def until(ok):
    while not ok():
        if time.time() > end:
            sys.exit("gave up")
        time.sleep(0.5)


def up():
    try:
        return urllib.request.urlopen(url, timeout=3).status == 200
    except (urllib.error.URLError, OSError):
        return False


until(up)
with sync_playwright() as p:
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.goto(url + "#k=proof" + "z" * 20)
    page.wait_for_selector("#names-boxes input", state="visible")
    for box, name in zip(page.query_selector_all("#names-boxes input"), names):
        box.fill(name)
    page.click("#names-save")
    time.sleep(1.5)
    page.screenshot(path=os.path.join(out, "phone_typed.png"))
    print("typed", flush=True)
    until(lambda: os.path.exists(os.path.join(out, "shot")) or os.path.exists(os.path.join(out, "done")))
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "phone_playing.png"))
    until(lambda: os.path.exists(os.path.join(out, "clear")) or os.path.exists(os.path.join(out, "done")))
    page.click("#names-clear")
    if page.is_enabled("#names-save"):
        page.click("#names-save")
    time.sleep(1)
    print("cleared", flush=True)
