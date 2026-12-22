"""PAD-2266 proof shots: a variable's starting number in the Variables row of a blocks mode.

    python scripts/shot_pad2266.py <repo to run> <out dir> --prefix before|after

Serves <repo> on a scratch Godzilla project with Ben's variable (drop_target_level, each game, shared). After: types a
starting number into the page's box as a user does, reads back what was saved, and empties it again on the second one.
Shoots <prefix>_variables.png.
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

VARS = [("drop_target_level", "game", True), ("ramps_made", "ball", False)]


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2266-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, "DROP TARGET LEVELS", example="ramps")[0]
    prog = BM.load(project, slug)
    prog["vars"] = [{"name": n, "reset": r, "shared": s} for n, r, s in VARS]
    BM.save(project, slug, prog)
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
            page.evaluate("document.querySelector('.bk-vars').scrollIntoView({block: 'center'})")
            starts = page.locator(".bk-vt-row input.mono, .bk-vt-row .mono input")
            if starts.count():
                starts.nth(0).fill("3")
                starts.nth(1).fill("7")
                time.sleep(2.5)
                print("typed:", BM.load(project, slug)["vars"], flush=True)
                starts.nth(1).fill("")
                time.sleep(2.5)
                print("second emptied:", BM.load(project, slug)["vars"], flush=True)
                starts.nth(1).fill("2.5")
                time.sleep(2.5)
                print("2.5 typed:", BM.problems(BM.load(project, slug)), flush=True)
                starts.nth(1).fill("")
                time.sleep(2.5)
            page.mouse.move(5, 5)
            time.sleep(.8)
            page.screenshot(path=os.path.join(out, prefix + "_variables.png"))
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
