"""PAD-2819: the Refresh button, and the two freezes behind it, in the real app on a scratch settings folder.

    python scripts/shot_pad2819.py before|after OUT_DIR --part players|stuck|motion [--engine msedge|webkit]

The parts are independent: run them at the same time.  motion: the spinning icon and the box as GIFs.

* the top bar, wide and narrow;
* NO CONNECTION LEFT: media is served the way a Mac window gets it (not in pieces) to paused players, until a click no
  longer reaches the app;
* THE APP'S OWN THREAD STUCK: a job that sleeps is put on it, and the window is asked to refresh.
"""
import argparse
import os
import shutil
import site
import struct
import subprocess
import sys
import tempfile
import time
import wave
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import webui_shot as W  # noqa: E402

# the app, with media never cut into pieces and two calls of this script's own
APP = '''
import sys, time
sys.path.insert(0, %r)
from pinball_decryptor.webui import host, server
server.MEDIA_PIECE = 1 << 40
wire = host._wire_app
def _wire(ctx, srv, app):
    wire(ctx, srv, app)
    ctx.registry.register("t.echo", lambda v: v)
    ctx.registry.register("t.block", lambda s: ctx.loop.post(time.sleep, s), on_loop=False)
host._wire_app = _wire
host.main(sys.argv[1:])
''' % os.path.dirname(HERE)


