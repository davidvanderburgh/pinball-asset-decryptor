"""PAD-2462 proof shots: Cut out a subject, on the Replace Images and Replace Video tabs.

    python scripts/shot_pad2462.py <repo to run> <out dir> <photo of a person> --prefix before|after [--no-video | --only-video]

Serves <repo> on scratch settings with a scratch project: three drawn pictures (a see-through PNG, a JPEG, a small one)
and two drawn clips (a see-through one, a plain one).  The first picture's replacement is <photo>; the see-through
clip's is a short film of it.  After: the window at every step, and <out>/after_cutout-motion.gif at real speed.
Runs the real cut on the processor, so the model is downloaded once if this PC does not have it.
"""
import io
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402

PICS = ["images/Champion_Portrait.png", "images/Backdrop_Final.jpg", "images/Badge_Gold.png"]
CLIPS = ["video/Hero_FlyIn.mov", "video/Attract_Loop.mp4"]


def picture(path, k):
    from PIL import Image, ImageDraw
    os.makedirs(os.path.dirname(path), exist_ok=True)
    clear = path.endswith(".png")
    im = Image.new("RGBA", (512, 512), (0, 0, 0, 0) if clear else (30, 40 + 20 * k, 90, 255))
    d = ImageDraw.Draw(im)
    d.ellipse((60, 60, 452, 452), fill=(200, 60 + 40 * k, 40, 255), outline=(255, 220, 120, 255), width=14)
    d.polygon((256, 110, 300, 220, 410, 226, 322, 296, 352, 402, 256, 340, 160, 402, 190, 296, 102, 226, 212, 220),
              fill=(255, 220, 120, 255))
    im.save(path) if clear else im.convert("RGB").save(path, quality=92)


