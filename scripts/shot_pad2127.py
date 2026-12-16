"""PAD-2127 proof shots: the Video tab's quality check and source search on a
maker that isn't Stern (American Pinball, Hot Wheels).

    python scripts/shot_pad2127.py <repo> <out_dir> [--after]

Serves <repo> on a scratch American Pinball project: 40 of Hot Wheels' clips
read out of the real package (PAD2127_PKG) once into PAD2127_CACHE, and
hard-linked into a fresh project per run, so the app never writes the cache.
Snaps three screens, <before_|after_>:

* ``video_menu``: the Video tab with its More menu open (after: Check
  image..., and the Best quality... button and tick beside the list).
* ``check``: the Check window run on the package (before: the window opens
  but this maker has no check, so it finds nothing).
* ``best``: the Best quality window (before: it doesn't open).

Needs Playwright (the user site-packages one) and the installed Edge.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

PKG = os.environ.get("PAD2127_PKG") or (
    r"D:\Pinball\images\AP\hotwheels-gamecode_21.10.24.pkg")
CACHE = os.environ.get("PAD2127_CACHE") or r"C:\tmp\PAD-2127\ap_clips"
TICKET_REPO = os.path.dirname(HERE)
LAUNCHER = """
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def _cache():
    """40 clips of the package, read once (this ticket's reader)."""
    if os.path.isdir(CACHE) and os.listdir(CACHE):
        return
    sys.path.insert(0, TICKET_REPO)
    from pinball_decryptor.plugins.ap.crypto import AesPkgReader
    from pinball_decryptor.core.image_videos import is_video_name
    with AesPkgReader(PKG) as raw, zipfile.ZipFile(raw) as z:
        names = sorted(n for n in z.namelist() if is_video_name(n))
        # The blocky Draven clips and an even spread of the rest.
        pick = [n for n in names if "/draven/" in n][:12]
        rest = [n for n in names if n not in pick]
        pick += rest[::max(1, len(rest) // 28)][:28]
        for n in pick:
            z.extract(n, CACHE)


def _project(scratch):
    dst = os.path.join(scratch, "hotwheels")
    for base, _dirs, files in os.walk(CACHE):
        for name in files:
            src = os.path.join(base, name)
            out = os.path.join(dst, os.path.relpath(src, CACHE))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            try:
                os.link(src, out)
            except OSError:
                shutil.copy2(src, out)
    return dst


def _serve(repo, scratch, project):
    launcher = os.path.join(scratch, "launch2127.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "ap",
                   "manufacturers": {"ap": {
                       "extract_input": PKG, "extract_output": project,
                       "write_assets": project, "write_upd": PKG}}}, f)
    import site
    return webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages()})


def main():
    repo, out_dir = sys.argv[1:3]
    after = "--after" in sys.argv
    tag = "after_" if after else "before_"
    os.makedirs(out_dir, exist_ok=True)
    _cache()
    scratch = tempfile.mkdtemp(prefix="pad2127-")
    project = _project(scratch)
    proc, url = _serve(repo, scratch, project)
    api = lambda m, *a: webui_shot.api(url, m, *a)          # noqa: E731
    state = lambda: webui_shot.state(url)                    # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script(
                "try { localStorage.setItem('pad.log.open', '0'); } "
                "catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true",
                                   timeout=60000)
            api("ui.pick_manufacturer", "ap")
            time.sleep(1)
            api("ui.select_tab", "video")
            deadline = time.time() + 300
            while time.time() < deadline:
                v = state().get("video") or {}
                if v.get("rows") and not v.get("scanning"):
                    break
                time.sleep(1)
            time.sleep(2)
            v = state().get("video") or {}
            print("rows:", len(v.get("rows") or []), "quality_report:",
                  v.get("quality_report"), "best_supported:",
                  v.get("best_supported"), flush=True)

            # 1. the More menu
            page.locator('button[aria-label="More"]:visible').first.click()
            time.sleep(1)
            page.screenshot(path=os.path.join(out_dir, tag + "video_menu.png"))
            page.keyboard.press("Escape")
            time.sleep(1)

            # 2. the Check window, run on the package
            api("video.quality_open")
            time.sleep(1)
            api("video.quality_set_card", PKG)
            api("video.quality_check", PKG)
            deadline = time.time() + 900
            while time.time() < deadline:
                q = (state().get("video") or {}).get("quality") or {}
                if not q.get("busy"):
                    break
                time.sleep(2)
            time.sleep(2)
            q = (state().get("video") or {}).get("quality") or {}
            print("check:", q.get("summary"), "| rows:",
                  len(q.get("rows") or []), flush=True)
            page.screenshot(path=os.path.join(out_dir, tag + "check.png"))
            api("video.quality_close")
            time.sleep(1)

            # 3. the Best quality window
            ok = api("video.best_open")
            time.sleep(2)
            print("best_open:", ok, flush=True)
            page.screenshot(path=os.path.join(out_dir, tag + "best.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
