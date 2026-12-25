"""PAD-2463 proof shots: Make a picture, on the Images tab.

    python scripts/shot_pad2463.py <repo to run> <out dir> --prefix before|after [--payloads DIR]

Serves <repo> on scratch settings with a scratch project of drawn pictures.  Before: the pane and the right-click
menu.  After: the same two, then the window from the first use to the picked picture, for real, on this PC's
graphics card (PAD_PICTURE_CARD=0: on the processor), and <out>/after_make-window-motion.gif, the window's pictures
arriving.  Then Stop, and the window after the card has failed.  --payloads is a download folder that already holds the
models (6 GB); without it the first use downloads them.
"""
import io
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

W, H = 1500, 1000
LAUNCHER = "import sys\nsys.path.insert(0, %r)\nfrom pinball_decryptor.webui import host\n" \
           "sys.argv = ['host'] + sys.argv[1:]\nsys.exit(host.main())\n"
WIDE, ROUND = "castle_night.png", "award_medal.png"
WORDS = "a haunted castle on a cliff at night, full moon, bats, lightning"
ROUND_WORDS = "a grinning skull with a golden crown, purple background"


def draw(project):
    """Three slots: a wide scene, a round see-through award and a small panel."""
    from PIL import Image, ImageDraw
    folder = os.path.join(project, "images", "scenes")
    os.makedirs(folder)
    wide = Image.new("RGB", (800, 450))
    d = ImageDraw.Draw(wide)
    for y in range(450):
        d.line((0, y, 800, y), fill=(20 + y // 9, 24 + y // 7, 60 + y // 5))
    d.ellipse((560, 50, 660, 150), fill=(240, 236, 200))
    d.polygon([(0, 450), (0, 330), (200, 250), (420, 340), (620, 280), (800, 360), (800, 450)], fill=(18, 20, 34))
    d.rectangle((250, 170, 370, 330), fill=(34, 36, 56))
    d.polygon([(240, 170), (310, 90), (380, 170)], fill=(60, 40, 70))
    wide.save(os.path.join(folder, WIDE))
    medal = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    d = ImageDraw.Draw(medal)
    d.ellipse((10, 10, 390, 390), fill=(190, 140, 40, 255))
    d.ellipse((40, 40, 360, 360), fill=(230, 190, 80, 255))
    d.polygon([(220, 80), (130, 220), (195, 220), (170, 320), (270, 180), (205, 180)], fill=(120, 70, 20, 255))
    medal.save(os.path.join(folder, ROUND))
    Image.new("RGB", (320, 96), (150, 30, 40)).save(os.path.join(folder, "score_panel.png"))


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    prefix = opt("--prefix", "after")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2463-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    draw(project)
    checksums.generate_checksums(project)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
                   "PAD_PAYLOAD_DIR": os.path.abspath(opt("--payloads") or os.path.join(scratch, "cache")),
                   "PAD_NO_TOOL_DOWNLOAD": ""})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")

            def open_tab(query=""):
                page.goto(url + query)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                api("ui.pick_manufacturer", "stern")
                time.sleep(1)
                api("ui.set_era", "spike2")
                time.sleep(1)
                api("ui.select_tab", "images")
                page.get_by_text(WIDE).first.wait_for(timeout=60000)
                time.sleep(2)
                got_it = page.get_by_role("button", name="Got it")
                if got_it.count():
                    got_it.first.click()

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def row(name, **kw):
                page.locator(".tbl, table, .img-tbl").first.get_by_text(name).first.click(**kw)
                time.sleep(1)
            open_tab()
            row(ROUND)
            shot("images-pane")
            row(ROUND, button="right")
            page.get_by_text("Choose replacement…").wait_for()
            shot("images-menu")
            if prefix == "after":
                after(page, out, shot, row, open_tab, url, project)
            print("page errors:", errors)
            print("project:", project)
    finally:
        proc.terminate()


