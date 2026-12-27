"""PAD-2554 proof shots: the Modes tab's Try it row with a Blocks mode open, and the bot's panel with a report.

    python scripts/shot_pad2554.py <repo> <out dir> [--prefix before|after] [--report <bot.json>] [--running <bot.json>]

Serves <repo> on scratch settings with a scratch Godzilla project that has the starter Blocks mode and writes
<prefix>_modes-footer.png. --report / --running: the panel's state saved from a real run (scripts/rig_pad2554.py), put
on the page and shot as <prefix>_bot-report.png / <prefix>_bot-running.png. Nothing real is touched.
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


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    prefix = opt("--prefix", "after")
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2554-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, opt("--name", "RAMP RUSH"), example="ramps")[0]
    proc, url = S._serve(repo, scratch, project)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": int(opt("--width", "1440")), "height": 900})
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
            page.screenshot(path=os.path.join(out, prefix + "_modes-footer.png"))
            for name in ("report", "running"):
                if not opt("--" + name):
                    continue
                with open(opt("--" + name), encoding="utf-8") as f:
                    bot = dict(json.load(f), open=slug, slug=slug)
                page.evaluate("""async (bot) => { const st = await import('/static/js/core/store.js');
                    st.state.modes.bot = bot; const b = await import('/static/js/tabs/modes_bot.js'); b.openBot(); }""", bot)
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_bot-%s.png" % (prefix, name)))
                page.keyboard.press("Escape")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
