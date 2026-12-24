"""PAD-2442: drag the Audio, Images and Video lists' columns in the real page, at several app zooms.

    python scripts/shot_pad2442.py <repo> <out_dir> <prefix>

Serves <repo> with a made-up Stern SAM project of long-named sounds, drags column dividers
at app zoom 1, 0.8 and 1.25, and prints every column's width (CSS px) before and after.  The audio pictures go
to <out_dir>/<prefix>_audio-columns.png (as first opened) and <prefix>_audio-dragged.png.
Needs Playwright and the installed Edge.
"""
import json
import os
import shutil
import site
import struct
import subprocess
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""
SAY = ["Feast your eyes on the ancient mariner's scroll", "Hey look, this guy has an extra ball",
       "Of course no one can see the snooze program so it doesn't really matter what", "Super Jackpot",
       "Coming up next, a wood chipper, grain alcohol and a pool of trouble for", "I am in the house with you",
       "The drunken clam, a great place to abuse your liver", "This just in, man finds extra ball. Can't handle it"]


def make_project(root):
    rate = 24000
    for i in range(40):
        ms = 900 + i * 137
        p = os.path.join(root, "audio", "%02dm%02ds%03d - idx%04d - %s.wav" % (0, ms // 1000, ms % 1000, 300 + i, SAY[i % 8]))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with wave.open(p, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate)
            f.writeframes(struct.pack("<h", 900 + i) * (rate * ms // 1000))
    from PIL import Image
    os.makedirs(os.path.join(root, "images"))
    for i in range(12):
        Image.new("RGB", (128, 32), (20 * i, 90, 40)).save(os.path.join(root, "images", "picture_%03d.png" % i))
    os.makedirs(os.path.join(root, "video"))
    for i in range(4):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x176:rate=30:duration=%d" % (i + 1),
                        "-pix_fmt", "yuv420p", os.path.join(root, "video", "attract_loop_with_a_long_name_%02d.mp4" % i)], check=True)


WIDTHS = """() => { const z = Number(document.documentElement.style.zoom) || 1;
  const t = [...document.querySelectorAll('.tbl')].find((x) => x.offsetParent && x.querySelector('.tr.th .col-grip'));
  const o = {}; [...t.querySelector('.tr.th').children].forEach((c, i) => { o[(c.innerText.trim() || '#' + i).split('\\n')[0]] = Math.round(c.getBoundingClientRect().width / z); });
  const s = t.querySelector('.scroller'); o._view = s.clientWidth; o._content = s.scrollWidth; return o; }"""


def drag(page, label, dx):
    grip = page.locator(".tbl .tr.th .c", has_text=label).filter(visible=True).first.locator(".col-grip")
    grip.scroll_into_view_if_needed()
    b = grip.bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + dx / 2, y); page.mouse.move(x + dx, y)
    page.mouse.up(); time.sleep(0.8)


def run(p, repo, tab, zoom, drags, shots=(), size=(1280, 800)):
    scratch = tempfile.mkdtemp(prefix="pad2442-")
    project = os.path.join(scratch, "family_guy")
    make_project(project)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import checksums
    checksums.generate_checksums(project)
    launcher = os.path.join(scratch, "launch2442.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    try:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        time.sleep(1)
        if tab == "audio":
            webui_shot.api(url, "ui.set_era", "sam")
            time.sleep(1)
        webui_shot.api(url, "ui.select_tab", tab)
        time.sleep(5)
        page.evaluate("(z) => { document.documentElement.style.zoom = String(z); }", zoom)
        time.sleep(1)
        print("== %s, zoom %s" % (tab, zoom), flush=True)
        print("  opened      ", page.evaluate(WIDTHS), flush=True)
        if shots:
            page.screenshot(path=shots[0])
        for label, dx in drags:
            drag(page, label, dx)
            print("  %-12s %+d" % (label, dx), page.evaluate(WIDTHS), flush=True)
        if shots:
            page.screenshot(path=shots[1])
        print("  page errors:", errors, flush=True)
        browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


def case(args):
    """One tab at one zoom, in a process of its own (its own server, browser and scratch folder)."""
    import contextlib
    import io
    from playwright.sync_api import sync_playwright
    said = io.StringIO()
    with contextlib.redirect_stdout(said), sync_playwright() as p:
        run(p, *args)
    return said.getvalue()


def main():
    from concurrent.futures import ProcessPoolExecutor
    repo, out, pre = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    sys.stdout.reconfigure(encoding="utf-8")
    shots = [os.path.join(out, "%s_audio-%s.png" % (pre, n)) for n in ("columns", "dragged")]
    audio = [("Original Track", 200), ("Format", -60), ("Replacement", -40)]
    images = [("Original Image", 100), ("Format", 40), ("Replacement", 40)]
    video = [("Original Video", 100), ("Format", 40), ("Replacement", 40)]
    cases = [(repo, "audio", 1, audio, shots, (1440, 1000)), (repo, "audio", 1, audio)]
    for z in (0.8, 1.25):
        cases += [(repo, "audio", z, audio), (repo, "images", z, images), (repo, "video", z, video)]
    with ProcessPoolExecutor(3) as pool:            # three at a time, so the PC stays usable
        for text in pool.map(case, cases):
            print(text, flush=True)


if __name__ == "__main__":
    main()