def after(page, out, shot, row, open_tab, url, project):
    page.get_by_text("Make a picture…").last.click()
    box = page.locator(".mkpic textarea")
    box.wait_for()
    box.fill(ROUND_WORDS)
    time.sleep(0.5)
    shot("make-window-ask")
    if "--lang" in sys.argv:                            # the window in that language, and nothing painted
        webui_shot.api(url, "ui.set_language", sys.argv[sys.argv.index("--lang") + 1])
        time.sleep(2)
        shot("make-window-lang")
        return
    page.keyboard.press("Escape")
    # the wide one, filmed: a driven page stands still without motion=1
    open_tab(("&" if "?" in url else "?") + "motion=1")
    row(WIDE)
    frames, t0 = [], time.time()
    clip = {"x": 250, "y": 60, "width": 1000, "height": 880}

    def grab():
        frames.append((time.time() - t0, page.screenshot(clip=clip)))
    page.get_by_role("button", name="Make a picture…").click()
    box.wait_for()
    box.fill(WORDS)
    grab()
    page.get_by_role("button", name="Make 4 pictures").click()
    use = page.get_by_role("button", name="Use this picture")
    done = page.locator(".mkpic-cell img")
    mid = False
    while time.time() - t0 < 900 and (done.count() < 4 or page.get_by_role("button", name="Stop").count()):
        grab()
        if done.count() == 2 and not mid:
            mid = True
            time.sleep(3)
            shot("make-window-working")
        time.sleep(0.05)
    print("4 pictures: %.1f s, %d shown" % (time.time() - t0, done.count()))
    end = time.time() + 2
    while time.time() < end:
        grab()
    page.locator(".mkpic-cell").nth(1).click()
    time.sleep(0.6)
    grab()
    shot("make-window-picked")
    use.click()
    end = time.time() + 1.5
    while time.time() < end:
        grab()
    time.sleep(1.5)
    shot("make-in-use")
    gif(frames, os.path.join(out, "after_make-window-motion.gif"))
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        print(json.dumps(json.load(f).get("image"), indent=1))
    stop_and_failed(page, shot, row)


def stop_and_failed(page, shot, row):
    """Stop ends the painting at once; a card noted as failed is left out until it is asked for again."""
    from pinball_decryptor.core import picture_maker
    row("score_panel.png")
    page.get_by_role("button", name="Make a picture…").click()
    page.locator(".mkpic textarea").fill("red velvet curtain")
    page.get_by_role("button", name="Make 4 pictures").click()
    page.get_by_text("Painting picture").wait_for(timeout=60000)
    t = time.time()
    page.get_by_role("button", name="Stop").click()
    page.get_by_role("button", name="Make 4").wait_for(timeout=20000)
    print("stopped in %.1f s" % (time.time() - t))
    page.keyboard.press("Escape")
    os.environ["PAD_PAYLOAD_DIR"] = sys.argv[sys.argv.index("--payloads") + 1]
    picture_maker._set_note(failed="proof")
    row(WIDE)
    row("score_panel.png")
    page.get_by_role("button", name="Make a picture…").click()
    page.get_by_role("button", name="Use the graphics card again").wait_for()
    time.sleep(0.5)
    shot("make-window-card-failed")
    page.get_by_role("button", name="Use the graphics card again").click()
    page.get_by_role("button", name="Make 4").wait_for()
    print("card taken back")


def gif(frames, path):
    """The recorded frames at real speed; a still stretch is one long frame."""
    from PIL import Image
    kept = []
    for t, b in frames:
        im = Image.open(io.BytesIO(b)).convert("RGB")
        if kept and im.tobytes() == kept[-1][1].tobytes():
            continue
        kept.append((t, im))
    times = [k[0] for k in kept] + [frames[-1][0] + 1.5]
    ims = [im.resize((im.width * 3 // 5, im.height * 3 // 5), Image.LANCZOS).quantize(160, dither=0)
           for _t, im in kept]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                duration=[max(20, int(1000 * (b - a))) for a, b in zip(times, times[1:])])
    print("gif: %d frames, %.1f s, %.1f MB" % (len(ims), times[-1], os.path.getsize(path) / 1e6))


if __name__ == "__main__":
    main()