def wav(path, mb=24):
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(struct.pack("<hh", 300, -300) * (mb * 1024 * 1024 // 4))


def launch(p, engine):
    if engine == "webkit":
        return p.webkit.launch()
    return p.chromium.launch(channel="msedge")


def echo(page, seconds=4):
    """Milliseconds a click's call takes to come back, or None when it does not within *seconds*."""
    return page.evaluate("""async (s) => { const rpc = await import('/static/js/core/rpc.js'); const t = performance.now();
        return await Promise.race([rpc.raw('t.echo', [1]).then(() => Math.round(performance.now() - t)),
                                   new Promise((r) => setTimeout(() => r(null), s * 1000))]); }""", seconds)


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("tag", choices=("before", "after"))
    ap.add_argument("out")
    ap.add_argument("--part", choices=("players", "stuck", "motion"), required=True)
    ap.add_argument("--engine", default="msedge")
    a = ap.parse_args()
    after = a.tag == "after"
    shots = a.engine == "msedge"
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2819_")
    clip = os.path.join(scratch, "song.wav")
    wav(clip)
    proc, url = W.start_server("", scratch, app_cmd=[sys.executable, "-c", APP],
                               # a scratch APPDATA hides the user's site-packages, and with them the manufacturers
                               extra_env={"PYTHONPATH": site.getusersitepackages()})

    def shot(page, name, **k):
        if shots:
            page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.tag, name)), **k)

    try:
        W.api(url, "ui.pick_manufacturer", "stern")
        W.api(url, "ui.select_tab", "extract")
    except RuntimeError as e:
        print("pick:", str(e).splitlines()[0])
    with sync_playwright() as p:
        br = launch(p, a.engine)
        size = {"width": 1000, "height": 640}
        page = (br.new_context(viewport=size, record_video_dir=scratch, record_video_size=size).new_page() if a.part == "motion"
                else br.new_page(viewport={"width": 1280, "height": 800}))
        born = time.time()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.wait_for_timeout(1800)
        if a.part == "players":
            if after and shots:
                page.hover(".sx-refresh")
                page.wait_for_timeout(900)
            shot(page, "top-bar", clip={"x": 400, "y": 0, "width": 880, "height": 150})
            page.mouse.move(400, 500)
            page.set_viewport_size({"width": 900, "height": 620})
            page.wait_for_timeout(600)
            print("narrow bar overflow px:", page.evaluate("(() => { const b = document.querySelector('.topbar'); return b.scrollWidth - b.clientWidth; })()"))
            shot(page, "narrow-bar", clip={"x": 0, "y": 0, "width": 900, "height": 120})
            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(400)

            tab = page.evaluate("import('/static/js/core/store.js').then((m) => (m.state.shell || {}).tab)")
            print("tab:", tab, "| a click takes", echo(page), "ms")
            # paused players, one after another, until nothing gets through
            token = url.split("t=")[1].split("&")[0]
            src = "/media?t=%s&p=%s" % (token, quote(clip))
            for n in range(1, 9):
                page.evaluate("""(s) => { const a = new Audio(s); a.preload = 'auto'; (window.__held ||= []).push(a); document.body.append(a); a.load(); }""",
                              src + "&n=%d" % n)
                page.wait_for_timeout(700)
                ms = echo(page)
                print("%d players: a click takes %s" % (n, "%d ms" % ms if ms is not None else "FOREVER (nothing within 4 s)"))
                if ms is None:
                    break
            t = time.time()
            try:
                if after:
                    page.evaluate("window.__old = 1")
                    page.click(".sx-refresh")
                else:
                    page.evaluate("window.__old = 1; setTimeout(() => location.reload(), 0)")
                page.wait_for_function("!window.__old && window.__padReady === true", timeout=15000)
                page.wait_for_timeout(600)
                print("%s: page back after %.1f s on tab %s, a click takes %s ms" % (
                    "Refresh" if after else "bare reload", time.time() - t,
                    page.evaluate("import('/static/js/core/store.js').then((m) => (m.state.shell || {}).tab)"), echo(page)))
            except Exception as e:                               # noqa: BLE001 - what happened is the finding
                print("%s: page NOT back: %s" % ("Refresh" if after else "bare reload", str(e).splitlines()[0]))
                page = br.new_page(viewport={"width": 1280, "height": 800})
                page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)

        elif a.part == "motion":
            cuts = []
            page.evaluate("window.__old = 1")
            page.hover(".sx-refresh")
            page.wait_for_timeout(1500)
            t = time.time() - born
            page.mouse.down()
            page.mouse.up()
            page.wait_for_function("!window.__old && window.__padReady === true", timeout=15000)
            page.wait_for_timeout(1500)
            cuts.append(("top-bar", t - .8, time.time() - born))
            page.evaluate("window.__old = 1")
            W.api(url, "t.block", 7)
            t = time.time() - born
            page.mouse.down()
            page.mouse.up()
            page.wait_for_function("!window.__old && window.__padReady === true", timeout=20000)
            page.wait_for_timeout(1500)
            cuts.append(("app-stuck", t - .8, time.time() - born))
            film = page.video.path()
            page.context.close()
            from pinball_decryptor.core import audio
            audio.ensure_bundled_ffmpeg_on_path()
            for name, at, end in cuts:
                out = os.path.join(a.out, "after_%s-motion.gif" % name)
                subprocess.run([shutil.which("ffmpeg"), "-y", "-v", "error", "-ss", "%.2f" % at, "-t", "%.2f" % (end - at), "-i", film,
                                "-vf", "fps=15,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=none", out], check=True)
                print(out, os.path.getsize(out) // 1024, "KB", "%.1f s" % (end - at))
        else:
            # the app's own thread stuck for 9 s
            W.api(url, "t.block", 9)
            t = time.time()
            if after:
                page.click(".sx-refresh")
                page.wait_for_selector(".rf-box", timeout=8000)
                print("stuck: the box is up after %.1f s" % (time.time() - t))
                page.wait_for_timeout(600)
            else:
                page.wait_for_timeout(3500)
            shot(page, "app-stuck")
            if after:
                page.evaluate("window.__old = 1")
                page.click(".rf-box .rf-wait")
                page.wait_for_timeout(500)
                print("box after Keep waiting:", page.locator(".rf-box").count())
                page.wait_for_function("!window.__old && window.__padReady === true", timeout=30000)
                print("stuck: back by itself after %.1f s, a click takes %s ms" % (time.time() - t, echo(page)))
        print("page errors:", errors)
        br.close()
    proc.kill()
    proc.wait(10)
    logs = os.path.join(scratch, "cfg", "pinball_decryptor", "logs", "session.log")
    if after and os.path.isfile(logs):
        print("--- what the log says about the stuck moment")
        print("".join(x for x in open(logs, encoding="utf-8") if "Refresh" in x or "  at " in x))
    shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
