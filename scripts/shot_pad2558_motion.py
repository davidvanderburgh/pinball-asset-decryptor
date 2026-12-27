"""PAD-2558: a theme change on the Images, Video, Scenes and Themes tabs, as a strip of frames and a looping GIF.

    python scripts/shot_pad2558_motion.py <out-dir> <prefix> [images video scenes themes]

Writes <prefix>_<screen>-theme.png and <prefix>_<screen>-theme-motion.gif, from a project made up in shot_pad2558_project.py.
The strip is filmed in real time and says how long after the pick each frame is; the GIF is stepped by hand
(shot_pad2294_motion.py).  The same script films older code.  PAD_SHOT_CHECK=1 makes no files: it times three picks a screen
and fails when a fade is not a third of a second, or the picture under it changes again while it fades.  PAD_SHOT_STILL=1
does the same with reduced motion, and fails if anything between the two themes is seen.
"""
import io
import os
import shutil
import sys
import tempfile
import time

from PIL import Image, ImageChops

import shot_pad2294 as S
import shot_pad2294_motion as M
import shot_pad2558_project as PR
import webui_shot

S.make_settings = PR.make
STILL = bool(os.environ.get("PAD_SHOT_STILL"))
CHECK = STILL or bool(os.environ.get("PAD_SHOT_CHECK"))
VIEW = {"width": 1500, "height": 1050}
FROM, TO = 2, 3
SCREENS = {"images": ("images.select", PR.PIC, ".thumb.img-pic"),
           "video": ("video.select", PR.CLIP, ".vid-screen"),
           "scenes": ("text_scenes.select", "/g/scene1", ".scenes-canvas"),
           "themes": (None, None, ".cpane, .cp-side, .cp-bar")}


class Film(M.Film):
    many = True


def settle(page):
    """Waits until two looks half a second apart are the same."""
    old = None
    for _ in range(24):
        now = page.screenshot()
        if now == old:
            return
        old = now
        time.sleep(0.5)


def ready(page, url, tab):
    webui_shot.api(url, "ui.select_tab", tab)
    time.sleep(1.5)
    log = page.get_by_text("Hide log", exact=False)
    if log.count() and log.first.is_visible():
        log.first.click()
    call, what, box = SCREENS[tab]
    if call:
        webui_shot.api(url, call, what)
        page.wait_for_selector(box)
        page.locator(box).last.scroll_into_view_if_needed()
    pick(page, tab, FROM)
    settle(page)


def pick(page, tab, n):
    if tab == "themes":
        page.get_by_role("button", name="Edit look").nth(n - 1).click()
    else:
        page.locator(".imgsets-pick select").first.select_option(str(n))


def area(page, tab):
    """The part of the window that changes, with the picker in it."""
    if tab == "themes":
        return {"x": 230, "y": 60, "width": VIEW["width"] - 230, "height": 900}
    b = page.locator(SCREENS[tab][2]).last.bounding_box()
    top = page.locator(".imgsets-pick").first.bounding_box()["y"] - 14
    bottom = min(b["y"] + b["height"] + 30, VIEW["height"])
    return {"x": 230, "y": top, "width": VIEW["width"] - 260, "height": bottom - top}


def differs(a, b, by=6):
    return max(hi for _, hi in ImageChops.difference(a, b).getextrema()) > by


def strip(page, tab, path):
    """What is seen from the pick on: each look that differs from the one before it, at most 6."""
    clip = area(page, tab)
    seen = [(0, Image.open(io.BytesIO(page.screenshot(clip=clip, animations="allow"))).convert("RGB"))]
    pick(page, tab, TO)
    from_ = time.time()
    while time.time() - from_ < 2.5:
        at = time.time()
        im = Image.open(io.BytesIO(page.screenshot(clip=clip, animations="allow"))).convert("RGB")
        if differs(im, seen[-1][1]):
            seen.append((round(((at + time.time()) / 2 - from_) * 1000), im))
    print(tab, "looks at", [ms for ms, _ in seen], flush=True)
    if len(seen) > 6:
        seen = seen[:5] + seen[-1:]
    s = S.Strip(page, clip)
    s.frames = [("Theme %d" % FROM if not i else "%d ms after picking theme %d" % (ms, TO), im) for i, (ms, im) in enumerate(seen)]
    s.save(path, 3, 0.5)


