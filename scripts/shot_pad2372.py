"""PAD-2372 screenshots: the Start menu tab on the makers whose modes sit in a title's mode folder.

    python scripts/shot_pad2372.py <repo> <out dir> [--prefix before|after] [--only jjp|spooky|pb]
                                    [--motion]

Serves <repo> on scratch settings and scratch mode folders. Before: the Make group of the maker's left menu, with no
Start menu. After: the tab, with a layout set through its own calls. Nothing is written to a card.
"""
import json
import os
import re
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

IMAGES = os.environ.get("PAD_SHOT_IMAGES", r"E:\D-drive backup 2026-12-23\Pinball\images")
#: maker -> (its card, the call that makes a mode). A Jersey Jack title is known by its file's name alone.
CARDS = {
    "jjp": ("Wonka-v03.03.iso", "jjp_new"),
    "spooky": (os.path.join(IMAGES, "Spooky", "code_H78.pkg"), "spk_new"),
    "pb": (os.path.join(IMAGES, "Pinball Brothers", "pbq0210G.upd"), "pb_new"),
}
MODES = ("First Shot", "Lane Rush", "Ramp Frenzy", "Last Call", "Quiet One")
ROWS = ("0 mode %(lane_rush)s | RUSH HOUR", "0 folder | MULTIBALLS", "1 mode %(first_shot)s",
        "1 mode %(last_call)s | THE LAST CALL", "0 mode %(ramp_frenzy)s", "0 hide mode %(quiet_one)s")


CURSOR = """() => { const c = document.createElement('div');
  c.style.cssText = 'position:fixed;z-index:99999;pointer-events:none;width:0;height:0;left:0;top:0;'
    + 'border:solid transparent;border-width:0 9px 16px 0;border-left:0;filter:drop-shadow(0 0 1px #000);';
  c.innerHTML = '<svg width="16" height="22" style="position:absolute"><path d="M1 1v16l4-4 3 7 3-1-3-7h5z" fill="#fff" stroke="#000"/></svg>';
  document.body.append(c);
  for (const t of ['pointermove', 'mousemove', 'drag', 'dragover'])
    addEventListener(t, (e) => { if (e.clientX || e.clientY) { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; } }, true); }"""


def film(page, path):
    """RAMP FRENZY dragged into the folder, then the preview walked into it: the page's own frames, at their own times."""
    import base64
    import io
    from PIL import Image
    frames = []
    cdp = page.context.new_cdp_session(page)

    def got(e):
        frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
    cdp.on("Page.screencastFrame", got)
    page.evaluate(CURSOR)
    mid = lambda loc: (lambda b: (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2))(loc.bounding_box())   # noqa: E731

    def glide(to, ms=600):
        x0, y0 = at[0]
        for k in range(1, 25):
            f = k / 24
            f = f * f * (3 - 2 * f)
            page.mouse.move(x0 + (to[0] - x0) * f, y0 + (to[1] - y0) * f)
            page.wait_for_timeout(ms / 24)
        at[0] = to
    at = [(560.0, 640.0)]
    page.mouse.move(*at[0])
    cdp.send("Page.startScreencast", {"format": "png", "everyNthFrame": 1})
    page.wait_for_timeout(700)
    grips = page.locator(".sm-grip")
    glide(mid(grips.nth(4)))
    page.wait_for_timeout(250)
    page.mouse.down()
    x, y = mid(grips.nth(3))
    glide((x + 26, y - 8), 900)
    page.wait_for_timeout(500)
    page.mouse.up()
    page.wait_for_timeout(1200)
    for name, times in (("Right flipper", 2), ("Both", 1), ("Right flipper", 2), ("Start", 1), ("Both", 1)):
        b = page.get_by_role("button", name=name, exact=True)
        glide(mid(b), 450)
        for _ in range(times):
            page.mouse.click(*at[0])
            page.wait_for_timeout(750)
    page.wait_for_timeout(900)
    cdp.send("Page.stopScreencast")
    end = time.time()
    ims, ms = [], []
    for k, (t, png) in enumerate(frames):
        gap = round(((frames[k + 1][0] if k + 1 < len(frames) else end) - t) * 100) * 10
        if ims and ms[-1] < 40:            # GIF players slow down frames shorter than this
            ms[-1] += gap
            ims[-1] = png
            continue
        ims.append(png)
        ms.append(max(gap, 10))
    pics = [Image.open(io.BytesIO(p)).convert("RGB") for p in ims]
    w, h = pics[0].size
    pics = [p.crop((round(w * .16), round(h * .05), w, round(h * .8))).quantize(96, dither=Image.Dither.NONE) for p in pics]
    pics[0].save(path, save_all=True, append_images=pics[1:], duration=ms, loop=0, optimize=True)
    print("film:", len(pics), "frames", sum(ms), "ms", os.path.getsize(path) // 1024, "KB", flush=True)


def shoot(repo, out, maker, prefix, pw, size=(1440, 1000)):
    scratch = tempfile.mkdtemp(prefix="pad2372-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": maker}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    for m in ("jjp", "spooky", "pb", "bof", "ap", "dp"):
        env["PAD_%s_MODES_DIR" % m.upper()] = os.path.join(scratch, m + "_modes")
    card, new = CARDS[maker]
    if not os.path.isabs(card):
        card = os.path.join(scratch, card)
        open(card, "wb").close()
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    try:
        api("ui.pick_manufacturer", maker)
        api("ui.set", "extract", "input", card)
        api("ui.select_tab", "modes")
        time.sleep(5)
        for m in MODES:
            api("modes." + new, m)
        if prefix == "after":
            api("ui.select_tab", "titlemenu")
            time.sleep(1)
            files = {}
            for d, _, names in os.walk(env["PAD_%s_MODES_DIR" % maker.upper()]):
                files.update({re.sub(r"^\d+_", "", n[:-5]): n[:-5] for n in names if n.endswith(".mode")})
            rows = [r % {k: files[k] for k in files} for r in ROWS]
            print(maker, "rows set:", api("titlemenu.set_rows", "\n".join(rows)), api("titlemenu.set_count", 45), flush=True)
            api("titlemenu.set_practice", True)
            time.sleep(1)
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0');"
                             " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(4)
        page.screenshot(path=os.path.join(out, "%s_start-menu-%s.png" % (prefix, maker)))
        if "--motion" in sys.argv:
            film(page, os.path.join(out, "%s_start-menu-%s-motion.gif" % (prefix, maker)))
        print(maker, "page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for maker in CARDS:
            if only in ("", maker):
                shoot(repo, out, maker, prefix, pw)


if __name__ == "__main__":
    main()
