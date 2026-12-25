"""PAD-2479 proof shots: the Split vocals and music window, its waveforms and the parting.

    python scripts/shot_pad2479.py <repo to run> <out dir> <song.wav> <job>

job: before / after   <job>_split-working.png and <job>_split-done.png
     motion           after_split-parts-motion.gif, filmed at real speed, the parting then once more slowed down
     reduced          the same split under reduced motion: nothing may move (prints what it found, exit 1 if not)
     light, narrow    after-look checks: the finished window in the light theme / a narrow window

Serves <repo> on scratch settings with the song as a sound's replacement, and runs the real splitter on the processor.
"""
import base64
import io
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
from shot_pad1916 import SONGS, tone  # noqa: E402
from shot_pad2286 import LAUNCHER  # noqa: E402

DONE = "document.querySelectorAll('.aud-split-part').length === 2"
AT = "[...document.querySelectorAll('.aud-split-strip')].map(e => e.style.getPropertyValue('--at'))"
SPY = """try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}
window.__players = []; const A = window.Audio;
window.Audio = function (...a) { const x = new A(...a); window.__players.push(x); return x; };
window.__raf = 0; const R = window.requestAnimationFrame.bind(window);
window.requestAnimationFrame = (f) => { window.__raf++; return R(f); };"""


class Film:
    """What the page really shows, as Chrome hands it over, with the times it was drawn."""

    def __init__(self, page):
        self.page, self.frames = page, []
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._got)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95})

    def _got(self, e):
        self.frames.append((e["metadata"]["timestamp"], base64.b64decode(e["data"])))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    def stop(self):
        self.cdp.send("Page.stopScreencast")
        return self.frames


def gif(path, frames, box, parting, end):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype("arial.ttf", 15)
    shown = [(t, b) for t, b in frames if t <= end]
    out = []

    def add(b, ms, word):
        im = Image.open(io.BytesIO(b)).convert("RGB").crop(box)
        f = Image.new("RGB", (im.width, im.height + 26), (245, 245, 242))
        ImageDraw.Draw(f).text((8, 4), word, fill=(20, 20, 20), font=font)
        f.paste(im, (0, 26))
        out.append((f.quantize(256, kmeans=3, dither=0), ms))
    keep, last = [], 0
    for t, b in shown:                              # 25 frames a second while it parts, 12 while a part plays
        if t - last >= (0.035 if parting[0] <= t <= parting[1] else 0.08):
            keep.append((t, b))
            last = t
    for (t, b), nxt in zip(keep, [k[0] for k in keep[1:]] + [keep[-1][0] + 1]):
        add(b, max(20, int(1000 * (nxt - t))), "Real speed")
    slow = [k for k in keep if parting[0] - 0.1 <= k[0] <= parting[1]]
    for (t, b), nxt in zip(slow, [k[0] for k in slow[1:]] + [slow[-1][0] + 0.2]):
        add(b, int(5000 * min(0.2, nxt - t)), "The parting, 5 times slower")
    out[0][0].save(path, save_all=True, append_images=[f for f, _ in out[1:]], duration=[m for _, m in out],
                   loop=0, optimize=False)
    print("gif: %d frames, %.1f MB" % (len(out), os.path.getsize(path) / 1e6))


