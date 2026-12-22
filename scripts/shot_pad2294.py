"""PAD-2294 proof shots: how a tab, a dialog, a menu, a toast and a button move, as strips of frames.

    python scripts/shot_pad2294.py <out-dir> <prefix> [screen ...]

Writes <out-dir>/<prefix>_<screen>.png for tab, dialog, menu, toast and button. Each strip holds the page's clock still and
sets every running animation to the time under the frame, so a frame shows exactly what that moment looks like. Run from code
older than the motion, the frames show the end state at once. PAD_SHOT_ZOOM (1.25) and PAD_SHOT_THEME (light) change the look.
"""

import io
import json
import os
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

HOST = os.path.join(REPO, "scripts", "shot_pad2294_host.py")
# A message's time line runs on its own time, so it is only moved for the picture that shows it.
SET = """([t, line]) => { for (const a of document.getAnimations()) {
  if ((a.animationName === "toast-time") !== line) { a.pause(); continue; }
  const n = a.effect && a.effect.getComputedTiming();
  if (!n || n.iterations === Infinity) continue;
  a.pause(); a.currentTime = t; } }"""


def make_settings(scratch):
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(project, exist_ok=True)
    s = {"disclaimer_accepted": True, "getting_started_at_launch": False, "manufacturers": {
        "stern": {"extract_output": project, "write_assets": project}}}
    if os.environ.get("PAD_SHOT_THEME"):
        s["theme"] = os.environ["PAD_SHOT_THEME"]
    path = os.path.join(scratch, "settings_in.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    return path


def serve(scratch):
    return webui_shot.start_server(make_settings(scratch), scratch, app_cmd=[sys.executable, HOST], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})


def open_page(p, url, motion="1", **kw):
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 820}, **kw)
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
    page.goto(url + ("&motion=" + motion if motion else ""))
    page.wait_for_function("window.__padReady === true", timeout=60000)
    if os.environ.get("PAD_SHOT_ZOOM"):
        webui_shot.api(url, "shell.zoom", float(os.environ["PAD_SHOT_ZOOM"]))
    time.sleep(1.5)
    return page


