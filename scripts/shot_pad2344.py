"""PAD-2344 proof shots: Use part of a clip, on the Replace Video tab.

    python scripts/shot_pad2344.py <repo to run> <out dir> --prefix before|after [--film <only make the film here>]

Serves <repo> on scratch settings with a scratch project: a 5 second 4:3 clip whose replacement is a 20 second 16:9
film drawn here.  Both: the tab and the right-click menu.  After: the window, the cut in the list, and
<out>/after_clip-cut-motion.gif: the part slid along the film, the box dragged, and the part played, at real speed.
"""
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


def film(path, seconds=20, w=1280, h=720, fps=30):
    """A car driving along a coast at sunset with a balloon over it, and the time in a corner."""
    from PIL import Image, ImageDraw, ImageFont
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sky = Image.new("RGB", (1, h))
    for y in range(h):
        k = min(1, y / (h * .62))
        sky.putpixel((0, y), (int(40 + 215 * k), int(30 + 110 * k), int(90 - 10 * k)))
    base = sky.resize((w, h))
    d = ImageDraw.Draw(base)
    d.ellipse((w * .62, h * .36, w * .62 + 170, h * .36 + 170), fill=(255, 226, 140))
    d.rectangle((0, h * .56, w, h * .74), fill=(38, 74, 120))
    d.rectangle((0, h * .74, w, h), fill=(46, 44, 52))
    font = ImageFont.truetype("arial.ttf", 44)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h), "-r", str(fps),
                          "-i", "-", "-f", "lavfi", "-i", "sine=f=330:d=%s" % seconds, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                          "-crf", "16", "-g", "15", "-c:a", "aac", "-shortest", path], stdin=subprocess.PIPE)
    for n in range(int(seconds * fps)):
        t = n / fps
        im = base.copy()
        d = ImageDraw.Draw(im)
        for k in range(-1, 9):                                          # the road runs by
            x = (k * 180 - t * 240) % (w + 180) - 180
            d.rectangle((x, h * .87, x + 90, h * .885), fill=(235, 225, 190))
        for k in range(4):                                              # palms
            x = (k * 380 - t * 120) % (w + 200) - 100
            d.rectangle((x, h * .42, x + 14, h * .76), fill=(24, 20, 30))
            for a in range(0, 181, 36):
                d.line((x + 7, h * .42, x + 7 + 80 * math.cos(math.radians(a)), h * .45 - 45 * math.sin(math.radians(a))), fill=(24, 20, 30), width=12)
        bx, by = w * .16 + 40 * math.sin(t * .6), h * .16 + 22 * math.sin(t * .9)
        for i, c in enumerate(((210, 50, 60), (245, 235, 220), (210, 50, 60))):
            d.ellipse((bx + i * 22, by, bx + 130 - i * 22, by + 150), fill=c)
        d.rectangle((bx + 48, by + 168, bx + 82, by + 194), fill=(120, 80, 40))
        x, y = w * (.1 + .62 * (.5 - .5 * math.cos(t * .42))), h * .71
        d.rounded_rectangle((x, y, x + 280, y + 66), 22, fill=(196, 28, 38))
        d.polygon((x + 60, y + 4, x + 100, y - 46, x + 190, y - 46, x + 226, y + 4), fill=(150, 205, 225))
        for wx in (x + 60, x + 218):
            d.ellipse((wx - 32, y + 34, wx + 32, y + 98), fill=(16, 16, 18))
            for a in range(3):
                q = a * 2.094 + t * 7
                d.line((wx, y + 66, wx + 24 * math.cos(q), y + 66 + 24 * math.sin(q)), fill=(210, 210, 210), width=6)
        d.text((w - 150, 24), "0:%04.1f" % t, font=font, fill=(255, 255, 255))
        p.stdin.write(im.tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg could not make the film")


def stock(path, k, seconds=5):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "gradients=s=720x540:d=%d:r=30:c0=0x203060:c1=0x%s:speed=0.05" % (seconds, ("804020", "206040", "602060")[k % 3]),
                    "-c:v", "prores_ks", "-profile:v", "1", path], check=True)


def main():
    if "--film" in sys.argv:
        return film(os.path.abspath(sys.argv[sys.argv.index("--film") + 1]))
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2344-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "video"))
    for k, rel in enumerate(RELS):
        stock(os.path.join(project, rel), k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine", "Coast drive.mp4")
    film(mine)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"video": {RELS[0]: mine}}, f)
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
            row.click()
            time.sleep(3)
            shot("video-tab")
            row.click(button="right")
            page.wait_for_selector("text=Play replacement")
            time.sleep(0.6)
            shot("video-menu")
            if prefix == "after":
                page.get_by_text("Use part of a clip…").last.click()
                page.wait_for_selector(".cc-box", timeout=30000)
                time.sleep(3)
                shot("clip-cut-first")
                modal = page.locator(".cc-modal")
                box = modal.bounding_box()
                clip = {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}
                frames, t0 = [], time.time()

                def grab():
                    time.sleep(max(0, len(frames) / 15 - (time.time() - t0)))
                    frames.append((time.time() - t0, page.screenshot(clip=clip, type="jpeg", quality=92)))

                def drag(what, dx, dy, steps):
                    b = page.locator(what).bounding_box()
                    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
                    page.mouse.move(x, y)
                    page.mouse.down()
                    for i in range(1, steps + 1):
                        page.mouse.move(x + dx * i / steps, y + dy * i / steps)
                        grab()
                    page.mouse.up()
                for _ in range(4):
                    grab()
                drag(".cc-strip .vs-band", page.locator(".cc-strip").bounding_box()["width"] * .3, 0, 22)
                drag(".cc-corner.nw", 130, 100, 16)
                drag(".cc-box", 60, 0, 12)
                for _ in range(3):
                    grab()
                shot("clip-cut")
                modal.get_by_role("button", name="Play the part").click()
                end = time.time() + 6
                while time.time() < end:
                    grab()
                modal.get_by_role("button", name="Stop").click()
                for _ in range(3):
                    grab()
                modal.get_by_text("Whole picture", exact=True).click()
                time.sleep(0.6)
                shot("clip-cut-whole")
                modal.get_by_text("Crop to the slot", exact=True).click()
                modal.get_by_role("button", name="Use in this slot").click()
                page.wait_for_selector("text=Coast drive (part).mp4", timeout=60000)
                time.sleep(3)
                shot("clip-cut-in-list")
                from PIL import Image
                ims = [Image.open(io.BytesIO(b)).convert("RGB") for _t, b in frames]
                ims = [i.resize((800, round(i.height * 800 / i.width)), Image.LANCZOS).quantize(96, dither=0) for i in ims]
                times = [f[0] for f in frames] + [frames[-1][0] + 1.5]
                gif = os.path.join(out, "after_clip-cut-motion.gif")
                ims[0].save(gif, save_all=True, append_images=ims[1:],
                            duration=[max(20, int(1000 * (b - a))) for a, b in zip(times, times[1:])], loop=0)
                print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), times[-1], os.path.getsize(gif) / 1e6))
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    cut = json.load(f)["video"][RELS[0]]
                print(cut, subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,duration", "-of", "csv=p=0",
                                           cut], capture_output=True, text=True).stdout.split())
            print("page errors:", errors)
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