def main():
    repo, out, song = (os.path.abspath(a) for a in sys.argv[1:4])
    job = sys.argv[4]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2479-")
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums, payloads
    cache = payloads.cache_root()
    project = os.path.join(scratch, "proj")
    for k, rel in enumerate(SONGS):
        tone(os.path.join(project, rel), 2, -10, 196 + 30 * k)
    checksums.generate_checksums(project)
    mine = os.path.join(scratch, "mine", "My song.wav")
    os.makedirs(os.path.dirname(mine))
    shutil.copyfile(song, mine)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"audio": {SONGS[0]: mine}}, f)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "theme": "light" if job == "light" else "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_PAYLOAD_DIR": cache})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    bad = []
    try:
        with sync_playwright() as p:
            size = {"width": 420, "height": 800} if job == "narrow" else {"width": 1400, "height": 900}
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport=size)
            page.on("pageerror", lambda e: bad.append("page error: %s" % e))
            if job == "reduced":
                page.emulate_media(reduced_motion="reduce")
            if job == "light":
                page.emulate_media(color_scheme="light")
            page.add_init_script(SPY)
            # a driven page stands still unless told otherwise
            page.goto(url + ("" if job == "before" else ("&" if "?" in url else "?") + "motion=1"))
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(0.7)
            api("ui.set_era", "spike2")
            time.sleep(0.7)
            api("ui.select_tab", "audio")
            page.wait_for_function("document.body.innerText.includes('idx0003.wav')", timeout=30000)
            time.sleep(1.5)
            shot = lambda n: page.screenshot(path=os.path.join(out, n + ".png"))      # noqa: E731
            api("audio.menu_action", "split", SONGS[0], [SONGS[0]])
            go = page.get_by_role("button", name="Split the song")
            go.wait_for(timeout=10000)
            time.sleep(1)
            film = Film(page) if job == "motion" else None
            if film:
                page.wait_for_timeout(700)
            go.click()
            if job in ("before", "after"):
                page.wait_for_function("/^[3-9][0-9]%$/.test((document.querySelector('.aud-split-pct')||{}).textContent)",
                                       timeout=120000)
                shot(job + "_split-working")
            page.wait_for_function(DONE, timeout=120000)
            t_done = time.time()
            if job == "motion":
                page.wait_for_timeout(2000)
                for i in (0, 1):
                    page.locator(".aud-split-part .aud-split-play").nth(i).click()
                    page.wait_for_timeout(3200)
                page.locator(".aud-split-part .aud-split-play").nth(1).click()
                page.wait_for_timeout(600)
                frames, end = film.stop(), time.time()
                # the wait for the splitter is cut down to its last second and a half
                frames = [f for f in frames if f[0] >= t_done - 1.5]
                b = page.locator(".modal").bounding_box()
                box = (int(b["x"]) - 12, int(b["y"]) - 12, int(b["x"] + b["width"]) + 12, int(b["y"] + b["height"]) + 12)
                gif(os.path.join(out, "after_split-parts-motion.gif"), frames, box, (t_done - 0.15, t_done + 1.5), end)
            elif job == "reduced":
                page.wait_for_function("document.querySelectorAll('.aud-split-part canvas').length === 4")
                one = page.screenshot()
                n1 = page.evaluate("window.__raf")
                page.wait_for_timeout(1000)
                if page.screenshot() != one:
                    bad.append("the finished window still moved")
                n2 = page.evaluate("window.__raf")
                page.locator(".aud-split-play").first.click()
                seen = set()
                for _ in range(30):
                    seen.add(page.evaluate(AT)[0])
                    page.wait_for_timeout(100)
                print("frames asked for in an idle second:", n2 - n1, "| playhead places in 3 s of play:", sorted(seen))
                if len(seen) > 5 or len(seen) < 3:
                    bad.append("the playhead does not step once a second")
                if page.locator(".aud-split-part .snd-bars").count():
                    bad.append("level bars are shown")
            else:
                time.sleep(1.5)
                if job == "after":
                    page.locator(".aud-split-play").first.click()
                    time.sleep(4)
                shot({"before": "before_split-done", "after": "after_split-done"}.get(job, "check_" + job))
                if job in ("light", "narrow"):          # both parts play, seek, and only one at a time
                    play = page.locator(".aud-split-play")
                    now = lambda: page.evaluate("window.__players.filter(a => !a.paused).map(a => a.currentTime)")  # noqa: E731
                    for i in (0, 1):
                        play.nth(i).click()
                        page.wait_for_timeout(700)
                        a = now()
                        page.wait_for_timeout(700)
                        z = now()
                        if not (len(a) == len(z) == 1 and z[0] > a[0]):
                            bad.append("part %d does not play alone: %s %s" % (i, a, z))
                    s = page.locator(".aud-split-strip").first.bounding_box()
                    page.mouse.click(s["x"] + s["width"] / 2, s["y"] + s["height"] / 2)
                    page.wait_for_timeout(400)
                    at = [float(v or 0) for v in page.evaluate(AT)]
                    if abs(at[0] - 0.5) > 0.02 or at[1]:
                        bad.append("a click in the middle of the first strip put the playheads at %s" % at)
                    play.nth(0).click()
                    page.wait_for_timeout(600)
                    t = now()
                    print("after a click half way along, Play goes on from", t)
                    if not t or t[0] < 10:
                        bad.append("Play does not start where the strip was clicked")
                    wide = page.evaluate("(() => { const b = document.querySelector('.modal .bd'); return b.scrollWidth - b.clientWidth; })()")
                    if wide > 0:
                        bad.append("the window's content is %d px too wide" % wide)
                    # closed and opened again: no second parting
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(500)
                    if now():
                        bad.append("a part plays on with the window closed")
                    page.evaluate("window.__part = 0; new MutationObserver(() => { if (document.querySelector('.aud-split-parts.part,"
                                  " .aud-split-parts.wait')) window.__part++; }).observe(document, {subtree: true, childList: true, attributes: true})")
                    api("audio.menu_action", "split", SONGS[0], [SONGS[0]])
                    page.wait_for_function(DONE)
                    page.wait_for_timeout(1200)
                    if page.evaluate("window.__part"):
                        bad.append("the parting showed a second time")
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except Exception:                           # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)
    print(job, "FAILED: " + "; ".join(bad) if bad else "ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
