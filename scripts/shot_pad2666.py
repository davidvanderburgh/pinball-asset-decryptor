"""PAD-2666 proof shots: Repaint, on the Images tab.

    python scripts/shot_pad2666.py <repo to run> <out dir> --project DIR --prefix before|after [--payloads DIR] [--only NAME]

Serves <repo> on scratch settings with the game pictures of --project (an extract with pictures; it is copied).  Before:
the pane and the right-click menus.  After: the same, then the jobs of JOBS for real, on this PC's processor.  --payloads
is a download folder that already holds the models.  --only does one of: menus, thing,
logo, style, set.  --ask stops before the painting.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2463 import LAUNCHER, gif  # noqa: E402

W, H = 1500, 1000
GLASS = "backglass_le.png"
CARDS = ("radimg_1360x768_bd0987d9.png", "radimg_1360x768_8d8dedac.png", "radimg_1360x768_f08d5bde.png")
SUB = (1000 / 1360, 340 / 768, 360 / 1360, 260 / 768)          # around the submarine
LOGO = (660 / 1360, 540 / 768, 650 / 1360, 228 / 768)         # around the title
JOBS = {"logo": ("thing", "Remove the GODZILLA title logo", LOGO),
        "thing": ("thing", "Replace the submarine with a great white shark", SUB),
        "style": ("style", "Japanese ukiyo-e woodblock print", None),
        "set": ("style", "comic book, bold ink outlines, halftone dots", None)}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    prefix, only = opt("--prefix", "after"), opt("--only")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2666-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    project = os.path.join(scratch, "proj")
    src = opt("--project")
    for dp, _d, files in os.walk(src):
        for n in files:
            if n in (GLASS,) + CARDS:
                to = os.path.join(project, os.path.relpath(dp, src))
                os.makedirs(to, exist_ok=True)
                shutil.copy2(os.path.join(dp, n), to)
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
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"), "PAD_PICTURE_CARD": "0",
                   "PAD_PAYLOAD_DIR": os.path.abspath(opt("--payloads") or os.path.join(scratch, "cache")),
                   "PAD_NO_TOOL_DOWNLOAD": "1"})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "images")
            page.get_by_text(GLASS).first.wait_for(timeout=60000)
            time.sleep(2)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

            def row(name, **kw):
                page.locator(".tbl, table, .img-tbl").first.get_by_text(name).first.click(**kw)
                time.sleep(1)

            def pick_cards(last="right"):
                row(CARDS[0])
                row(CARDS[1], modifiers=["Control"])
                row(CARDS[2], modifiers=["Control"])
                row(CARDS[2], button=last)
            if not only or only == "menus":
                row(GLASS)
                shot("images-pane")
                row(GLASS, button="right")
                page.get_by_text("Choose replacement…").wait_for()
                shot("images-menu")
                page.keyboard.press("Escape")
                pick_cards()
                shot("images-menu-many")
                page.keyboard.press("Escape")
            if prefix == "after" and only != "menus":
                for name in [only] if only else JOBS:
                    job(name, page, out, shot, row, pick_cards)
            print("page errors:", errors)
            check(project)
            print("project:", project)
    finally:
        proc.terminate()


def job(name, page, out, shot, row, pick_cards):
    kind, words, area = JOBS[name]
    if name == "set":
        pick_cards()
        page.get_by_text("Repaint 3 pictures…").click()
    else:
        row(GLASS)
        page.get_by_role("button", name="Repaint…").first.click()
    box = page.locator(".rpic textarea")
    box.wait_for()
    if kind == "thing":
        page.get_by_role("radio", name="Change one thing").click()
    box.fill(words)
    time.sleep(1)
    if area:
        at = page.locator(".rpic-stage").bounding_box()
        x, y, w, h = area
        page.mouse.move(at["x"] + x * at["width"], at["y"] + y * at["height"])
        page.mouse.down()
        page.mouse.move(at["x"] + (x + w / 2) * at["width"], at["y"] + (y + h / 2) * at["height"])
        page.mouse.move(at["x"] + (x + w) * at["width"], at["y"] + (y + h) * at["height"])
        page.mouse.up()
        time.sleep(0.5)
    shot("repaint-%s-ask" % name)
    if "--ask" in sys.argv:                             # the windows only, nothing painted
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        time.sleep(0.5)
        return
    frames, t0 = [], time.time()
    clip = {"x": 250, "y": 60, "width": 1000, "height": 880}
    page.locator(".rpic-go").click()
    page.get_by_role("button", name="Stop").wait_for()
    last = 0
    while time.time() - t0 < 2400 and page.get_by_role("button", name="Stop").count():
        frames.append((time.time() - t0, page.screenshot(clip=clip)))
        if time.time() - last > 60:
            last = time.time()
            print("%s %.0fs %s" % (name, last - t0, page.locator(".rpic .pbar").get_attribute("aria-valuenow")
                                   if page.locator(".rpic .pbar").count() else ""), flush=True)
        time.sleep(0.3)
    print("%s done in %.0f s" % (name, time.time() - t0), flush=True)
    time.sleep(1.5)
    shot("repaint-%s" % name)
    if name == "thing":
        quick(frames, os.path.join(out, "after_repaint-motion.gif"))
    if name != "set":
        page.locator(".rpic-pick").first.click()
        time.sleep(0.5)
    page.locator(".rpic-use").click()
    time.sleep(2)
    if name == "set":
        shot("repaint-set-in-use")
        return
    page.get_by_text("Wipe", exact=False).first.click()
    time.sleep(1)
    shot("repaint-%s-wipe" % name)


def check(project):
    """What became the replacement: its size, and how much of the game's picture it changed."""
    import numpy as np
    from PIL import Image
    path = os.path.join(project, ".staged_changes.json")
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        picks = json.load(f).get("image") or {}
    for rel, new in picks.items():
        a, b = (Image.open(p).convert("RGBA") for p in (os.path.join(project, rel), new))
        same = "" if a.size != b.size else "%.1f%% of the pixels differ, see-through the same: %s" % (
            (np.asarray(a)[..., :3] != np.asarray(b)[..., :3]).any(2).mean() * 100,
            a.getchannel("A").tobytes() == b.getchannel("A").tobytes())
        print(os.path.basename(rel), a.size, "->", os.path.basename(new), b.size, same)


def quick(frames, path):
    """The GIF: each change at real speed, the still minutes between them cut to 1.5 s."""
    kept, at, was = [], 0.0, None
    for t, b in frames:
        if was is not None:
            at += min(1.5, t - was)
        was = t
        kept.append((at, b))
    gif(kept, path)


if __name__ == "__main__":
    main()
