"""PAD-2556: the Partition Explorer's map on real cards: pictures, the motion as a GIF, and its frame times.

    python scripts/shot_pad2556.py <repo> <out dir> <jobs.json> [--headed] [--gif] [--fps] [--light]

jobs.json is a list of {"screen", "mfr", "image", "zoom": [names to click, one after the other], "size": [w, h]}.
Every job is shot on the whole card and after its clicks.  Images are only read; settings are scratch.
"""
import base64
import io
import json
import os
import site
import sys
import tempfile
import time

GAPS = """() => { window.__t = []; window.__long = 0; let last = 0;
  new PerformanceObserver((l) => { window.__long = Math.max(window.__long, ...l.getEntries().map((e) => e.duration)); }).observe({ type: "longtask" });
  const f = (t) => { if (!window.__t) return; if (last && document.querySelector(".pm-stage.moving")) window.__t.push(t - last); last = t; requestAnimationFrame(f); }; requestAnimationFrame(f); }"""


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import webui_shot
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    repo, out, jobs = (os.path.abspath(a) for a in args[:3])
    os.makedirs(out, exist_ok=True)
    with open(jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    scratch = tempfile.mkdtemp(prefix="PAD-2556-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": jobs[0]["mfr"],
                   "theme": "light" if "--light" in flags else "dark",
                   "manufacturers": {j["mfr"]: {} for j in jobs}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles.json")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    parts = lambda: webui_shot.state(url)["partitions"]             # noqa: E731
    from playwright.sync_api import sync_playwright

    def wait(cond, seconds=600):
        end = time.time() + seconds
        while time.time() < end:
            if cond():
                return
            time.sleep(0.1)
        raise SystemExit("never came: %s" % json.dumps(parts().get("map"))[:400])

    def gaps(page, what):
        t, long_ = page.evaluate("() => { const t = window.__t; window.__t = null; return [t, window.__long]; }")
        slow = ["#%d %.0f" % (i, g) for i, g in enumerate(t) if g > 20]     # which frame of the move, and its ms
        t = sorted(t)
        print("  fps %-8s %3d frames, median %.1f ms, 99%% %.1f ms, worst %.1f ms, over 20 ms: %d, longest task %.0f ms %s"
              % (what, len(t), t[len(t) // 2], t[int(len(t) * .99)], t[-1], sum(g > 20 for g in t), long_, slow), flush=True)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless="--headed" not in flags)
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for job in jobs:
                page.set_viewport_size(dict(zip(("width", "height"), job.get("size", [1500, 950]))))
                api("ui.pick_manufacturer", job["mfr"])
                time.sleep(2)
                if page.get_by_text("Got it", exact=True).count():
                    page.get_by_text("Got it", exact=True).first.click()
                api("ui.select_tab", "partitions")
                time.sleep(1.5)
                shots = []
                film = job.get("film")
                if film:
                    cdp = page.context.new_cdp_session(page)
                    cdp.on("Page.screencastFrame", lambda e: (
                        shots.append((e["metadata"]["timestamp"], e["data"])),
                        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})))
                    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92})
                if "--fps" in flags:
                    page.evaluate(GAPS)
                api("partitions.open_image", job["image"])
                page.wait_for_timeout(1400)
                if "--fps" in flags:
                    gaps(page, "split")
                wait(lambda: not parts().get("busy"))
                page.wait_for_timeout(700)
                m = parts()["map"]
                print(job["screen"], "|", [(x["name"], x["size_text"], x["share"], [k["name"] for k in x["kids"]])
                                           for x in m["parts"]], m["note"], flush=True)
                if not film:
                    page.screenshot(path=os.path.join(out, "after_%s.png" % job["screen"]))
                for i, name in enumerate(job.get("zoom", [])):
                    was = json.dumps((parts()["map"] or {}).get("level"))
                    if "--fps" in flags:
                        page.evaluate(GAPS)
                    if name == "..":
                        page.keyboard.press("Escape")
                    elif name == "*":                               # the partition on show, or the largest folder
                        page.locator(".pm-part.on, .pm-dir").first.click(position={"x": 8, "y": 8})
                    else:
                        page.locator('.pm-box[aria-label^="%s,"]' % name).first.click(position={"x": 8, "y": 8})
                    page.mouse.move(5, 5)
                    if not name.startswith("="):
                        page.wait_for_timeout(200)
                        wait(lambda: not parts().get("busy") and json.dumps(parts()["map"]["level"]) != was)
                    page.wait_for_timeout(900)
                    if "--fps" in flags:
                        gaps(page, name)
                    lv = parts()["map"]["level"]
                    print("  ", name, "->", lv and (lv["path"], lv["size_text"], lv["files"], [b["name"] for b in lv["blocks"]][:6]),
                          flush=True)
                    if not film:
                        page.screenshot(path=os.path.join(out, "after_%s-%d.png" % (job["screen"], i + 1)))
                if film:
                    cdp.send("Page.stopScreencast")
                    box = page.locator(".pex-map").bounding_box()
                    gif(shots, box, os.path.join(out, "after_%s-motion.gif" % job["screen"]))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


def gif(shots, box, path):
    """The filmed frames, cropped to the map, each shown as long as it was on the screen (a GIF counts in 1/100 s)."""
    from PIL import Image
    frames, times = [], []
    clock = shown = 0
    for i, (at, data) in enumerate(shots):
        gap = (shots[i + 1][0] - at if i + 1 < len(shots) else 1.0) * 100
        clock += min(gap, 90)
        if clock - shown < 3:                             # viewers slow down anything shorter
            continue
        im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        im = im.crop((int(box["x"]), int(box["y"]), int(box["x"] + box["width"]), int(box["y"] + box["height"])))
        frames.append(im.resize((900, round(im.height * 900 / im.width)), Image.LANCZOS))
        times.append(10 * round(clock - shown))
        shown += round(clock - shown)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=times, loop=0, optimize=True)
    print("gif", path, len(shots), "frames filmed,", len(frames), "kept,", os.path.getsize(path) >> 10, "KB", flush=True)


if __name__ == "__main__":
    main()
