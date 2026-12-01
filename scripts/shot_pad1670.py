"""PAD-1670 proof shots: the video mode starters, the editor's first-run tour, and the guide page's pictures.

    python scripts/shot_pad1670.py <repo> <out dir> <prefix> [--guide <dir>] [--play-only]

Serves <repo> on a scratch Godzilla project that already has a blocks mode, and shoots (1500 x 1000, Edge):

  <prefix>_wizard_video.png     the Modes tab's New mode wizard at its Video mode step (after: the three starters
                                to start from, Night Harbour picked)
  <prefix>_vmodes_new.png       the Video modes tab on the mode just made (before: an empty one; after: the starter
                                copied in, with the note that its art is placeholder and how to swap it)
  <prefix>_editor_first.png     the editor opened for the first time (after: the first-run tour's first step)
  <prefix>_editor_tour_end.png  after only: the tour's last step
  <prefix>_play_<starter>.png   after only: each starter playing in the app, the bot's winning run paused well into
                                its second phase

With --guide <dir> (after only) it also writes the guide page's pictures there (docs/guide/img/video-modes-*.png).
Needs Playwright (the user site-packages one, or PAD_PWLIB) and the installed Edge.
"""

import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad232 as S  # noqa: E402
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
LOOK = None
STARTERS = ["night-harbour", "star-hopper", "rooftop-showdown", "lakeside-gallery", "wolf-moon"]


def _project(scratch):
    project = os.path.join(scratch, "GZ 1.16 LE Extract")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD)}, f)
    return project


def _hide_log(page):
    hide = page.get_by_text("Hide log")
    if hide.count():
        hide.first.click()
        time.sleep(1)


def _wait(url, ns, ok, what, seconds=60):
    t0 = time.time()
    while time.time() - t0 < seconds:
        s = webui_shot.state(url).get(ns) or {}
        if ok(s):
            return s
        time.sleep(0.5)
    raise SystemExit("timed out waiting for " + what)