# Each frame for 2 s: how much of an old picture's copy is up, what is under it (a few points of it), and the bar's sliders.
PROBE = """async () => {
  const { copyOf } = await import(performance.getEntriesByType("resource").find((r) => r.name.includes("core/themefade.js")).name);
  window.probed = new Promise((done) => {
    const t0 = performance.now(), log = [];
    const tick = () => {
      const up = [...document.querySelectorAll("canvas.theme-fade")].filter((c) => c.style.visibility === "visible" && c.offsetWidth).pop();
      let under = null;
      if (up) {
        const got = copyOf(up.parentElement, up).c, g = got.getContext("2d");
        under = [0.35, 0.5, 0.65].map((x) => [...g.getImageData(got.width * x, got.height * 0.45, 1, 1).data].join()).join("/");
      }
      log.push({ ms: performance.now() - t0, up: up ? Number(getComputedStyle(up).opacity) : 0, under,
        nums: [...document.querySelectorAll(".cpd-body input[type=range]")].map((i) => i.value).join() });
      if (performance.now() - t0 < 2000) requestAnimationFrame(tick); else done(log);
    };
    requestAnimationFrame(tick);
  });
}"""


def far(a, b, by=6):
    """Whether two looks under a copy are ones an eye can tell apart (a clip's still and its first frame are not)."""
    return any(abs(int(x) - int(y)) > by for x, y in zip(a.replace("/", ",").split(","), b.replace("/", ",").split(",")))


def check(page, tab):
    """What went wrong with three picks, as words."""
    bad = []
    for n in (TO, FROM, TO):
        page.evaluate(PROBE)
        pick(page, tab, n)
        log = page.evaluate("window.probed")
        if tab == "themes":
            looks = [log[0]] + [b for a, b in zip(log, log[1:]) if b["nums"] != a["nums"]]
            steps, start, end = len(looks) - 1, looks[min(1, len(looks) - 1)]["ms"], looks[-1]["ms"]
            still_ok, under = steps == 1, 1
        else:
            fading = [f for f in log if 0 < f["up"] < 1]
            steps = len(fading)
            start, end = (fading[0]["ms"], fading[-1]["ms"]) if fading else (0, 0)
            still_ok = not any(f["up"] for f in log)
            under = sum(far(a["under"], b["under"]) for a, b in zip(fading, fading[1:])) + bool(fading)
        print("%s: %d steps in %d ms, %d picture(s) under it" % (tab, steps, end - start, under), flush=True)
        if STILL and not still_ok:
            bad.append("%s: moved with reduced motion" % tab)
        if not STILL and not (steps > 4 and 250 <= end - start <= 360 and under == 1):
            bad.append("%s: not one fade of a third of a second" % tab)
        settle(page)
    return bad


def film(page, tab):
    f = Film(page, area(page, tab), 0.55)
    f.start()
    f.still(900)
    for n in (TO, FROM):
        pick(page, tab, n)
        f.run(900)
        f.still(900)
    return f


def main():
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2558-")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        proc, url = S.serve(scratch)
        try:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page = S.open_page(p, url, "" if STILL else "1", **({"reduced_motion": "reduce"} if STILL else {}))
            page.set_viewport_size(VIEW)
            page.set_default_timeout(15000)
            tabs = sys.argv[3:] or list(SCREENS)
            if CHECK:
                bad = []
                for i, tab in enumerate(tabs):
                    if i:                                # a page each: Themes after Scenes in one crashes the headless browser
                        page.context.browser.close()
                        page = S.open_page(p, url, "" if STILL else "1", **({"reduced_motion": "reduce"} if STILL else {}))
                        page.set_viewport_size(VIEW)
                        page.set_default_timeout(15000)
                    ready(page, url, tab)
                    bad += check(page, tab)
                sys.exit("\n".join(bad) or 0)
            for tab in tabs:
                ready(page, url, tab)
                name = os.path.join(out, "%s_%s-theme" % (prefix, tab))
                strip(page, tab, name + ".png")
                pick(page, tab, FROM)
                settle(page)
            for tab in tabs:
                page = S.open_page(p, url, "1")          # a page of its own: once its clock is held it stays held
                page.set_viewport_size(VIEW)
                page.set_default_timeout(15000)
                ready(page, url, tab)
                film(page, tab).save(os.path.join(out, "%s_%s-theme-motion.gif" % (prefix, tab)), False)
                page.context.browser.close()
        finally:
            proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
