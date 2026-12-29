r"""PAD-2610 proof: the footer through a whole run, in the real window.

    python scripts/shot_pad2610.py <app tree> <out_dir> <prefix> jjp|spike3

Serves <app tree> on scratch settings and runs that tree's own pipeline class in it, wired as the app wires it, with
the disk work replaced by the counts it reports: ``jjp`` is JJP's Extract (its real ``run``), ``spike3`` the steps of a
Spike 3 Write.  Leaves ``<prefix>-motion.gif`` (the footer, real speed) and ``<prefix>.png`` (the window mid-run).
"""
import atexit
import io
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys, threading, time
sys.path.insert(0, %r)
from unittest import mock
from pinball_decryptor.webui import host
WHAT = %r


def count(p, words, secs, total=100):
    name = "on_progress" if hasattr(p, "on_progress") else "_progress"
    n = max(int(secs * 12), 1)
    for i in range(n + 1):
        getattr(p, name)(total * i // n, total, words %% (total * i // n) if "%%" in words else words)
        time.sleep(secs / n)


def jjp(cbs):
    from pinball_decryptor.plugins.jjp.pipeline import StandaloneDecryptPipeline as C
    p = C("game.iso", "C:/tmp", None, *cbs)
    p.executor = mock.MagicMock()
    p.executor.check_path_accessible.return_value = (True, "")
    p._log_system_diagnostics = p._detect_game = lambda *a: None
    p._phase_extract = lambda: count(p, "Extracting filesystem...", 5)
    p._phase_mount = lambda: time.sleep(1)
    p._phase_decrypt_standalone = lambda: count(p, "Decrypting file %%d", 5, 4210)
    p._generate_checksums = lambda *a: count(p, "Checksums... %%d", 2, 4210)
    p._phase_cleanup_standalone = lambda: time.sleep(1)
    return p, p.run


def spike3(cbs):
    from pinball_decryptor.plugins.stern.spike3_write import Spike3WritePipeline as C
    p = C("card.img", "C:/tmp", "C:/tmp/out.img", *cbs)

    def work():
        p._set_phase(0); time.sleep(.6)
        p._set_phase(1); count(p, "Comparing your files...", 2)
        p._set_phase(2); count(p, "Encoding sound %%d", 3, 48); count(p, "Encoding picture %%d", 2, 120)
        p._set_phase(3); count(p, "Copying the card image...", 3); count(p, "Checking the card...", 2)
        p._done(True, "Done")
    p._run = work
    return p, p.run


real_wire = host._wire_app
def wire(ctx, server, app):
    real_wire(ctx, server, app)
    mode = "extract" if WHAT == "jjp" else "write"

    def go():
        w = app.window
        post = lambda f, *a, **k: app.root.after(0, lambda: f(*a, **k))
        if WHAT == "spike3":
            from pinball_decryptor.plugins.stern.spike3_write import PHASES
            w.set_write_phases(PHASES)
        w.show_phase_row(mode)
        w.set_running(True, mode=mode)
        p, run = globals()[WHAT]((lambda *a, **k: None,
                                  lambda i: post(w.set_phase, i, mode=mode),
                                  lambda d, t, s="": post(w.set_progress, d, t, s, mode=mode),
                                  lambda ok, s: None))
        if hasattr(p, "set_step_cb"):
            p.set_step_cb(lambda no, of, label, pct: post(w.set_step, no, of, label, pct, mode=mode))
        threading.Thread(target=run, daemon=True).start()

    def poll():
        import os
        if os.path.exists(%r):
            go()
        else:
            app.root.after(100, poll)
    app.root.after(3000, poll)
host._wire_app = wire
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out, prefix, what = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
    secs = 15 if what == "jjp" else 14
    scratch = tempfile.mkdtemp(prefix="PAD-2610-")
    settings, flag = os.path.join(scratch, "settings.json"), os.path.join(scratch, "go")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": "dark", "auto_backup": False}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % (tree, what, flag))
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_PROGRESS_TIMES": os.path.join(scratch, "times.json"),
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    atexit.register(webui_shot.stop_all)
    from PIL import Image
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1300, "height": 800})
        page.set_default_timeout(8000)
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=120000)
        time.sleep(2)
        if page.locator(".sx-gs-close").count():
            page.locator(".sx-gs-close").click()
            time.sleep(0.6)
        page.locator(".mfrcard", has_text="Jersey Jack" if what == "jjp" else "Stern").first.click()
        time.sleep(6)
        got = page.get_by_role("button", name="Got it")
        if got.count() and got.first.is_visible():
            got.first.click()
            time.sleep(0.4)
        open(flag, "w").close()
        t0, frames, still = time.time(), [], False
        while time.time() - t0 < secs + 3:
            t = time.time() - t0
            if not still and t > secs * 0.72:
                page.screenshot(path=os.path.join(out, prefix + ".png"))
                still = True
            frames.append((time.time(), page.screenshot(clip={"x": 0, "y": 545, "width": 1300, "height": 110})))
            time.sleep(0.08)
        print(len(frames), "frames", (webui_shot.state(url).get("shell") or {}).get("footer"))
    ims = [Image.open(io.BytesIO(b)).convert("RGB").quantize(64) for _t, b in frames]
    gaps = [max(int((b[0] - a[0]) * 1000), 20) for a, b in zip(frames, frames[1:])] + [1500]
    ims[0].save(os.path.join(out, prefix + "-motion.gif"), save_all=True, append_images=ims[1:], duration=gaps, loop=0)


if __name__ == "__main__":
    main()
