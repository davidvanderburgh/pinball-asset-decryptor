"""PAD-2065 proof shots: the Modes tab on a laptop-sized window, a blocks mode open.

    python scripts/shot_pad2065.py <repo> <out_png> [--menu] [--size WxH]

<repo> is the source tree to serve (the ticket branch, or a ``git archive`` of the commit before
it for the "before" shot). A scratch Godzilla Pro 1.15 project gets four blocks modes and the
first one is opened. The window is 1536x820 by default: a 1920x1080 screen at 125% scaling,
maximized, which is what the reporter's screenshot shows. --menu also opens the mode list's
More menu (a tree that has one); --insider hovers the head's Insider Connected chip. Nothing real is touched: scratch settings, scratch project.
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


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    menu = "--menu" in sys.argv
    size = sys.argv[sys.argv.index("--size") + 1] if "--size" in sys.argv else "1536x820"
    w, h = (int(v) for v in size.split("x"))
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(os.path.dirname(out), exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2065-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slugs = [BM.new_blocks_mode(project, n, example="ramps")[0]
             for n in ("RAMP FRENZY", "BUILDING SMASH", "TANK ATTACK", "KAIJU RUSH")]
    proc, url = S._serve(repo, scratch, project)
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": w, "height": h})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            webui_shot.api(url, "modes.select", slugs[0], "code")
            time.sleep(4)
            if "--insider" in sys.argv:                 # hover the Insider Connected chip: its tooltip
                c = page.locator(".modes-insider")
                if c.count():
                    c.first.hover()
                    time.sleep(1.5)
            if menu:
                b = page.locator(".modes-list-ft button", has_text="More")
                if b.count():
                    b.first.click()
                    time.sleep(1)
                else:
                    print("no More button: shooting what is there", flush=True)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
            if errors:
                print("PAGE ERRORS:", errors, flush=True)
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
