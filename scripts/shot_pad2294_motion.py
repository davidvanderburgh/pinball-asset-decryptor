"""PAD-2294: the motion itself, as looping GIFs.

    python scripts/shot_pad2294_motion.py <out-dir> <prefix> [tab dialog menu toast button playfield]

Writes <prefix>_<screen>-motion.gif.  The page's clock and every animation on it are stepped by hand, 20 ms a frame, so
the GIF runs at the app's real speed however long a screenshot takes.  With prefix "after" the moves are then shown again
five times slower.  "playfield" shows that window's save dialog with its own code and stylesheet, on an empty page.
"""
import io
import os
import shutil
import sys
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont

import shot_pad2294 as S
import webui_shot

STEP, SLOW, BAR = 20, 5, 30
# Every animation is stopped the moment it starts, and from then on only __step moves it.
DRIVE = """() => {
  const born = new Map(); let now = 0;
  const look = () => { for (const a of document.getAnimations()) if (!born.has(a)) { a.pause(); a.currentTime = 0; born.set(a, now); } };
  new MutationObserver(look).observe(document, { childList: true, subtree: true, attributes: true });
  window.__step = (ms) => { look(); now += ms;
    for (const [a, from] of [...born]) {
      if (a.playState === 'idle' || a.playState === 'finished') { born.delete(a); continue; }
      if (a.effect.target && a.effect.target.classList.contains('held')) { born.set(a, from + ms); continue; }
      const end = a.effect.getComputedTiming().endTime;
      if (now - from >= end) { a.finish(); born.delete(a); } else a.currentTime = now - from;
    } };
  look(); }"""


