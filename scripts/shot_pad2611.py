"""PAD-2611 proof shots: a failed step shows itself in the footer and the log.

    python scripts/shot_pad2611.py <repo> <out_dir> before|after|motion

Serves <repo> on scratch files and starts the app's own Extract, Build and Send.  Each pipeline is the real one, started
the real way; only its steps are stand-ins: they log, move the bar, and the middle one fails (Extract with an error nobody
expected, so a long traceback follows its line; Build and Send with a PipelineError).
Writes <when>_{extract,write,send}-failed.png and <when>_failed-light.png; "motion" (its own run, so the two can go side by side)
writes after_reduced-motion.png (checked: same colours, nothing moves) and after_failed-step-motion.gif.  Needs Playwright and the installed Edge.
"""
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

LAUNCHER = r'''
import os, sys, threading, time
sys.path.insert(0, %(repo)r)
SCRATCH = %(scratch)r
from pinball_decryptor import app as app_mod
from pinball_decryptor.core import pipeline_base as pb
from pinball_decryptor.webui import host

apps = []
init = app_mod.App.__init__
def __init__(self, *a, **k):
    init(self, *a, **k)
    apps.append(self)
app_mod.App.__init__ = __init__


def read_bank(names, depth=14):
    """a deep call, so the error has a long traceback, as a real one has"""
    if depth:
        return read_bank(names, depth - 1)
    return names["voice_bank_07"]


def staged(self, kind):
    steps, (at, pct) = {"extract": (("Reading %%s", "music", 46), (1, 57)), "write": (("Encoding %%s", "callout", 60), (2, 71)),
                        "send": (("Sent %%s", "piece", 40), (2, 43))}[kind]
    said, word, lines = steps
    for step in range(at + 1):
        self._set_phase(step)
        n = lines if step == at else 6
        for i in range(n):
            self._log(said %% ("%%s_%%03d" %% (word, step * 100 + i)), "info")
            self._progress(int((i + 1) * (pct if step == at else 100) / n), 100, "%%s %%d of %%d" %% (word.capitalize(), i + 1, n))
            time.sleep(0.02)
    if kind == "extract":
        read_bank({})
    if kind == "write":
        raise pb.PipelineError("Build", "callout_259.wav could not be encoded: the file ends in the middle of a sound.")
    raise pb.PipelineError("Send", "The machine at 192.168.1.40 stopped answering. Nothing on it was changed.")


base_run = pb.BasePipeline.run
def stage(pipe):
    """*pipe*, a maker's own or the Send's, with stand-in steps; it still ends the way every pipeline does"""
    pipe._run = lambda: staged(pipe, KIND[0])
    pipe.run = lambda: base_run(pipe)
wire = app_mod.App._wire_pipeline
def _wire_pipeline(self, pipe):
    wire(self, pipe)
    stage(pipe)
app_mod.App._wire_pipeline = _wire_pipeline
from pinball_decryptor.core import remote_send
send_init = remote_send.SendPipeline.__init__
def send__init__(self, *a, **k):
    send_init(self, *a, **k)
    stage(self)
remote_send.SendPipeline.__init__ = send__init__
KIND = [""]


def watch():
    ask = os.path.join(SCRATCH, "go")
    while True:
        time.sleep(0.05)
        if not os.path.exists(ask):
            continue
        kind = open(ask).read().strip()
        os.remove(ask)
        KIND[0], app = kind, apps[-1]
        go = {"extract": app._start_extract, "write": app._start_write,
              "send": lambda: app._start_send(os.path.join(SCRATCH, "card.raw"), "192.168.1.40")}[kind]
        app.root.after(0, go)
threading.Thread(target=watch, daemon=True).start()
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    repo, out, when = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    webui_shot.REPO = repo
    base = r"C:\tmp\PAD-2611" if os.name == "nt" else tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="shot-", dir=base)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import registry
    registry.load_plugins()
    ext = registry.get_manufacturer("spooky").input_spec.extensions[0]
    card, project = os.path.join(scratch, "Beetlejuice" + ext), os.path.join(scratch, "Beetlejuice")
    for path in (card, os.path.join(scratch, "card.raw")):
        with open(path, "wb") as f:
            f.write(b"x" * 4096)
    os.makedirs(project)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "scratch": scratch})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "spooky", "manufacturers": {"spooky": {
            "extract_input": card, "extract_output": project, "write_upd": card, "write_assets": project,
            "write_output": os.path.join(scratch, "out")}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages()})
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    shell = lambda: webui_shot.state(url)["shell"]          # noqa: E731
    from playwright.sync_api import sync_playwright

    tail = []

    def fail(page, kind, frames=None):
        """Start *kind*, answer what it asks first, and come back once it has failed (its dialog up)."""
        n = int((shell().get("last_run") or {}).get("n") or 0)
        with open(os.path.join(scratch, "go.tmp"), "w") as f:
            f.write(kind)
        os.replace(os.path.join(scratch, "go.tmp"), os.path.join(scratch, "go"))
        end = time.time() + 20
        while time.time() < end:
            if frames is not None:
                frames.append((time.time(), page.screenshot(type="jpeg", quality=88)))
            s = shell() if frames is None or len(frames) % 4 == 0 else {}
            if s and int((s.get("last_run") or {}).get("n") or 0) > n:
                return
            if s and not s.get("running") and page.locator(".modal").count():
                print(kind, "asked:", page.locator(".modal").first.inner_text()[:200].replace("\n", " | "), flush=True)
                yes = page.locator(".modal .btn", has_text="Yes")
                (yes if yes.count() else page.locator(".modal .btn").last).first.click(timeout=4000)
            if frames is None:
                if s.get("running"):
                    # the pane the failed run before parked follows the new run's lines again
                    tail.append(page.evaluate("""() => { const b = document.querySelector('.logdrawer .lines');
                        return b.scrollHeight - b.scrollTop - b.clientHeight < 40 && !document.querySelector('.phase.bad'); }"""))
                time.sleep(0.1)
        page.screenshot(path=os.path.join(scratch, "..", "stuck.png"))
        raise SystemExit("%s never ended" % kind)

    def close(page):
        page.locator(".modal").first.wait_for(timeout=8000)
        said = page.locator(".modal").first.inner_text().replace("\n", " | ")
        page.locator(".modal .btn").last.click()
        time.sleep(0.6)
        return said[:120]

    global LOOK
    LOOK = """() => { const s = (q) => { const e = document.querySelector(q); return e && getComputedStyle(e); };
      const line = document.querySelector('.logdrawer .line.failed'), box = document.querySelector('.logdrawer .lines');
      const r = line && line.getBoundingClientRect(), b = box.getBoundingClientRect();
      const chip = s('.phase.bad'), bar = s('.pbar.bad i');
      return { chips: [...document.querySelectorAll('.phase')].map((e) => e.textContent + ':' + e.className),
        chip: chip && chip.color, bar: bar && bar.backgroundColor, width: (document.querySelector('.pbar i') || {}).style.width,
        pct: document.querySelector('.lprog .pct').textContent, line: line && line.textContent.slice(0, 120),
        middle: !!r && Math.abs((r.top + r.bottom - b.top - b.bottom) / 2) < 14,
        inView: !!r && r.top >= b.top && r.bottom <= b.bottom + 1, jump: !!document.querySelector('.logdrawer .jump'),
        moving: document.getAnimations().filter((a) => a.playState === 'running').length, still: document.documentElement.classList.contains('still') }; }"""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            errors = []

            def new_page(query="", **kw):
                page = browser.new_context(viewport={"width": 1280, "height": 800}, **kw).new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.add_init_script("try { localStorage.setItem('pad.log.open', '1'); } catch (e) {}")
                page.goto(url + query)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                return page
            if when != "motion":
                page = new_page()
                for kind, mfr, tab in (("extract", "spooky", "extract"), ("write", "spooky", "write"), ("send", "stern", "write")):
                    api("ui.pick_manufacturer", mfr)
                    time.sleep(1)
                    api("ui.select_tab", tab)
                    time.sleep(1.5)
                    fail(page, kind)
                    print(kind, "dialog:", close(page), flush=True)
                    look = page.evaluate(LOOK)
                    print(kind, json.dumps(look), flush=True)
                    print(kind, "followed the end, nothing red, in", sum(tail), "of", len(tail), "looks while running", flush=True)
                    assert when == "before" or (tail and all(tail[1:]))
                    assert when == "before" or look["middle"] or not look["jump"]
                    tail.clear()
                    page.screenshot(path=os.path.join(out, "%s_%s-failed.png" % (when, kind)))
                api("ui.set_theme", "light")
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_failed-light.png" % when))
                api("ui.set_theme", "dark")
            else:
                api("ui.pick_manufacturer", "stern")
                page = new_page("&motion=1", reduced_motion="reduce")
                api("ui.select_tab", "write")
                page.evaluate("""() => { window.__shakes = 0; const a = Element.prototype.animate;
                    Element.prototype.animate = function (...x) { if (this.classList.contains('phase')) window.__shakes++; return a.apply(this, x); }; }""")
                time.sleep(1)
                fail(page, "send")
                close(page)
                look = page.evaluate(LOOK)
                print("reduced motion", json.dumps(look), "shakes", page.evaluate("window.__shakes"), flush=True)
                assert page.evaluate("window.__shakes") == 0 and look["moving"] == 0 and look["inView"]
                page.screenshot(path=os.path.join(out, "after_reduced-motion.png"))
                page.close()
                _motion(new_page("&motion=1"), out, fail, api, close)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


def _motion(page, out, fail, api, close):
    """The bottom of the window from a second before the failure to three after it, at real speed."""
    from PIL import Image
    api("ui.pick_manufacturer", "spooky")
    api("ui.select_tab", "extract")
    page.evaluate("""() => { window.__shakes = 0; const a = Element.prototype.animate;
        Element.prototype.animate = function (...x) { if (this.classList.contains('phase')) window.__shakes++; return a.apply(this, x); }; }""")
    time.sleep(2)
    frames = []
    fail(page, "extract", frames)
    ended = time.time()
    while time.time() - ended < 3:
        frames.append((time.time(), page.screenshot(type="jpeg", quality=88)))
    look = page.evaluate(LOOK)
    print("motion", json.dumps({k: look[k] for k in ("line", "inView", "middle", "jump")}), flush=True)
    assert look["middle"] and look["jump"]
    print("shakes with motion on:", page.evaluate("window.__shakes"), flush=True)
    close(page)
    ended = time.time()
    while time.time() - ended < 1.5:
        frames.append((time.time(), page.screenshot(type="jpeg", quality=88)))
    frames = [f for f in frames if f[0] > ended - 6]
    top = page.locator(".statusbar").bounding_box()["y"] - 170
    ims = [Image.open(io.BytesIO(b)).convert("RGB") for _at, b in frames]
    ims = [im.crop((0, int(top), im.width, im.height)) for im in ims]
    # each frame its own colors, undithered: true to the page (the orange step stays orange) and under Discord's 10 MB
    ims = [im.quantize(256, dither=Image.Dither.NONE) for im in ims]
    ends = [at for at, _b in frames[1:]] + [frames[-1][0] + 1.0]
    path = os.path.join(out, "after_failed-step-motion.gif")
    ims[0].save(path, save_all=True, append_images=ims[1:], loop=0,
                duration=[max(20, int(1000 * (e - at))) for (at, _b), e in zip(frames, ends)])
    print("gif", len(ims), "frames", os.path.getsize(path) // 1024, "KB", flush=True)


if __name__ == "__main__":
    main()
