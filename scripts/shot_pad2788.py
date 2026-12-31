"""PAD-2788 proof shots: a boot menu tile whose picture fills it.

    python scripts/shot_pad2788.py <out-dir> <prefix> <picture folder>

writes <out-dir>/<prefix>_multiboot.png (the Multi-boot tab, Spike 3, four images each with
a picture) and <prefix>_edit.png (the Edit image dialog of the third).  The picture folder
holds wide0.png wide1.png tall2.png tall3.png, and tall2.gif when PAD2788_CLIP=1.  The images
are empty stand-ins, so nothing here can build a card.  PAD2788_FULL=1 ticks "Fill the whole
tile" on the last two; PAD2788_MENU=1 shoots <prefix>_menu_settings.png and <prefix>_background.png
(the drawn menu) instead, with the picture PAD2788_BACKDROP names behind it; PAD2788_RIG=1 lets the preview draw the menu with the real menu program.
PAD2788_SOUNDS=1 shoots <prefix>_menu_music.png (Menu settings, its Sounds) with PAD2788_SONG as
the background music; PAD2788_PLATFORM=stern shows a Spike 2 card instead of a Spike 3 one.
The server runs from THIS tree against a scratch settings folder.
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
SPEC = json.load(open(%(spec)r))
mbtab.multiboot_platform = lambda mfr: SPEC["platform"]
_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    if not getattr(self, "_pad2788_done", False):
        self._pad2788_done = True
        self.set_platform(SPEC["platform"])
        for s in SPEC["rows"]:
            self.add_image(s["path"])
            row = self._rows[-1]
            row.title, row.subtitle, row.art, row.anim = s["title"], s["sub"], s["art"], s["anim"]
            if s["full"]:
                row.full = True
        self._out_var.set(SPEC["out"])
        if SPEC["backdrop"]:
            self._backdrop_var.set(SPEC["backdrop"])
        if SPEC["song"] and hasattr(self, "_soundtrack_var"):
            self._soundtrack_var.set(SPEC["song"])
        self._refresh_tree(select=2)
    return _orig(self, *a, **k)
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''

NAMES = (("MASTER", "1.12.0"), ("NEW VEGAS", "1.12.0 - desert music"),
         ("TV SERIES", "1.12.0 - show clips"), ("FO3 / FO4", "1.11.0"))


def menu_shots(page, out_dir, prefix):
    page.get_by_text("Menu settings", exact=False).first.click(timeout=8000)
    time.sleep(2)
    # a nudge, so the preview draws the menu with the real menu program
    page.get_by_role("button", name="OK", exact=True).last.click()
    time.sleep(float(os.environ.get("PAD2788_DRAW", "45")))
    out = os.path.join(out_dir, "%s_background.png" % prefix)
    page.screenshot(path=out)
    print("shot", out, flush=True)
    page.get_by_text("Menu settings", exact=False).first.click(timeout=8000)
    time.sleep(2)
    out = os.path.join(out_dir, "%s_menu_settings.png" % prefix)
    page.screenshot(path=out)
    print("shot", out, flush=True)


def music_shot(page, out_dir, prefix):
    page.get_by_text("Menu settings", exact=False).first.click(timeout=8000)
    time.sleep(3)
    # the Sounds, or the end of the window on a platform that has none
    page.evaluate("""() => { const e = [...document.querySelectorAll('legend, label, div, span')]
        .filter(x => x.children.length === 0 && /^Move sound/.test(x.textContent)).pop();
        if (e) return e.scrollIntoView({block: 'center'});
        for (const d of document.querySelectorAll('*'))
            if (d.scrollHeight > d.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(d).overflowY)) d.scrollTop = 1e6; }""")
    time.sleep(1)
    out = os.path.join(out_dir, "%s_menu_music.png" % prefix)
    page.screenshot(path=out)
    print("shot", out, flush=True)


def shoot(out_dir, prefix, pics, wait):
    scratch = tempfile.mkdtemp(prefix="pad2788-", dir=os.environ.get("PAD2788_TMP") or None)
    rows, full, clip = [], os.environ.get("PAD2788_FULL") == "1", os.environ.get("PAD2788_CLIP") == "1"
    for i, (title, sub) in enumerate(NAMES):
        path = os.path.join(scratch, "fallout_le-1_1%d_0.Release.32G.sdcard.raw" % i)
        with open(path, "wb") as f:
            f.write(b"\0" * 4096)
        art = os.path.join(pics, "%s%d.png" % ("tall" if i > 1 else "wide", i))
        anim = os.path.join(pics, "tall2.gif") if clip and i == 2 else "none"
        rows.append({"path": path, "title": title, "sub": sub, "art": art, "anim": anim,
                     "full": full and i > 1})
    spec = os.path.join(scratch, "spec.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"rows": rows, "out": os.path.join(scratch, "out", "fallout_multi.raw"),
                   "backdrop": os.environ.get("PAD2788_BACKDROP", ""),
                   "song": os.environ.get("PAD2788_SONG", ""), "platform": os.environ.get("PAD2788_PLATFORM", "s3")}, f)
    os.makedirs(os.path.join(scratch, "out"))
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "spec": spec})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    if os.environ.get("PAD2788_RIG") == "1":
        env["PAD_UI_NO_RIG"] = ""           # webui_shot turns the tools off by itself
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, host], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "multiboot")
        time.sleep(4)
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
            if os.environ.get("PAD2788_SOUNDS") == "1":
                music_shot(page, out_dir, prefix)
                browser.close()
                return
            if os.environ.get("PAD2788_MENU") == "1":
                menu_shots(page, out_dir, prefix)
                browser.close()
                return
            out = os.path.join(out_dir, "%s_multiboot.png" % prefix)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            page.get_by_text("TV SERIES", exact=True).last.dblclick(timeout=8000)
            time.sleep(3)
            out = os.path.join(out_dir, "%s_edit.png" % prefix)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            if os.environ.get("PAD2788_RIG") == "1":
                # the drawing starts once something was edited: OK, wait for it, then a run of the clip
                page.get_by_role("button", name="OK", exact=True).click()
                over = page.locator(".mb-over")
                try:
                    over.first.wait_for(timeout=60000)
                except Exception as exc:                # noqa: BLE001
                    print("no layer over the clip:", str(exc)[:200], flush=True)
                time.sleep(3)
                out = os.path.join(out_dir, "%s_drawn.png" % prefix)
                page.screenshot(path=out)
                print("shot", out, flush=True)
                box = page.locator(".mb-clip-fill").first.locator("..").bounding_box()
                t0 = time.time()
                for k in range(12):
                    page.screenshot(path=os.path.join(out_dir, "%s_run%02d.png" % (prefix, k)), clip=box)
                print("12 frames in %.2f s" % (time.time() - t0), flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, prefix, os.path.abspath(sys.argv[3]), float(os.environ.get("PAD2788_WAIT", "3")))


if __name__ == "__main__":
    main()
