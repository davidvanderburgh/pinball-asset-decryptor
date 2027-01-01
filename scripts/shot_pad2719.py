"""PAD-2719 proof shots: Make a clip, on the Replace Video tab.

    python scripts/shot_pad2719.py <repo to run> <out dir> --prefix before|after [--only words|picture]

Serves <repo> on scratch settings with a scratch project of three clips and a picture drawn here.  Both: the row's
right-click menu.  After: the window as it asks, at work (and <out>/after_working-motion.gif) and done, the clip in its
slot, and a second clip from the drawn picture.  The clips are really made, with the files in the user's own cache."""
import io
import json
import math
import os
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402

RELS = ["video/Concert_Song.mov", "video/Album_Intro.mov", "video/Bonus_Total.mov"]
SECONDS = 5
WORDS = "A red sports car drives along a coast road at sunset, palm trees and hills behind it. The car drives fast, its wheels " \
        "spin, the palms sway in the wind."
STILL_WORDS = "A cartoon red car on a grey road by the sea at sunset, with palm trees and purple hills. The car drives along the road, its " \
              "wheels spin, the waves move."


def photo(path, w=2400, h=1350):
    """A red car on a coast road at sunset, hills and palms behind it."""
    from PIL import Image, ImageDraw, ImageFilter
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sky = Image.new("RGB", (1, h))
    for y in range(h):
        k = min(1, y / (h * .6))
        sky.putpixel((0, y), (int(40 + 215 * k), int(30 + 120 * k), int(100 - 10 * k)))
    im = sky.resize((w, h))
    d = ImageDraw.Draw(im)
    d.ellipse((w * .66, h * .28, w * .66 + 260, h * .28 + 260), fill=(255, 226, 140))
    for base, high, colour in ((.55, .17, (112, 62, 96)), (.58, .10, (70, 44, 82))):
        d.polygon([(0, h * .6)] + [(x, h * (base - high * abs(math.sin(x / w * 5 + high * 30)))) for x in range(0, w + 1, 12)]
                  + [(w, h * .6)], fill=colour)
    d.rectangle((0, h * .56, w, h * .70), fill=(38, 74, 120))
    for k in range(60):
        x, y = (k * 389) % w, h * (.57 + .12 * ((k * 7) % 11) / 11)
        d.line((x, y, x + 90, y), fill=(120, 130, 150), width=3)
    d.rectangle((0, h * .70, w, h), fill=(46, 44, 52))
    for x in range(-60, w, 340):
        d.polygon((x, h * .93, x + 180, h * .93, x + 165, h * .945, x - 15, h * .945), fill=(235, 225, 190))
    for x in (w * .07, w * .27, w * .86, w * .95):
        d.rectangle((x, h * .34, x + 22, h * .71), fill=(24, 20, 30))
        for a in range(0, 181, 30):
            d.line((x + 11, h * .34, x + 11 + 150 * math.cos(math.radians(a)), h * .39 - 90 * math.sin(math.radians(a))), fill=(24, 20, 30), width=20)
    im = im.filter(ImageFilter.GaussianBlur(3))                          # the background is a little out of focus
    d = ImageDraw.Draw(im)
    x, y = w * .29, h * .66
    d.ellipse((x - 20, y + 180, x + 1040, y + 262), fill=(22, 20, 26))
    d.polygon((x + 230, y + 14, x + 370, y - 160, x + 690, y - 160, x + 830, y + 14), fill=(150, 26, 34))
    d.polygon((x + 276, y + 8, x + 388, y - 136, x + 516, y - 136, x + 516, y + 8), fill=(160, 212, 230))
    d.polygon((x + 540, y + 8, x + 540, y - 136, x + 676, y - 136, x + 782, y + 8), fill=(150, 200, 220))
    d.rounded_rectangle((x, y, x + 1020, y + 180), 70, fill=(200, 30, 40))
    d.rounded_rectangle((x + 20, y + 22, x + 1000, y + 46), 12, fill=(238, 96, 96))
    d.line((x + 528, y + 20, x + 528, y + 160), fill=(120, 16, 26), width=6)
    d.rounded_rectangle((x + 560, y + 70, x + 640, y + 84), 6, fill=(235, 235, 235))
    d.ellipse((x + 950, y + 50, x + 1012, y + 104), fill=(255, 246, 200))
    d.rounded_rectangle((x + 4, y + 56, x + 40, y + 100), 10, fill=(255, 120, 60))
    for wx in (x + 220, x + 800):
        d.ellipse((wx - 98, y + 72, wx + 98, y + 268), fill=(16, 16, 18))
        d.ellipse((wx - 56, y + 114, wx + 56, y + 226), fill=(190, 194, 200))
        for a in range(5):
            q = a * 1.2566
            d.line((wx, y + 170, wx + 50 * math.cos(q), y + 170 + 50 * math.sin(q)), fill=(90, 94, 100), width=14)
    im.save(path)


