"""PAD-1662 proof shots: the game kinds in the video mode editor.

    python scripts/shot_pad1662.py <repo> <out dir> [--prefix after|before] [--light] [--timing]

Serves <repo> (this branch, or an export of main for the before shots) on a scratch project holding Night
Harbour (scripts/vm_demo_art.py), an empty new mode, and a mode of one lander phase (this branch's starter,
saved as format 1 so main can read it). Shoots:

  <prefix>_vmodes_picker.png     the empty editor; after: the kind picker open on it (Ctrl P)
  <prefix>_vmodes_kind_page.png  Night Harbour's boss phase with nothing picked: the inspector (after: the boss's
                                 own page, its difficulty curve and how it ends)
  <prefix>_vmodes_play_kind.png  the lander mode playing, Action held a moment (before: main has no lander play)

after also shoots after_vmodes_kind_page_aim.png (an aim phase's page) and, with --timing, builds each of the nine
kinds from the picker in a new mode, plays it in the player to a win (the engine's own bot inputs replayed) and
to a loss (nothing pressed), and writes after_kinds_timing.json: the seconds each took from opening the picker
to a phase on the stage. Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_HERE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, REPO_HERE)
import webui_shot  # noqa: E402
import vm_demo_art  # noqa: E402
from pinball_decryptor.core.video_mode import kinds as K, art_placeholder as A, document as D  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
_PROJECT = []
MINE = ["chase", "thrust", "aim", "boss", "defend", "catch", "runner", "lander", "route"]


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def _wait(url, ns, ok, what, seconds=60):
    t0 = time.time()
    while time.time() - t0 < seconds:
        s = webui_shot.state(url).get(ns) or {}
        if ok(s):
            return s
        time.sleep(0.5)
    raise SystemExit("timed out waiting for " + what)


def open_editor(pg, url, slug):
    webui_shot.api(url, "vmodes.select", slug)
    _wait(url, "vmodes", lambda s: s.get("slug") == slug, "the mode " + slug)
    time.sleep(1.0)
    pg.click(".vm-page .pagehead button:has-text('Edit')")
    pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
    time.sleep(0.8)


def close_editor(pg):
    pg.click(".vme-top button:has-text('Done')")
    time.sleep(0.6)


def write_mode(project, slug, doc, art, fmt=None):
    d = os.path.join(project, "modes", slug)
    os.makedirs(d, exist_ok=True)
    A.write_all(d, doc, art)
    if fmt:
        doc = dict(doc, format=fmt)
    with open(os.path.join(d, "video_mode.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(D.dumps(doc))


def bot_inputs(mode_dir, seed, card):
    """The engine's test bot played natively from the same card and seed: its inputs, base64."""
    import base64
    import subprocess
    from pinball_decryptor.core.video_mode import compiler as C, harness as Hs
    exe = Hs.native_runner(os.path.join(tempfile.gettempdir(), "pad1662_vmrun"))
    with open(os.path.join(mode_dir, "video_mode.json"), encoding="utf-8") as f:
        doc = D.migrate(json.load(f))
    from pinball_decryptor.core.video_mode import fonts as F
    try:   # compiled the way the app's player compiles it: with the fonts as baked (PAD-1666)
        _, metrics = F.sheets(mode_dir, doc, os.path.join(tempfile.gettempdir(), "pad1662_fonts"))
    except Exception:  # noqa: BLE001 - a face that will not bake: the stand-in grid, as the app does
        metrics = {}
    pk = C.compile_doc(doc, mode_dir, fonts=metrics).pack
    with tempfile.TemporaryDirectory() as td:
        pp, rec = os.path.join(td, "m.pack"), os.path.join(td, "bot.inputs")
        with open(pp, "wb") as f:
            f.write(pk)
        o = subprocess.run(exe + [pp, "--bot", "--record", rec, "--seed", str(seed), "--card", str(card), "--quiet"],
                           check=True, capture_output=True, text=True).stdout
        end = dict(kv.split("=") for kv in [ln for ln in o.splitlines() if ln.startswith("END")][-1].split()[1:])
        with open(rec, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii"), end


def timing(pg, url, out):
    """Each kind from the picker: seconds to a playable phase, then a win and a loss in the player."""
    res = {}
    for k in MINE:
        slug = "try-" + k
        webui_shot.api(url, "vmodes.new_mode", "Try " + k)
        _wait(url, "vmodes", lambda s: s.get("slug") == slug, "the new mode " + slug)
        open_editor(pg, url, slug)
        t0 = time.time()
        pg.keyboard.press("Control+p")
        pg.wait_for_selector(".vme-kinds", timeout=10000)
        pg.click(".vme-kind-card[data-kind='%s']" % k)
        pg.wait_for_function("window.__vmEditor && window.__vmEditor.phaseKind() === %r && window.__vmEditor.packOk()" % k, timeout=30000)
        built = round(time.time() - t0, 2)
        # play it: the player opens on this phase; first nothing pressed (a loss), then the bot's inputs (a win)
        pg.click(".vme-top button:has-text('Play')")
        pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
        lost = pg.evaluate("""async () => { const p = window.__vmPlayer; const t0 = performance.now();
            while (!p.done() && performance.now() - t0 < 120000) await new Promise(r => setTimeout(r, 200)); return p.done(); }""")
        rec = pg.evaluate("window.__vmPlayer.recording()")
        data, native = bot_inputs(os.path.join(_PROJECT[0], "modes", slug), rec["seed"], max(0, rec["card"]))
        pg.evaluate("(rec) => window.__vmPlayer.replay(rec)", {"data": data, "seed": rec["seed"], "level": 0, "card": rec["card"],
                                                             "hash": native["hash"], "steps": int(native["steps"])})
        won = pg.evaluate("""async () => { const p = window.__vmPlayer; const t0 = performance.now();
            await new Promise(r => setTimeout(r, 300));
            while (!p.verdict() && performance.now() - t0 < 120000) await new Promise(r => setTimeout(r, 200));
            return { done: p.done(), verdict: p.verdict() }; }""")
        res[k] = {"seconds_to_playable": built, "phases": pg.evaluate("window.__vmPlayer.run.info.cards.length"),
                  "idle": lost, "bot_in_app": won, "bot_native": native,
                  "won_and_lost": bool(lost and lost["outcome"] == 0 and won["done"] and won["done"]["outcome"] == 1),
                  "app_equals_native": bool(won["verdict"] and won["verdict"]["same"])}
        print(k, res[k])
        pg.click(".vmp-top button:has-text('Back to editing')")
        pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
        close_editor(pg)
    with open(os.path.join(out, "after_kinds_timing.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=2)


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    after = prefix == "after"
    light = "--light" in sys.argv
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1662-")
    project = os.path.join(scratch, "Kinds project")
    vm_demo_art.make_mode(os.path.join(project, "modes", "night-harbour"))
    if not after:   # main reads format 1 only
        p = os.path.join(project, "modes", "night-harbour", "video_mode.json")
        with open(p, encoding="utf-8") as f:
            nh = json.load(f)
        nh["format"] = 1
        with open(p, "w", encoding="utf-8") as f:
            json.dump(nh, f, indent=2)
    write_mode(project, "empty-mode", D.new("empty-mode", "Empty mode"), {}, fmt=None if after else 1)
    lander, art = K.new_doc("lander", "lander-test", "Lander test")
    write_mode(project, "lander-test", lander, art, fmt=None if after else 1)
    launcher = os.path.join(scratch, "launch1662.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "theme": "light" if light else "dark",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_output": scratch}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages()}
    _PROJECT[:] = [project]
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    sfx = "_light" if light else ""
    shot = lambda pg, name: pg.screenshot(path=os.path.join(out, "%s_%s%s.png" % (prefix, name, sfx)))  # noqa: E731
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
            pg = b.new_page(viewport={"width": 1600, "height": 1000})
            pg.on("pageerror", lambda e: print("PAGE ERROR:", e, (getattr(e, "stack", "") or "")[:600]))
            pg.on("console", lambda m: m.type in ("error", "warning") and "Failed to load resource" not in m.text and print("CONSOLE:", m.text[:200]))
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "vmodes")
            _wait(url, "vmodes", lambda s: s.get("modes"), "the modes")
            try:
                pg.click("button:has-text('Hide log')", timeout=3000)
            except Exception:  # noqa: BLE001 - the log is already folded
                pass
            if "--timing" in sys.argv:
                timing(pg, url, out)
                return
            # 1. the empty editor; after: the picker on it
            open_editor(pg, url, "empty-mode")
            if after:
                pg.keyboard.press("Control+p")
                pg.wait_for_selector(".vme-kinds", timeout=10000)
                time.sleep(0.5)
            shot(pg, "vmodes_picker")
            if after:
                pg.keyboard.press("Escape")
                time.sleep(0.3)
            close_editor(pg)
            # 2. Night Harbour's boss phase, nothing picked
            open_editor(pg, url, "night-harbour")
            pg.evaluate("window.__vmEditor.phase('boss')")
            time.sleep(1.0)
            shot(pg, "vmodes_kind_page")
            if after and not light:
                pg.evaluate("window.__vmEditor.phase('chase')")
                time.sleep(0.6)
                shot(pg, "vmodes_kind_page_chase")
            close_editor(pg)
            if light:
                return
            # 3. the lander playing, Action held a moment
            open_editor(pg, url, "lander-test")
            pg.click(".vme-top button:has-text('Play')")
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=30000)
            time.sleep(2.6)
            pg.keyboard.down(" ")
            time.sleep(0.9)
            shot(pg, "vmodes_play_kind")
            pg.keyboard.up(" ")
            b.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