def main():
    repo = os.path.abspath(sys.argv[1])
    out_dir = os.path.abspath(sys.argv[2])
    prefix = sys.argv[3]
    guide = sys.argv[sys.argv.index("--guide") + 1] if "--guide" in sys.argv else ""
    after = prefix == "after"
    os.makedirs(out_dir, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM

    def shot(page, name, to=None):
        out = os.path.join(to or out_dir, ("%s_%s.png" % (prefix, name)) if not to else name + ".png")
        page.screenshot(path=out)
        print("shot", out, flush=True)

    scratch = tempfile.mkdtemp(prefix="pad1670-")
    project = _project(scratch)
    BM.new_blocks_mode(project, "KAIJU RAMPS", example="ramps")
    proc, url = S._serve(repo, scratch, project)
    try:
        if "--play-only" in sys.argv:
            _play_shots(url, repo, out_dir, prefix, guide)
            return

        def run(page):
            time.sleep(4)
            _hide_log(page)
            # ---- the wizard's Video mode step
            page.locator(".modes-list .hd button", has_text="New").first.click()
            time.sleep(1)
            page.locator('.nmw-tile[data-kind="video"]').first.click()
            time.sleep(0.8)
            if after:
                page.locator('.nmw-starter[data-starter="night-harbour"]').first.click()
                time.sleep(0.6)
            else:
                page.locator("#nmw-video-name").fill("Night Harbour")
            shot(page, "wizard_video")
            if guide:
                shot(page, "video-modes-wizard", guide)
            page.locator(".nmw-foot button, .modal-foot button, .nmw button", has_text="Make it").last.click()
            _wait(url, "vmodes", lambda s: s.get("slug") and s.get("pictures") is not None, "the new video mode")
            time.sleep(2.5)
            _hide_log(page)
            shot(page, "vmodes_new")
            if guide:
                shot(page, "video-modes-page", guide)
            # ---- the editor, first time
            page.click(".vm-page .pagehead button:has-text('Edit')")
            page.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
            time.sleep(1.2)
            shot(page, "editor_first")
            if guide:
                shot(page, "video-modes-tour", guide)
            if not after:
                return
            for _ in range(12):                       # walk the tour to its last step
                nxt = page.locator(".vmt-tour button", has_text="Next")
                if not nxt.count():
                    break
                nxt.first.click()
                time.sleep(0.5)
            shot(page, "editor_tour_end")
            page.locator(".vmt-tour button", has_text="Done").first.click()
            time.sleep(0.6)
            if guide:
                page.evaluate("window.__vmEditor.phase('chase')")
                time.sleep(0.8)
                shot(page, "video-modes-editor", guide)
            page.keyboard.press("Escape")
            time.sleep(0.5)
        S._shoot(url, run)
        if after:
            _play_shots(url, repo, out_dir, prefix, guide)
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


def _play_shots(url, repo, out_dir, prefix, guide):
    """Each starter made from the Video modes tab, played by the engine's bot in the app's player (its recorded
    winning run from tests/data/video_mode/starters), paused well into its second phase."""
    import base64
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    data = os.path.join(repo, "tests", "data", "video_mode", "starters")
    with open(os.path.join(data, "golden.json"), encoding="utf-8") as f:
        gold = json.load(f)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge", args=["--mute-audio"])
        pg = b.new_page(viewport={"width": 1500, "height": 1000})
        pg.on("pageerror", lambda e: print("PAGE ERROR:", e))
        pg.goto(url)
        pg.wait_for_function("window.__padReady === true", timeout=90000)
        pg.evaluate("localStorage.setItem('pad.vmode.tour_seen', '1')")
        for sid in STARTERS:
            # PAD-1757: LOOK, the look of its example art (passed only when set: older code takes four arguments)
            slug = webui_shot.api(url, "vmodes.new_mode", sid.replace("-", " ").title(), None, sid, *([LOOK] if LOOK else []))
            webui_shot.api(url, "ui.select_tab", "vmodes")
            _wait(url, "vmodes", lambda s, slug=slug: s.get("slug") == slug and s.get("pictures"), "starter " + sid)
            time.sleep(1.5)
            _hide_log(pg)
            pg.click(".vm-page .pagehead button:has-text('Play')")
            pg.wait_for_function("window.__vmPlayer && window.__vmPlayer.ready", timeout=60000)
            g = gold[sid]
            with open(os.path.join(data, sid + "_bot.inputs"), "rb") as f:
                rec = {"seed": 1, "level": 0, "card": None, "data": base64.b64encode(f.read()).decode("ascii"),
                       "hash": g["hash"], "steps": g["steps"]}
            pg.evaluate("rec => window.__vmPlayer.replay(rec)", rec)
            at = int(g["shot_step"])
            pg.wait_for_function("n => window.__vmPlayer.run.e.stepNo() >= n", arg=at - 30, timeout=180000)
            pg.evaluate("""n => new Promise((res) => { const r = window.__vmPlayer.run;
                const t = () => { if (r.e.stepNo() >= n) { r.setPaused(true); res(r.e.stepNo()); } else requestAnimationFrame(t); };
                t(); })""", at)
            time.sleep(0.6)
            pg.screenshot(path=os.path.join(out_dir, "%s_play_%s.png" % (prefix, sid)))
            if guide:
                pg.screenshot(path=os.path.join(guide, "video-modes-play-%s.png" % sid))
            # play it out: the app's run must end won, with the native engine's hash
            pg.evaluate("window.__vmPlayer.run.setPaused(false)")
            pg.wait_for_function("window.__vmPlayer.run.verdict", timeout=300000)
            v = pg.evaluate("({v: window.__vmPlayer.run.verdict, h: window.__vmPlayer.run.e.hash ? window.__vmPlayer.run.e.hash() : ''})")
            print("app play", sid, json.dumps(v), "native", g["hash"], flush=True)
            pg.keyboard.press("Escape")
            time.sleep(0.8)
        b.close()


if __name__ == "__main__":
    main()
