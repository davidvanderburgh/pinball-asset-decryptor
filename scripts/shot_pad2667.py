"""PAD-2667 proof shots: the cutting room, on the Replace Video tab.

    python scripts/shot_pad2667.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project of three clips.  Both: a row's right-click menu and the preview's
buttons.  After: the cutting room filled with parts of two films drawn here and a picture, as a user would do it.
"""
import json
import os
import site
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402
from shot_pad2551 import RELS, photo, stock  # noqa: E402


def night(path, w=2400, h=1350):
    """A city at night with a moon, for the second film."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        k = y / h
        d.line((0, y, w, y), fill=(int(8 + 40 * k), int(12 + 30 * k), int(44 + 70 * k)))
    for k in range(160):
        x, y = (k * 709) % w, (k * 283) % int(h * .55)
        d.ellipse((x, y, x + 4, y + 4), fill=(220, 225, 255))
    d.ellipse((w * .7, h * .1, w * .7 + 240, h * .1 + 240), fill=(244, 240, 214))
    for i in range(16):
        x, tall = i * w / 16, h * (.25 + .4 * ((i * 7) % 11) / 11)
        d.rectangle((x, h - tall, x + w / 17, h), fill=(14, 15, 26))
        for a in range(5):
            for b in range(int(tall // 60)):
                if (i * 5 + a * 3 + b * 7) % 4:
                    d.rectangle((x + 14 + a * 24, h - tall + 20 + b * 60, x + 28 + a * 24, h - tall + 50 + b * 60),
                                fill=((255, 206, 110), (120, 200, 240))[(a + b + i) % 5 == 0])
    im.save(path)


def film(path, picture, zoom, seconds, tone):
    """*picture* with the camera moving over it, with a sound of its own."""
    move = {"in": "crop=w='iw*(.9-.35*t/%d)':h='ih*(.9-.35*t/%d)'" % (seconds, seconds),
            "pan": "crop=iw*.6:ih*.6:x='iw*.4*t/%d':y=ih*.4" % seconds}
    vf = move[zoom] if zoom == "pan" else "zoompan=z='1+on/%d':x='iw*.2*on/%d':y='ih*.3*on/%d':d=1:s=1280x720:fps=24" % (
        seconds * 24, seconds * 24, seconds * 24)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", "24", "-i", picture, "-f", "lavfi", "-i",
                    "sine=f=%d" % tone, "-t", str(seconds), "-vf", vf + ",scale=1280:720,format=yuv420p", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "18", "-c:a", "aac", path], check=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2667-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    os.makedirs(os.path.join(project, "video"))
    for k, rel in enumerate(RELS):
        stock(os.path.join(project, rel), k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine")
    files = [os.path.join(mine, n) for n in ("Coast drive.mp4", "Night city.mp4", "Coast road.png")]
    photo(files[2])
    if prefix == "after":
        night(os.path.join(scratch, "night.png"))
        jobs = [threading.Thread(target=film, args=a) for a in (
            (files[0], files[2], "in", 20, 330), (files[1], os.path.join(scratch, "night.png"), "pan", 24, 220))]
        [j.start() for j in jobs]
        [j.join() for j in jobs]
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
    api.room = lambda: found(webui_shot.state(url)) or {}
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
            time.sleep(2)
            row.click(button="right")
            page.wait_for_selector("text=Choose replacement…")
            time.sleep(0.6)
            shot("video-row-menu")
            page.keyboard.press("Escape")
            if prefix == "after":
                try:
                    after(page, api, out, shot, project, row, files)
                except BaseException:
                    shot("failed")
                    print("page errors:", errors)
                    raise
            print("page errors:", errors)
    finally:
        proc.terminate()


def found(state):
    """The window's own state, wherever the tab's is in *state*."""
    if isinstance(state, dict):
        if state.get("cut_room"):
            return state["cut_room"]
        return next((x for x in map(found, state.values()) if x), None)


def settled(page, api, timeout=20):
    """The preview of the parts as they are now is on the screen."""
    time.sleep(0.8)
    end = time.time() + timeout
    while time.time() < end:
        room = api.room()
        if room.get("play", {}).get("path") and not room["play"]["busy"] and not room["busy"]:
            time.sleep(0.6)
            return room
        time.sleep(0.2)
    raise SystemExit("no preview: %r" % room)


def after(page, api, out, shot, project, row, files):
    page.set_default_timeout(12000)
    row.click(button="right")
    page.get_by_text("Cutting room…").first.click()
    modal = page.locator(".cr-modal")
    modal.wait_for(timeout=30000)
    page.locator(".cr-top.empty").wait_for(timeout=10000)
    while api.room()["busy"]:
        time.sleep(0.2)
    time.sleep(0.4)
    shot("cutting-room-empty")
    api("agent.use_files", [files[0], files[1], files[2]])
    page.locator(".cr-add").click()
    page.wait_for_function("document.querySelectorAll('.cr-block').length === 3", timeout=30000)
    page.locator(".cr-block").nth(2).click()
    api("agent.use_files", [files[0]])
    page.locator(".cr-add").click()
    page.wait_for_function("document.querySelectorAll('.cr-block').length === 4", timeout=15000)
    settled(page, api)

    def join(n, what):
        page.locator(".cr-join").nth(n).click()
        page.locator("[role=menuitem], [role=menuitemradio], [role=menuitemcheckbox]").get_by_text(what, exact=True).click()
        time.sleep(0.4)
    join(0, "A fade, 0.5 s")
    join(1, "A cut")
    join(2, "A fade, 0.5 s")
    page.locator(".cr-block").nth(1).click()
    page.locator("#cr-words").fill("BONUS ROUND")
    page.keyboard.press("Tab")
    page.get_by_role("button", name="Match the slot's length").click()
    settled(page, api)
    shot("cutting-room")
    # trim the second part
    page.locator(".cr-block").nth(3).dblclick()
    page.wait_for_selector(".cr-modal .cc-clip", timeout=30000)
    # the filmstrip is made on the first look: wait for its picture, a missing one fails the walk
    wide = page.evaluate("""async () => {
        const i = new Image();
        i.src = getComputedStyle(document.querySelector(".cr-modal .cc-cells i")).backgroundImage.slice(5, -2);
        const t = performance.now(); await i.decode(); return [i.naturalWidth, i.naturalHeight, Math.round(performance.now() - t)];
    }""")
    print("filmstrip:", wide)
    time.sleep(0.5)
    shot("cutting-room-trim")
    page.get_by_text("Whole clip", exact=True).click()
    settled(page, api)
    box = modal.bounding_box()
    clip = {"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]}

    # the motions: a part dragged to another place, and the clip playing
    def drag():
        b = page.locator(".cr-block").nth(0).bounding_box()
        to = page.locator(".cr-block").nth(2).bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + 60
        page.mouse.move(x, y)
        page.mouse.down()
        for k in range(14):
            page.mouse.move(x + (to["x"] + to["width"] * .7 - x) * k / 13, y)
            yield
        page.mouse.up()
    frames(page, os.path.join(out, "after_cutting-room-reorder-motion.gif"), 3, clip, drag())
    modal.get_by_role("button", name="Undo").click()
    room = settled(page, api)
    modal.get_by_role("button", name="Play the clip").click()
    long = sum(p["end"] - p["start"] for p in room["parts"])
    frames(page, os.path.join(out, "after_cutting-room-play-motion.gif"), min(9, long), clip, iter(()))
    modal.get_by_role("button", name="Stop", exact=True).first.click()
    want = json.dumps(room["parts"])
    page.get_by_role("button", name="Use in this slot").click()
    modal.wait_for(state="detached", timeout=90000)
    time.sleep(3)
    shot("cutting-room-used")
    row.click(button="right")
    page.get_by_text("Cutting room…").first.click()
    modal.wait_for(timeout=30000)
    again = settled(page, api)
    print("reopened with the same parts:", json.dumps(again["parts"]) == want, len(again["parts"]))


def frames(page, path, seconds, clip, moves):
    """As ``record``, with a step of *moves* before each picture."""
    from PIL import Image
    import io
    grabs, began = [], time.time()
    while time.time() - began < seconds:
        time.sleep(max(0, began + len(grabs) / 12 - time.time()))
        next(moves, None)
        grabs.append((time.time() - began, page.screenshot(type="jpeg", quality=88, clip=clip)))
    ims = [Image.open(io.BytesIO(b)).convert("RGB") for _t, b in grabs]
    ims = [i.resize((800, round(i.height * 800 / i.width)), Image.LANCZOS).quantize(96, dither=0) for i in ims]
    times = [t for t, _b in grabs] + [seconds]
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0, optimize=False,
                duration=[max(20, round((b - a) * 1000)) for a, b in zip(times, times[1:])])
    print("%s: %d frames, %.1f MB" % (os.path.basename(path), len(ims), os.path.getsize(path) / 1e6))


if __name__ == "__main__":
    main()
