"""PAD-2622 proof shots: a long variable name typed into a blocks mode's variables.

    python scripts/shot_pad2622.py <repo> <out dir> [--prefix before|after]

Serves <repo> on scratch settings with a scratch Godzilla Pro 1.15 project, types a 47 character name over a
variable's (as a user does, so the box's own limit counts) and a long timer name, and writes
<prefix>_variable_names.png. Nothing real is touched.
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
from shot_pad2269 import _open  # noqa: E402
from shot_pad2567 import change, num, var  # noqa: E402

LONG = "left ramp shots made while the city is burning"
TIMER = "time left to reach the scoop before it closes"


def main():
    repo, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="PAD-2622_")
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, "RAMPS", example="ramps")[0]
    prog = BM.load(project, slug)
    prog["vars"] = [{"name": "ramps", "reset": "saved", "shared": False}, {"name": "drops", "reset": "game", "shared": False}]
    prog["timers"] = [{"name": "timer 1"}]
    prog["scripts"] = [{"hat": {"kind": "mode_start"}, "do": [
        {"op": "set", "var": "ramps", "value": num(0)}, change("ramps"),
        {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": var("ramps"), "b": num(3)},
         "then": [{"op": "score", "points": var("ramps")}, change("drops")], "else": []}]}]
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
            _open(page, url)
            if page.get_by_text("Got it", exact=True).count():
                page.get_by_text("Got it", exact=True).first.click()
                time.sleep(.5)
            for sel, text in ((".bk-vt-row input", LONG), (".bk-varbox.timer input", TIMER)):
                box = page.locator(sel).first
                box.click()
                page.keyboard.press("Control+A")
                page.keyboard.type(text, delay=15)
                time.sleep(1.5)
                print("typed %d, kept %d: %r" % (len(text), len(box.input_value()), box.input_value()), flush=True)
            page.get_by_text("Full screen", exact=True).first.click()
            time.sleep(1)
            page.evaluate("document.activeElement.blur(); document.querySelector('.bk-vt').scrollIntoView({ block: 'start' })")
            page.mouse.move(5, 5)
            time.sleep(1.2)
            page.screenshot(path=os.path.join(out, prefix + "_variable_names.png"))
            page.locator(".bk-vt-row input").first.hover()
            time.sleep(1.2)
            print("hover says the name:", page.get_by_text(LONG, exact=True).count() > 0, flush=True)
            for vw in (1100, 760):
                page.set_viewport_size({"width": vw, "height": 900})
                time.sleep(.7)
                print(vw, "table width, overflow px:", page.evaluate(
                    "(() => { const t = document.querySelector('.bk-vt'); return [t.clientWidth, t.scrollWidth - t.clientWidth, "
                    "document.documentElement.scrollWidth - innerWidth]; })()"), flush=True)
            saved = BM.load(project, slug)
            print("saved:", [v["name"] for v in saved["vars"]], [t["name"] for t in saved["timers"]], flush=True)
            print("problems:", BM.problems(saved), flush=True)
            print("page errors:", errors, flush=True)
            assert not errors
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
