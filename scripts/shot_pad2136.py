"""PAD-2136 screenshots: the Attract tab on a JJP, a Spooky and a Pinball Brothers card.

    python scripts/shot_pad2136.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings and scratch mode folders, picks each maker's card and opens the
Attract tab (or the Make group, before the tab was on these makers' rails). After: three items are added through
the tab's own calls (a picture, a text card, a clip) and the gap set, so the shot shows the list as the person
builds it. Shoots <prefix>_attract_jjp.png, <prefix>_attract_spooky.png and <prefix>_attract_pb.png.

Nothing is written to a card.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

CARDS = (
    ("jjp", "jjp", r"D:\Pinball\images\JJP\Godfather-v02.03.iso"),
    ("spooky", "spooky", r"D:\Pinball\images\Spooky\rm-gamecode-20220902.pkg"),
    ("pb", "pb", r"D:\Pinball\images\Pinball Brothers\pbq0210G.upd"),
)
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(r"C:\Users\david\Documents\development\pad-triage\work\artifacts\PAD-2136", "samples")


def make_samples():
    """A photo and a short clip of our own (no game's art) for the shots."""
    os.makedirs(SAMPLE, exist_ok=True)
    pic = os.path.join(SAMPLE, "arcade_night.png")
    if not os.path.isfile(pic):
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (1280, 720), (20, 24, 60))
        d = ImageDraw.Draw(im)
        for k in range(12):
            d.ellipse((80 + k * 95, 300 - k * 12, 180 + k * 95, 400 - k * 12), fill=(240, 80 + k * 14, 160 - k * 10))
        im.save(pic)
    clip = os.path.join(SAMPLE, "our_team.mp4")
    if not os.path.isfile(clip):
        import subprocess
        sys.path.insert(0, HERE)
        from pinball_decryptor.core import audio
        subprocess.run([audio.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=size=1280x720:rate=30:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", clip],
                       check=True)


def fill(api, maker):
    """After: a picture, a text card and a clip, through the tab's calls."""
    import glob
    make_samples()
    pics = sorted(glob.glob(os.path.join(SAMPLE, "*.png")))
    clips = sorted(glob.glob(os.path.join(SAMPLE, "*.mp4")))
    if pics:
        print("add pic", api("attract.mk_add_files", [pics[0]]), flush=True)
    print("add text", api("attract.mk_add_text", "WELCOME TO|THE ARCADE"), flush=True)
    if clips:
        print("add clip", api("attract.mk_add_files", [clips[0]]), flush=True)
    print("every", api("attract.mk_set_every", 45), flush=True)


def shoot_one(repo, out, prefix, maker, tag, card, pw):
    scratch = tempfile.mkdtemp(prefix="pad2136-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp_modes"),
                   "PAD_SPOOKY_MODES_DIR": os.path.join(scratch, "spooky_modes"),
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", maker)
        api("ui.set", "extract", "input", card)
        api("ui.select_tab", "modes")
        time.sleep(6)
        api("ui.select_tab", "attract")
        time.sleep(3)
        print(tag, "mk:", json.dumps((webui_shot.state(url).get("attract") or {}).get("mk"))[:400], flush=True)
        if prefix == "after":
            fill(api, maker)
            time.sleep(1)
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                             " } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(5)
        page.screenshot(path=os.path.join(out, "%s_attract_%s.png" % (prefix, tag)))
        body = page.locator("body").inner_text()
        for line in body.splitlines():
            if any(w in line.lower() for w in ("attract", "photo", "picture", "clip", "text card", "seconds")):
                print(tag, ":", line[:200], flush=True)
        print(tag, "page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for maker, tag, card in CARDS:
            if not only or only == tag:
                shoot_one(repo, out, prefix, maker, tag, card, pw)
    print("shots in", out, flush=True)


if __name__ == "__main__":
    main()
