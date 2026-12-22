"""PAD-2298 proof: the before / after wipe on the Images, Video and Scenes previews.

    python scripts/shot_pad2298.py <repo> <out dir> --prefix before|after --project DIR
        [--maker stern] [--era spike2] [--tabs images,video,scenes] [--scene TEXT] [--name scenes] [--gif]

Serves the app from <repo> (the branch, or a ``git archive`` of main for "before") on scratch
settings with DIR as the project: always a scratch copy, the app writes in it.  Each tab is shot
with the first replaced row selected; the after code is switched to Wipe, and with --gif the line
is dragged and the frames become after_<screen>-motion.gif.
"""
import argparse
import io
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
STAGE = {"images": ".img-cover", "video": ".vid-cover", "scenes": ".wipe-cover:visible"}


def settled(url, ns, secs=90):
    for _ in range(secs * 2):
        st = webui_shot.state(url).get(ns) or {}
        if not st.get("scanning"):
            return st
        time.sleep(0.5)
    return st


def drag_gif(page, sel, path, crop_pad=8):
    """Drag the line right, left and back; one frame a step."""
    from PIL import Image
    box = page.locator(sel).first.bounding_box()
    y = box["y"] + box["height"] * 0.8
    at = lambda f: box["x"] + box["width"] * f                      # noqa: E731
    clip = {"x": max(0, box["x"] - crop_pad), "y": max(0, box["y"] - crop_pad),
            "width": box["width"] + 2 * crop_pad, "height": box["height"] + 2 * crop_pad}
    steps = [i / 100 for i in range(50, 81, 3)] + [i / 100 for i in range(80, 19, -3)] + [i / 100 for i in range(20, 51, 3)]
    page.mouse.move(at(.5), y)
    page.mouse.down()
    frames = []
    for f in steps:
        page.mouse.move(at(f), y)
        time.sleep(0.03)
        im = Image.open(io.BytesIO(page.screenshot(clip=clip))).convert("RGB")
        if im.width > 900:
            im = im.resize((900, round(im.height * 900 / im.width)))
        frames.append(im)
    page.mouse.up()
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=70, loop=0)
    print("gif", path, len(frames), "frames", flush=True)


def wipe(page, tab):
    b = page.locator(".wipe-switch button:visible", has_text="Wipe").first
    if not b.count():
        return False
    print(tab, "switch disabled:", b.is_disabled(), b.get_attribute("aria-checked"), flush=True)
    if b.is_disabled():
        return False
    b.click()
    try:
        page.locator(STAGE[tab]).first.wait_for(state="visible", timeout=20000)
    except Exception:
        page.screenshot(path=os.path.join(tempfile.gettempdir(), "pad2298_stuck.png"))
        print("no wipe:", page.evaluate("""() => [...document.querySelectorAll('.wipe-cover, .gsc-canvas, .gsc-canvas img')].map((e) => {
          const r = e.getBoundingClientRect(); return [e.className, r.width, r.height, getComputedStyle(e).position]; })"""), flush=True)
        raise
    time.sleep(2.5)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--maker", default="stern")
    ap.add_argument("--era", default="spike2")
    ap.add_argument("--tabs", default="images,video,scenes")
    ap.add_argument("--scene", default="")
    ap.add_argument("--name", default="scenes")
    ap.add_argument("--do", default="", help='JSON list of calls made on the open scene, [["text_scenes.tree_tint", 5, "#00ff00", 100], ...]')
    ap.add_argument("--gif", action="store_true")
    ap.add_argument("--width", type=int, default=W)
    a = ap.parse_args()
    repo, out, project = (os.path.abspath(x) for x in (a.repo, a.out, a.project))
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(os.path.dirname(project), "serve_%s_%s" % (a.prefix, a.maker))
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": a.maker,
                   "manufacturers": {a.maker: {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *x: webui_shot.api(url, m, *x)                  # noqa: E731
    staged = {}
    try:
        with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
            staged = json.load(f)
    except OSError:
        pass
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": a.width, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", a.maker)
            time.sleep(1)
            if a.era:
                api("ui.set_era", a.era)
                time.sleep(2)
            shot = lambda n: page.screenshot(path=os.path.join(out, "%s_%s.png" % (a.prefix, n)))  # noqa: E731
            for tab in a.tabs.split(","):
                api("ui.select_tab", tab)
                time.sleep(4)
                settled(url, tab)
                for _ in range(3):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.5)
                name = a.name if tab == "scenes" else tab
                if tab in ("images", "video"):
                    rel = next(iter(staged.get({"images": "image"}.get(tab, tab)) or {}), "")
                    # a click on the row, as a user picks it
                    api("ui.set", tab, "search", os.path.basename(rel))
                    time.sleep(2)
                    page.locator(".img-tbl, .vid-tbl").first.get_by_text(os.path.basename(rel)).first.click()
                elif a.scene:
                    if a.scene.startswith("/"):
                        api("text_scenes.select", a.scene)
                    elif a.scene != "-":                    # "-": the calls in --do pick it
                        page.get_by_text(a.scene, exact=False).first.click()
                    time.sleep(4)
                    for m, *args in json.loads(a.do or "[]"):
                        print(m, args, api(m, *args), flush=True)
                time.sleep(6)
                if tab == "video":
                    for _ in range(60):
                        if page.locator(".vid-screen video").count() == 2:
                            break
                        time.sleep(1)
                on = wipe(page, tab) if a.prefix == "after" else False
                if tab == "video" and on:
                    play_check(page)
                page.mouse.move(5, 5)
                time.sleep(1)
                shot(name)
                if tab == "scenes" and on and a.maker == "stern":
                    scene_check(page, api, lambda: webui_shot.state(url).get("text_scenes") or {})
                    shot(name + "_play")
                    api("text_scenes.tree_play", False)
                    time.sleep(3)
                if a.gif and on:
                    drag_gif(page, STAGE[tab], os.path.join(out, "after_%s-motion.gif" % name))
            print("page errors:", errors[:8], flush=True)
            browser.close()
    finally:
        webui_shot.stop_all()