class Strip:
    def __init__(self, page, clip):
        self.page, self.clip, self.frames = page, clip, []

    def shot(self, label):
        png = self.page.screenshot(clip=self.clip, animations="allow")
        self.frames.append((label, Image.open(io.BytesIO(png)).convert("RGB")))

    def at(self, times, word="", line=False):
        for t in times:
            self.page.evaluate(SET, [t, line])
            self.shot("%s%d ms" % (word, t))

    def save(self, path, cols=3, scale=1):
        self.frames = [(label, im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS))
                       for label, im in self.frames]
        font = ImageFont.truetype("arial.ttf", 17)
        w, h = self.frames[0][1].size
        rows = (len(self.frames) + cols - 1) // cols
        out = Image.new("RGB", (cols * (w + 10) + 10, rows * (h + 38) + 6), (245, 245, 242))
        d = ImageDraw.Draw(out)
        for i, (label, im) in enumerate(self.frames):
            x, y = 10 + (i % cols) * (w + 10), 6 + (i // cols) * (h + 38)
            d.text((x + 2, y + 2), label, fill=(20, 20, 20), font=font)
            out.paste(im, (x, y + 26))
        out.save(path)
        print("shot", path, out.size, flush=True)


def hold(page):
    """The page's own timers stand still from here on, so nothing ends while the frames are taken."""
    page.clock.pause_at(page.evaluate("Date.now()") + 50)


def shot_tab(page, url, path):
    webui_shot.api(url, "ui.select_tab", "network")
    page.wait_for_selector(".net-page, .page h1")
    webui_shot.api(url, "ui.select_tab", "extract")
    time.sleep(1.2)
    s = Strip(page, {"x": 0, "y": 60, "width": 620, "height": 330})
    s.shot("Before the click")
    hold(page)
    webui_shot.api(url, "ui.select_tab", "network")
    page.evaluate("async () => { while (!/Network/.test((document.querySelector('.main h1') || {}).textContent || '')) "
                  "await new Promise((r) => queueMicrotask(() => { const c = new MessageChannel(); c.port1.onmessage = r; c.port2.postMessage(0); })); }")
    s.at([0, 40, 80, 120, 160])
    s.save(path)


def open_menu(page):
    page.evaluate("document.querySelector('button[aria-label=\"Settings\"], button[aria-label*=\"ettings\"]').click()")


def shot_menu(page, url, path):
    s = Strip(page, {"x": 900, "y": 0, "width": 380, "height": 420})
    hold(page)
    open_menu(page)
    s.at([0, 40, 80, 160], "Opening, ")
    page.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    page.clock.run_for(40)
    page.evaluate("document.body.dispatchEvent(new MouseEvent('mousedown', {bubbles: true}))")
    s.at([0, 40, 80, 119], "Closing, ")
    s.save(path, 4)


def shot_dialog(page, url, path):
    s = Strip(page, {"x": 200, "y": 60, "width": 880, "height": 660})
    hold(page)
    webui_shot.api(url, "ui.settings_action", os.environ.get("PAD_SHOT_DIALOG", "report_problem"))
    page.wait_for_selector(".scrim .modal", state="attached")
    s.at([0, 60, 120, 240], "Opening, ")
    page.evaluate("[...document.querySelectorAll('.scrim .modal .hd button')].pop().click()")
    for _ in range(40):
        if not page.locator(".scrim").count():
            break
        time.sleep(0.05)
    s.at([0, 40, 80, 119], "Closing, ")
    s.save(path, 4, 0.55)


def shot_toast(page, url, path):
    s = Strip(page, {"x": 800, "y": 560, "width": 480, "height": 260})
    webui_shot.api(url, "ui.shot_toast", "Report saved: godzilla.zip", "info", 6000)
    time.sleep(1.0)
    s.shot("One message")
    hold(page)
    first = webui_shot.state(url)["shell"]["toasts"][-1]["id"]
    webui_shot.api(url, "ui.shot_toast", "Checked the machine: it answers.\nIts card is the 1.17 build.", "info", 6000)
    page.wait_for_function("document.querySelectorAll('.toast').length === 2", polling=50)
    s.at([0, 80, 160, 240], "A second arrives, ")
    s.at([3000], "Time left, ", line=True)
    webui_shot.api(url, "ui.dismiss_toast", first)
    time.sleep(0.3)
    s.at([0, 60, 119], "The first leaves, ")
    s.save(path)


def shot_button(page, url, path):
    webui_shot.api(url, "network.open_sub", "remote")
    webui_shot.api(url, "ui.shot_check", "ready")
    b = page.locator("button", has_text="Check connection")
    b.scroll_into_view_if_needed()
    time.sleep(1)
    box = b.bounding_box()
    s = Strip(page, {"x": box["x"] - 175, "y": box["y"] - 14, "width": 620, "height": 84})
    s.shot("At rest")
    hold(page)
    b.evaluate("(b) => b.click()")
    time.sleep(0.4)
    s.at([0], "Working, ")
    s.at([160], "Working, ")
    # the tick is stopped the moment it is there, before it has drawn itself
    page.evaluate("""() => { const t = new MutationObserver(() => {
      if (!document.querySelector('.btn-tick')) return;
      t.disconnect(); document.getAnimations().forEach((a) => { a.pause(); }); });
      t.observe(document.body, { childList: true, subtree: true }); }""")
    webui_shot.api(url, "ui.shot_check", "ok")
    time.sleep(0.4)
    s.at([0, 80, 160, 240], "It worked, ")
    page.clock.run_for(3000)
    time.sleep(0.3)
    s.shot("Afterwards")
    s.save(path, 2)


def main():
    out_dir, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    names = sys.argv[3:] or ["tab", "dialog", "menu", "toast", "button"]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2294-")
    proc, url = serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            for name in names:
                page = open_page(p, url)
                try:
                    globals()["shot_" + name](page, url, os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
                finally:
                    page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
