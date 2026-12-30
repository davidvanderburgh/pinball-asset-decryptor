"""PAD-2664 proof: the bot's panel halfway through a real run, from the state scripts/rig_pad2554.py keeps (a-running.json).

    python scripts/shot_pad2664.py <repo> <out dir> <before|after> <run dir> [--light] [--phone]

Serves <repo> on scratch settings. Nothing real is touched.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad232 as S  # noqa: E402
from shot_pad2613 import OPEN  # noqa: E402


def main():
    repo, out, prefix, run = (os.path.abspath(a) if i != 2 else a for i, a in enumerate(sys.argv[1:5]))
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    from playwright.sync_api import sync_playwright
    scratch = tempfile.mkdtemp(prefix="PAD-2664-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, "RAMP RUSH", example="ramps")[0]
    with open(os.path.join(run, "a-running.json"), encoding="utf-8") as f:
        bot = dict(json.load(f), open=slug, slug=slug, offer=True, busy=True, changed=False)
    proc, url = S._serve(repo, scratch, project)
    try:
        with sync_playwright() as p:
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            webui_shot.api(url, "modes.select", slug, "code")
            size = {"width": 420, "height": 900} if "--phone" in sys.argv else {"width": 1280, "height": 900}
            page = p.chromium.launch(channel="msedge").new_page(viewport=size)
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); "
                                 "localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".bk-vars", timeout=60000)
            if "--light" in sys.argv:
                page.evaluate("document.documentElement.classList.add('light')")
            page.evaluate(OPEN, bot)
            page.wait_for_selector(".bot-now")
            page.wait_for_timeout(1500)
            shape = os.path.join(out, "%s_bot-panel%s.png" % (prefix, "-phone" if "--phone" in sys.argv else ""))
            page.screenshot(path=shape)
            print(shape, page.inner_text(".bot-now"), flush=True)
            page.context.browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