def stock(path, k):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "gradients=s=720x540:d=%d:r=30:c0=0x203060:c1=0x%s:speed=0.05" % (SECONDS, ("804020", "206040", "602060")[k % 3])]
                   + (["-f", "lavfi", "-i", "sine=f=330:d=%d" % SECONDS, "-c:a", "pcm_s16le"] if k == 0 else [])
                   + ["-c:v", "prores_ks", "-profile:v", "1", path], check=True)


def record(page, path, seconds, clip=None):
    """The page, or the part *clip* of it, as a GIF at its real speed."""
    from PIL import Image
    grabs, began = [], time.time()
    while time.time() - began < seconds:
        due = began + len(grabs) / 15
        time.sleep(max(0, due - time.time()))
        at = time.time() - began
        grabs.append((at, page.screenshot(type="jpeg", quality=88, **({"clip": clip} if clip else {}))))
    ims = [Image.open(io.BytesIO(b)).convert("RGB") for _t, b in grabs]
    ims = [i.resize((800, round(i.height * 800 / i.width)), Image.LANCZOS).quantize(96, dither=0) for i in ims]
    times = [t for t, _b in grabs] + [seconds]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0, optimize=False,
                duration=[max(20, round((b - a) * 1000)) for a, b in zip(times, times[1:])])
    print("%s: %d frames, %.1f MB" % (os.path.basename(path), len(ims), os.path.getsize(path) / 1e6))


def after(page, out, shot, project, pick, only):
    modal = page.locator(".mkclip")
    box = lambda: page.locator(".mkclip").evaluate(                                         # noqa: E731
        "e => { const b = e.closest('.modal, .dialog, [role=dialog]').getBoundingClientRect(); return {x: b.x, y: b.y, width: b.width, height: b.height}; }")
    page.get_by_text("Make a clip…").last.click()
    page.wait_for_selector(".mkclip textarea", timeout=30000)
    time.sleep(1)
    shot("ask")
    for n, (what, words) in enumerate((("words", WORDS), ("picture", STILL_WORDS))):
        if only and what != only:
            page.get_by_role("button", name="Close").last.click()
            continue
        if n:
            page.locator(".vid-tbl").get_by_text(os.path.basename(RELS[1])).first.click(button="right")
            time.sleep(0.6)
            page.get_by_text("Make a clip…").last.click()
            page.wait_for_selector(".mkclip textarea", timeout=30000)
            pick()
            page.get_by_text("Start from a picture…").click()
            page.wait_for_selector(".mkclip-still img", timeout=30000)
        modal.locator("textarea").fill(words)
        time.sleep(1)
        shot("ask-" + what)
        page.locator("button", has_text="Make the clip").last.click()
        began = time.time()
        page.wait_for_function("() => { const i = document.querySelector('.mkclip .pbar i'); return i && parseFloat(i.style.width) >= 20; }", timeout=900000)
        time.sleep(1)
        shot("working-" + what)
        if not n:
            record(page, os.path.join(out, "after_working-motion.gif"), 6, box())
        page.wait_for_selector(".mkclip video", timeout=1800000)
        print(what, "took %.0f s" % (time.time() - began))
        time.sleep(3)
        shot("done-" + what)
        record(page, os.path.join(out, "after_done-%s-motion.gif" % what), 5, box())
        page.get_by_text("Use this clip").click()
        page.wait_for_selector(".mkclip", state="detached", timeout=120000)
        time.sleep(3)
        shot("made-" + what)
    print("made:", os.listdir(os.path.join(project, "Moving pictures")))


def main():
    if "--photo" in sys.argv:
        return photo(os.path.abspath(sys.argv[sys.argv.index("--photo") + 1]))
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2719-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "video"))
    for k, rel in enumerate(RELS):
        stock(os.path.join(project, rel), k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine", "Coast road.png")
    photo(mine)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    name = os.path.basename(RELS[0])
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
                                     ).new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "video")
            row = page.locator(".vid-tbl").get_by_text(name).first
            row.wait_for(timeout=30000)
            time.sleep(2)

            def shot(what):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, what)))

            def menu(pick):
                row.click(button="right")
                page.wait_for_selector("text=Choose replacement…")
                time.sleep(0.6)
                if pick:
                    page.get_by_text(pick).last.click()
            row.click()
            time.sleep(2)
            menu(None)
            shot("video-menu")
            if prefix == "after":
                only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
                after(page, out, shot, project, lambda: api("agent.use_files", [mine]), only)   # the picker takes this file
            print("page errors:", errors)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