def clips(project, photo, mine):
    run = lambda a: subprocess.run(["ffmpeg", "-v", "error", "-y"] + a, check=True)             # noqa: E731
    os.makedirs(os.path.join(project, "video"), exist_ok=True)
    pic = os.path.join(project, PICS[0])
    run(["-loop", "1", "-i", pic, "-t", "2", "-r", "24", "-vf", "scale=640:640,pad=1280:720:320:40:color=black@0,format=yuva444p10le",
         "-c:v", "prores_ks", "-profile:v", "4444", os.path.join(project, CLIPS[0])])
    run(["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         os.path.join(project, CLIPS[1])])
    run(["-loop", "1", "-i", photo, "-t", "0.5", "-r", "24", "-vf", "scale=1408:-2,crop=1280:720:'64+40*sin(t*3)':'60+50*t'",
         "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", mine])


def main():
    repo, out, photo = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    video = "--no-video" not in sys.argv
    mfr = "jjp" if "--only-video" in sys.argv else "stern"           # JJP's games are the ones with see-through clips
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2462-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(PICS):
        picture(os.path.join(project, rel), k)
    mine = os.path.join(scratch, "mine", "My photo" + os.path.splitext(photo)[1])
    film = os.path.join(scratch, "mine", "My film.mp4")
    os.makedirs(os.path.dirname(mine))
    shutil.copyfile(photo, mine)
    clips(project, photo, film)
    checksums.generate_checksums(project)
    staged = os.path.join(project, ".staged_changes.json")
    with open(staged, "w", encoding="utf-8") as f:
        json.dump({"image": {PICS[0]: mine, PICS[1]: mine}, "video": {CLIPS[0]: film}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr,
                   "manufacturers": {mfr: {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   **({"PAD_PAYLOAD_DIR": os.environ["PAD_PAYLOAD_DIR"]} if "PAD_PAYLOAD_DIR" in os.environ else {}),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", mfr)
            time.sleep(1)
            if mfr == "stern":
                api("ui.set_era", "spike2")
                time.sleep(1)

            def shot(what):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, what)))

            def show(tab, rel):
                api("ui.select_tab", tab)
                row = page.locator(".tbl:visible, .vid-tbl:visible").get_by_text(os.path.basename(rel)).first
                row.wait_for(timeout=30000)
                time.sleep(2)
                row.click()
                time.sleep(3)
                return row
            if "--only-video" not in sys.argv:
                row = show("images", PICS[0])
                shot("images-tab")
                row.click(button="right")
                time.sleep(0.8)
                shot("images-menu")
                page.keyboard.press("Escape")
                if prefix == "after":
                    after_pictures(page, out, shot, staged, show)
            if video:
                row = show("video", CLIPS[0])
                shot("video-tab")
                row.click(button="right")
                time.sleep(0.8)
                shot("video-menu")
                page.keyboard.press("Escape")
                if prefix == "after":
                    after_clip(page, shot, staged)
            print("page errors:", errors)
    finally:
        proc.terminate()


def after_pictures(page, out, shot, staged, show):
    """The window from the button to the saved replacement, with the GIF of the wipe and the brush."""
    from PIL import Image
    use = page.get_by_role("button", name="Use as replacement")
    row = page.locator(".tbl:visible").get_by_text(os.path.basename(PICS[0])).first
    row.click()
    page.get_by_role("button", name="Cut out…", exact=True).click()
    time.sleep(1)
    go = page.get_by_role("button", name="and start")
    if go.count():
        shot("cutout-download")
        go.click()
        time.sleep(4)
        shot("cutout-working")
    use.wait_for(timeout=400000)
    page.locator(".co-stage canvas").wait_for()
    time.sleep(1.5)
    shot("cutout-compare")
    clip = page.locator(".co-modal").first.bounding_box()
    frames, stamps = [], []

    def grab():
        frames.append(page.screenshot(clip=clip, type="jpeg", quality=92))
        stamps.append(time.time())
        time.sleep(max(0, 1 / 15 - (time.time() - (stamps[-2] if len(stamps) > 1 else 0))))

    def drag(points, steps):
        page.mouse.move(*points[0])
        page.mouse.down()
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            for i in range(1, steps + 1):
                page.mouse.move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
                grab()
        page.mouse.up()
    pic = page.locator(".co-pic").first.bounding_box()
    at = lambda x, y: (pic["x"] + pic["width"] * x, pic["y"] + pic["height"] * y)            # noqa: E731
    drag([at(0.5, 0.5), at(0.95, 0.5), at(0.06, 0.5), at(0.5, 0.5)], 14)
    for _ in range(6):
        grab()
    page.get_by_role("radio", name="Remove", exact=True).click()
    drag([at(0.12, 0.93), at(0.24, 0.80), at(0.30, 0.95)], 9)
    for _ in range(4):
        grab()
    shot("cutout-remove")
    page.get_by_role("radio", name="Keep", exact=True).click()
    drag([at(0.12, 0.93), at(0.24, 0.80), at(0.30, 0.95), at(0.16, 0.97)], 9)
    for _ in range(4):
        grab()
    shot("cutout-keep")
    for _ in range(2):
        page.keyboard.press("Control+z")
        for _k in range(5):
            grab()
    page.get_by_role("radio", name="White", exact=True).click()
    for _ in range(12):
        grab()
    shot("cutout-white")
    page.get_by_role("radio", name="See-through", exact=True).click()
    page.get_by_role("radio", name="Compare", exact=True).click()
    for _ in range(12):
        grab()
    ims = [Image.open(io.BytesIO(f)).convert("RGB") for f in frames]
    ims = [i.resize((800, round(i.height * 800 / i.width)), Image.LANCZOS).quantize(96, dither=0) for i in ims]
    gaps = [max(20, round((b - a) * 1000)) for a, b in zip(stamps, stamps[1:])] + [900]
    gif = os.path.join(out, "after_cutout-motion.gif")
    ims[0].save(gif, save_all=True, append_images=ims[1:], duration=gaps, loop=0)
    print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), sum(gaps) / 1000, os.path.getsize(gif) / 1e6))
    use.click()
    page.locator(".co-modal").wait_for(state="detached", timeout=60000)
    time.sleep(3)
    shot("cutout-used")
    # the JPEG slot: no see-through, so a color goes behind
    show("images", PICS[1])
    page.get_by_role("button", name="Cut out…", exact=True).click()
    use.wait_for(timeout=120000)
    time.sleep(2)
    shot("cutout-jpeg")
    use.click()
    page.locator(".co-modal").wait_for(state="detached", timeout=60000)
    time.sleep(1)
    told(staged, "image", PICS[:2])


def told(staged, kind, rels):
    """Say what the saved replacements hold."""
    from PIL import Image
    with open(staged, encoding="utf-8") as f:
        picks = json.load(f)[kind]
    for rel in rels:
        path = picks[rel]
        print(rel, "<-", os.path.relpath(path, os.path.dirname(staged)))
        if kind == "image":
            with Image.open(path) as im:
                im = im.convert("RGBA")
                print("   ", im.size, "alpha", im.getchannel("A").getextrema(), "corner", im.getpixel((2, 2)),
                      "middle", im.getpixel((im.width // 2, im.height // 3)))
        else:
            print("   ", subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,pix_fmt,nb_frames",
                                         "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip())


def after_clip(page, shot, staged):
    page.get_by_role("button", name="Cut out…", exact=True).click()
    whole = page.get_by_role("button", name="Cut out the whole clip")
    whole.wait_for(timeout=120000)
    time.sleep(2)
    shot("cutout-clip-try")
    whole.click()
    page.get_by_text("Frame 4 of").wait_for(timeout=120000)
    shot("cutout-clip-working")
    page.locator(".co-modal").wait_for(state="detached", timeout=400000)
    yes = page.get_by_role("button", name="Yes", exact=True)       # shorter than the game's clip: loop it
    yes.wait_for()
    yes.click()
    time.sleep(5)
    shot("cutout-clip-used")
    told(staged, "video", CLIPS[:1])


if __name__ == "__main__":
    main()
