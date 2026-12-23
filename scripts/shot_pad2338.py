"""PAD-2338 proof shot of a Blocks mode's page with nothing running.

    python scripts/shot_pad2338.py <repo> <out dir> [--prefix before|after]

Serves <repo> on scratch settings with a scratch Godzilla Pro 1.15 project that has the starter Blocks mode, and
writes <prefix>_blocks-watch.png. The page while the mode runs in the emulator is scripts/rig_pad2338.py's job.
Nothing real is touched.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad232 as S  # noqa: E402

AT = ("(() => { const e = [...document.querySelectorAll('.bk-vars')][0]; e.scrollIntoView({block: 'start'}); })()")


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2338-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, "RAMP RUSH", example="ramps")[0]
    proc, url = S._serve(repo, scratch, project)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            webui_shot.api(url, "modes.select", slug, "code")
            time.sleep(2)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".bk-vars", timeout=60000)
            time.sleep(2)
            page.evaluate(AT)
            time.sleep(.5)
            page.screenshot(path=os.path.join(out, prefix + "_blocks-watch.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