CLOCKS = """() => [...document.querySelectorAll('.vid-screen video')].map((v) =>
  ({t: +v.currentTime.toFixed(3), d: +v.duration.toFixed(2), paused: v.paused, muted: v.muted, rate: +v.playbackRate.toFixed(3)}))"""


def scene_check(page, api, st):
    """The original beside the scene; a drag on the picture moves the line and nothing else; Play
    runs both sides."""
    s = st()
    before = json.dumps(s.get("tree_view", {}).get("hits"))
    box = page.locator(".sc-cover").bounding_box()
    page.mouse.move(box["x"] + box["width"] * .5, box["y"] + box["height"] * .5)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * .3, box["y"] + box["height"] * .4, steps=5)
    page.mouse.up()
    print("line at", page.locator(".sc-cover").get_attribute("aria-valuenow"),
          "scene untouched:", before == json.dumps(st().get("tree_view", {}).get("hits")), flush=True)
    if (s.get("tree_view") or {}).get("frames", 1) < 2:
        return
    api("text_scenes.tree_play", True)
    page.wait_for_function("() => { const c = document.querySelectorAll('canvas.tree-frame'); return c.length === 2 && c[0].dataset.src && c[1].dataset.src; }", timeout=60000)
    for _ in range(4):
        time.sleep(0.4)
        print("playing", page.evaluate("() => [document.querySelector('.tree-playing').textContent, ...[...document.querySelectorAll('canvas.tree-frame')].map((c) => c.dataset.src.split(/[\\\\/]/).pop())]"), flush=True)


def play_check(page):
    """Both clips run together off one Play; print the two clocks."""
    page.locator(".vid-transport button").first.click()
    for _ in range(8):
        time.sleep(0.3)
        print("playing", page.evaluate(CLOCKS), flush=True)
    page.locator(".vid-transport button").first.click()
    time.sleep(0.5)
    print("paused ", page.evaluate(CLOCKS), flush=True)
    page.locator(".vid-seek").first.evaluate("(e) => { e.value = e.max * 0.4; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    time.sleep(0.8)
    print("seeked ", page.evaluate(CLOCKS), flush=True)
    page.locator(".vid-cover").first.dblclick(position={"x": 60, "y": 60})
    time.sleep(1.5)
    print("full   ", page.evaluate("""() => { const b = document.querySelector('.vid-cover').getBoundingClientRect();
      return [b.width, b.height, innerWidth, innerHeight, document.querySelectorAll('.vid-full').length]; }"""), flush=True)
    page.keyboard.press("Escape")
    time.sleep(1)
    page.locator(".wipe-switch button").first.click()
    time.sleep(1)
    print("side   ", page.evaluate(CLOCKS), "full", page.locator(".vid-full").count(), flush=True)
    page.locator(".wipe-switch button").nth(1).click()
    time.sleep(1.5)
    page.locator(".vid-cover").first.focus()
    for k in ("Home", "ArrowRight", "ArrowRight", "ArrowRight", "ArrowRight", "ArrowRight", "ArrowRight",
              "ArrowRight", "ArrowRight", "ArrowRight", "ArrowRight"):
        page.keyboard.press(k)
    print("keys   ", page.locator(".vid-cover").get_attribute("aria-valuenow"), flush=True)


if __name__ == "__main__":
    main()
