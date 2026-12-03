r"""PAD-1843 proof shots: the Attract tab's text cards and photo slides, with the look editor (font, colours,
background, pictures turned, cropped and several on one slide).

    python scripts/shot_pad1843.py <app tree> <out dir> <before|after> [--card NAME]

A scratch project made from the library card (Godzilla LE 1.16), its record seeded with a text card and a photo slide
of two pictures (Windows' own wallpapers stand in for the owner's photos), served by <app tree>. Shots, in <out dir>:
``<stage>_attract.png`` (the items in the attract list), ``<stage>_text_card.png`` and ``<stage>_photo_slide.png``
(after: each item's look editor open; before: the list rows, which had no editor).
"""
import glob
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LIB = r"D:\Pinball\images\Stern\spike2"
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core import preview
preview.enabled = lambda feature: True
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _fonts():
    """A display font of Windows' own for the styled text card (the first that is there)."""
    for n in ("impact.ttf", "BAUHS93.TTF", "ariblk.ttf", "arialbd.ttf"):
        p = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", n)
        if os.path.isfile(p):
            return p
    return ""


def main():
    repo = os.path.abspath(sys.argv[1])
    outdir = os.path.abspath(sys.argv[2])
    stage = sys.argv[3]
    os.makedirs(outdir, exist_ok=True)
    card = os.path.join(LIB, _arg("--card", "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"))
    scratch = tempfile.mkdtemp(prefix="pad1843-")
    project = os.path.join(scratch, "project")
    photos = os.path.join(scratch, "photos")
    os.makedirs(project)
    os.makedirs(photos)
    walls = sorted(glob.glob(r"C:\Windows\Web\Wallpaper\Theme*\*.jpg"))
    names = ["Tokyo at night.jpg", "On set.jpg", "Poster.jpg"]
    for n, src in zip(names, walls[:1] + walls[4:5] + walls[2:3]):
        shutil.copyfile(src, os.path.join(photos, n))
    ph = [os.path.join(photos, n) for n in names]
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"attract_items": {"items": [
            {"kind": "text", "entry": 0, "where": "after", "seconds": 6,
             "text": "GODZILLA\nKING OF THE MONSTERS",
             "look": {"font": _fonts(), "color": "#ffd000", "bg": "#3a0000", "place": "bottom", "size": "medium",
                      "pics": [{"file": ph[2], "fill": True}]}},
            {"kind": "photo", "entry": 0, "where": "after", "seconds": 6, "file": ph[0],
             "look": {"bg": "#101010", "pics": [{"file": ph[0], "crop": [10, 0, 10, 0]},
                                                {"file": ph[1], "turn": 90}]}}],
            "champions": True}}, f)
    launcher = os.path.join(scratch, "launch1843.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {
                       "extract_input": card, "write_original": card,
                       "extract_output": project, "write_assets": project,
                       "write_output": scratch}}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(2)
            webui_shot.api(url, "ui.select_tab", "attract")
            for _ in range(120):                 # the card's program read
                time.sleep(1)
                if page.locator(".at-seq").count() or "Nothing to edit here" in page.inner_text("body"):
                    break
            time.sleep(2)
            if not page.locator(".at-seq").count():
                page.screenshot(path=os.path.join(outdir, "%s_nolist.png" % stage))
                raise SystemExit("no attract list: " + page.inner_text("body")[-600:])
            seq = page.locator(".at-seq").first
            seq.scroll_into_view_if_needed()
            time.sleep(0.5)
            page.screenshot(path=os.path.join(outdir, "%s_attract.png" % stage))
            for shot, row in (("text_card", ".at-item:has(textarea)"), ("photo_slide", ".at-item:has(.at-name)")):
                item = page.locator(".at-seq " + row).first
                look = item.locator(".at-look")
                if look.count():
                    look.click()
                    page.wait_for_selector(".at-look-modal img", timeout=30000)
                    time.sleep(1.5)
                    for line in page.locator(".at-look-modal").inner_text().splitlines()[:40]:
                        print("modal:", line.strip()[:160], flush=True)
                    page.screenshot(path=os.path.join(outdir, "%s_%s.png" % (stage, shot)))
                    page.keyboard.press("Escape")
                    time.sleep(0.8)
                else:
                    item.scroll_into_view_if_needed()
                    page.screenshot(path=os.path.join(outdir, "%s_%s.png" % (stage, shot)))
            print("shots in", outdir, "| page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
