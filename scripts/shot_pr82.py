"""PR #82 (PAD-2031) proof shots: the Spooky tab's Prerequisites strip when PAD's PATH is stale.

    python scripts/shot_pr82.py <repo to run> <out file.png>

Serves <repo> on a copy of the real settings with the prerequisite check on and a PATH that keeps
Windows and ffmpeg's folder but not GnuPG's, as when PAD was started before GnuPG's installer added
it. GnuPG itself stays installed where its installer puts it. Before PR #82 the strip shows gpg
missing; after it, gpg is found and the strip does not show.
"""
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from take_screenshots import settings_path  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    webui_shot.REPO = repo
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    stale = [os.path.join(windir, "System32"), windir]
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        stale.append(os.path.dirname(ffmpeg))
    scratch = tempfile.mkdtemp(prefix="pr82-")
    proc, url = webui_shot.start_server(settings_path(), scratch, extra_env={
        "PYTHONPATH": repo + os.pathsep + site.getusersitepackages(),
        "PAD_UI_NO_PREREQS": "", "PATH": os.pathsep.join(stale)})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "spooky")
            # Let every host and WSL probe come back before the shot.
            t0 = time.time()
            while time.time() - t0 < 45:
                page.wait_for_timeout(1000)
                if page.locator(".sx-prereqs").count() and not page.get_by_text("[?]").count():
                    break
            page.wait_for_timeout(2000)
            strip = page.locator(".sx-prereqs")
            print("strip shown:", bool(strip.count()),
                  strip.first.inner_text().replace("\n", " ") if strip.count() else "")
            page.screenshot(path=out, clip={"x": 0, "y": 0, "width": 1440, "height": 420})
            browser.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