class Film:
    many = False                                     # every frame gets its own 256 colours: a fade of the whole page

    def __init__(self, page, clip, scale=1.0):
        self.page, self.clip, self.scale, self.frames, self.mouse = page, clip, scale, [], None

    def start(self):
        S.hold(self.page)
        self.page.evaluate(DRIVE)
        self.page.clock.run_for(50)

    def grab(self, ms, moving):
        im = Image.open(io.BytesIO(self.page.screenshot(clip=self.clip, animations="allow"))).convert("RGB")
        if self.mouse:
            x, y = self.mouse[0] - self.clip["x"], self.mouse[1] - self.clip["y"]
            arrow = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (13, 12)]
            ImageDraw.Draw(im).polygon([(x + a, y + b) for a, b in arrow], fill="white", outline="black")
        if self.scale != 1:
            im = im.resize((round(im.width * self.scale), round(im.height * self.scale)), Image.LANCZOS)
        self.frames.append((im, ms, moving))

    def still(self, ms):
        """Nothing moves: one frame for all of it."""
        self.page.evaluate("(ms) => __step(ms)", ms)
        self.page.clock.run_for(ms)
        time.sleep(0.05)
        self.grab(ms, False)

    def run(self, ms, step=STEP, moving=True):
        self.grab(step, moving)
        for _ in range(ms // step):
            self.page.evaluate("(ms) => __step(ms)", step)
            self.page.clock.run_for(step)
            self.grab(step, moving)

    def until(self, js):
        """The app has answered (that takes real time, which is not filmed)."""
        end = time.time() + 15
        while not self.page.evaluate(js):
            if time.time() > end:
                raise SystemExit("never came: " + js)
            self.page.clock.run_for(16)
            time.sleep(0.02)

    def click(self, x, y):
        self.move(x, y)
        self.page.mouse.click(x, y)

    def move(self, x, y):
        self.mouse = (x, y)
        self.page.mouse.move(x, y)

    def over(self, locator):
        b = locator.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def save(self, path, slow):
        font = ImageFont.truetype("arial.ttf", 16)
        shown = [(im, ms, "Real speed") for im, ms, _ in self.frames]
        if slow:
            shown += [(im, ms * SLOW if moving else min(ms, 500), "Slowed down %d times" % SLOW)
                      for im, ms, moving in self.frames if moving or ms >= 300]
        out, times = [], []
        for im, ms, word in shown:
            f = Image.new("RGB", (im.width, im.height + BAR), (245, 245, 242))
            ImageDraw.Draw(f).text((8, 6), word, fill=(20, 20, 20), font=font)
            f.paste(im, (0, BAR))
            if out and f.tobytes() == out[-1].tobytes():
                times[-1] += ms
            else:
                out.append(f)
                times.append(ms)
        pick = out[::max(1, len(out) // 12)]
        sheet = Image.new("RGB", (pick[0].width, pick[0].height * len(pick)))
        for i, f in enumerate(pick):
            sheet.paste(f, (0, i * f.height))
        pal = sheet.quantize(256, method=Image.Quantize.MEDIANCUT)
        done = [f.quantize(256, method=Image.Quantize.MEDIANCUT) if self.many else f.quantize(palette=pal, dither=Image.Dither.NONE)
                for f in out]
        done[0].save(path, save_all=True, append_images=done[1:], duration=times, loop=0, optimize=False, disposal=1)
        print("film", path, done[0].size, len(done), "frames", sum(times), "ms", os.path.getsize(path) // 1024, "KB", flush=True)


def film_tab(page, url):
    for t in ("extract", "select_card", "extract"):
        rail(page, t).click()
        time.sleep(1)
    f = Film(page, {"x": 0, "y": 60, "width": 900, "height": 520})
    f.start()
    f.move(*f.over(rail(page, "extract")))
    f.still(700)
    for t, h1 in (("select_card", "Select card"), ("extract", "Extract")):
        f.click(*f.over(rail(page, t)))
        f.until("(document.querySelector('main.main h1') || {}).textContent === '%s'" % h1)
        f.run(260)
        f.still(900)
    return f


def rail(page, tab):
    return page.get_by_text({"extract": "Extract", "select_card": "Select card"}[tab], exact=True).first


def film_dialog(page, url):
    f = Film(page, {"x": 0, "y": 0, "width": 1280, "height": 820}, 0.7)
    f.start()
    f.move(*f.over(page.locator("button", has_text="Report a problem").first))
    f.still(700)
    f.click(*f.mouse)
    f.until("!!document.querySelector('.scrim .modal')")
    f.run(260)
    f.still(700)
    close = page.locator(".scrim .modal .hd button").last
    time.sleep(1)                                    # the computer's details arrive and the dialog grows
    f.move(*f.over(close))
    f.still(400)
    f.move(*f.over(close))
    f.click(*f.mouse)
    f.until("!document.querySelector('.scrim')")
    f.run(220)
    f.still(900)
    return f


def film_menu(page, url):
    f = Film(page, {"x": 700, "y": 0, "width": 580, "height": 560})
    f.start()
    f.move(*f.over(page.locator("button[aria-label*='ettings']").first))
    f.still(700)
    f.click(*f.mouse)
    f.until("!!document.querySelector('body > div > .menu')")
    f.run(260)
    f.still(700)
    f.move(760, 480)
    f.still(300)
    f.click(760, 480)
    f.until("!document.querySelector('body > div > .menu')")
    f.run(220)
    f.still(900)
    return f


def film_toast(page, url):
    count = "document.querySelectorAll('.toast').length"
    f = Film(page, {"x": 760, "y": 520, "width": 520, "height": 300})
    f.start()
    f.move(800, 560)
    f.still(500)
    webui_shot.api(url, "ui.shot_toast", "Report saved: godzilla.zip", "info", 2400)
    f.until(count + " === 1")
    f.run(320)
    f.run(900, 60, False)
    webui_shot.api(url, "ui.shot_toast", "Checked the machine: it answers.\nIts card is the 1.17 build.", "info", 2400)
    f.until(count + " === 2")
    f.run(320)
    f.run(720, 60, False)
    f.run(400)                                       # the first one's time is up in here
    f.move(*f.over(page.locator(".toast .body-text", has_text="Checked")))
    f.run(1500, 60, False)                           # held under the pointer
    f.move(800, 560)
    f.run(780, 60, False)
    f.run(600)
    f.still(700)
    return f


def film_button(page, url):
    webui_shot.api(url, "network.open_sub", "remote")
    webui_shot.api(url, "ui.shot_check", "ready")
    b = page.locator("button", has_text="Check connection")
    b.scroll_into_view_if_needed()
    time.sleep(1)
    box = b.bounding_box()
    f = Film(page, {"x": box["x"] - 175, "y": box["y"] - 14, "width": 620, "height": 130})
    f.start()
    f.move(box["x"] + box["width"] - 12, box["y"] + box["height"] / 2)   # clear of the tick
    f.still(700)
    for end in ("ok", "err"):
        webui_shot.api(url, "ui.shot_check", "ready")
        f.until("[...document.querySelectorAll('button')].some((b) => /Check connection/.test(b.textContent))")
        f.click(*f.mouse)
        f.until("[...document.querySelectorAll('button')].some((b) => /Checking/.test(b.textContent))")
        f.run(200)
        f.run(800, 40, False)
        webui_shot.api(url, "ui.shot_check", end)
        f.until("![...document.querySelectorAll('button')].some((b) => /Checking/.test(b.textContent))")
        f.run(320)
        f.run(720, 40, False)
        f.still(900)
    return f


def film_playfield(page, url):
    pf = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "pfpage")
    js, css = (open(os.path.join(pf, n), encoding="utf-8").read() for n in ("pf.js", "pf.css"))
    fn = js[js.index("  function saveDialog(idx)"):js.index("  // ---- the action row (only without a key panel")]
    page.goto("about:blank")
    page.set_content("""<style>%s</style><body><script>const S = { slots: [] }, api = () => 0;
      const el = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x) e.textContent = x; return e; };
      const btn = (t, f, c) => { const b = el('button', 'btn ' + (c || ''), t); b.onclick = f; return b; };%s</script>""" % (css, fn))
    f = Film(page, {"x": 340, "y": 260, "width": 600, "height": 300})
    f.start()
    f.still(500)
    page.evaluate("saveDialog(0)")
    f.run(260)
    f.still(700)
    f.click(*f.over(page.get_by_text("Cancel", exact=True)))
    f.run(220)
    f.still(900)
    return f


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    names = sys.argv[3:] or ["tab", "dialog", "menu", "toast", "button", "playfield"]
    scratch = tempfile.mkdtemp(prefix="pad2294m-")
    proc, url = S.serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            for name in names:
                page = S.open_page(p, url)
                film = globals()["film_" + name](page, url)
                film.save(os.path.join(out_dir, "%s_%s-motion.gif" % (prefix, name)), prefix == "after")
                page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
