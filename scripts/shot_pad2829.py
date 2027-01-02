"""PAD-2829 shots: "Ask about saved progress" on Play options, for a project whose mode keeps progress between games.

    python scripts/shot_pad2829.py <repo to run> <out dir> --card <card image> --prefix before|after [--title Name]

Serves <repo> on scratch settings with a scratch project whose card is <card> (only read) and one blocks-free code mode
that keeps a value with pm_saved_put. With --prefix after it ticks the option through the page first.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2265 import LAUNCHER  # noqa: E402

STORY = """#include "pad_mode.h"
static void on_ball_end(void) { pm_saved_put("chapter", pm_player(), 2); }
static const struct pm_mode story = { .name = "STORY", .ball_end = on_ball_end };
PM_REGISTER(story);
"""


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d="": sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d       # noqa: E731
    card, prefix = os.path.abspath(arg("--card")), arg("--prefix", "after")
    scratch = tempfile.mkdtemp(prefix="PAD-2829-")
    project = os.path.join(scratch, arg("--title", "Uncanny X-Men"))
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--version", "0.98.0")}, f)
    mode = os.path.join(project, "modes", "story")
    os.makedirs(mode)
    with open(os.path.join(mode, "story.c"), "w", encoding="utf-8") as f:
        f.write(STORY)
    with open(os.path.join(mode, "assets.json"), "w", encoding="utf-8") as f:
        json.dump({"format": 1, "name": "STORY", "seconds": 60, "screen": False}, f)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": card, "extract_input": "", "era": "spike2"}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 1100})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: print("FAIL page error", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike2")

            def tips():
                for _ in range(4):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.3)
                page.mouse.move(2, 2)
                time.sleep(0.8)

            def shoot(name, at=None):
                tips()
                if at and page.locator(at).count():
                    page.locator(at).first.evaluate("e => e.scrollIntoView({block: 'center'})")
                    time.sleep(0.5)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name, flush=True)

            api("ui.select_tab", "playopts")
            page.wait_for_selector(".goto-prolonged_comp", state="attached", timeout=60000)
            tips()
            opt = ".goto-saved_ask"
            if prefix != "before":
                print({k: v for k, v in webui_shot.state(url)["modes"].items() if k.startswith("ask_")}, flush=True)
                page.locator(opt + " input[type=checkbox]").first.click()
                time.sleep(2)
            shoot("play-options", opt if prefix != "before" else ".goto-prolonged_comp")
            if prefix != "before":
                page.locator(opt + " .po-opt-t, " + opt + " label").first.hover()
                time.sleep(1.2)
                page.screenshot(path=os.path.join(out, "%s_play-options-tip.png" % prefix))
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
