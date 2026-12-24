"""PAD-2304 proof shots: a note on the Blocks page can be hidden, and looked at again later.

    python scripts/shot_pad2304.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project recorded as made from the Godzilla LE 1.16 card, makes a
blocks mode no block starts (one note about the whole mode, one about a Light row) and shoots:
  <prefix>_blocks_notes.png             both notes
  <prefix>_blocks_notes_hidden.png      both hidden, folded to one line (before: nothing to press, the same page)
  <prefix>_blocks_notes_open.png        that line opened
  <prefix>_blocks_started_by_other.png  Ben's case: another blocks mode now starts it
After PAD-2304 it also checks a hide outlives a reload and a restart of the app. Nothing is built.

With --moved it shoots the reopened case alone (Ben: a hidden note "keeps expanding on its own"): the note on a script
that changes the variable it runs on is hidden, then a script is added above it, which gives it another number:
  <prefix>_blocks_note_moved.png        the page after that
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

CARD = os.environ.get("PAD2304_CARD", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
W, H = 1400, 1000
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def lit(shot, color, pattern="blink"):
    return {"op": "light_shot", "shot": shot, "color": color, "pattern": pattern}


SURGE = {"name": "POWER SURGE", "seconds": 30, "game_modes": "stack",
         "scripts": [{"hat": {"kind": "mode_start"},
                      "do": [lit("Left ramp", "#ff2000", "solid"), lit("Powerline center", "#ffffff"),
                             {"op": "score", "points": {"k": "num", "v": 1000000}}]},
                     {"hat": {"kind": "shot", "shot": "Left ramp"},
                      "do": [{"op": "score", "points": {"k": "num", "v": 2000000}}]}]}


# Ben's: a script run by a variable changing that changes it too, on purpose
COUNT = {"hat": {"kind": "var_changed", "var": "drop_target_level", "test": "any"},
         "do": [{"op": "change", "var": "drop_target_level", "by": {"k": "num", "v": 1}}]}
LEVELS = {"name": "DROP LEVELS", "seconds": 30, "game_modes": "stack", "vars": [{"name": "drop_target_level", "start": 0}],
          "scripts": [{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]}, COUNT]}
ADDED = {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": {"k": "num", "v": 1000000}}]}


def starter(slug):
    return {"name": "MASER STORM", "seconds": 30, "game_modes": "stack",
            "scripts": [{"hat": {"kind": "shot", "shot": "Left ramp", "when": "idle"}, "do": [{"op": "start_mode"}]},
                        {"hat": {"kind": "mode_end"}, "do": [{"op": "start_mode", "mode": slug}]}]}


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2304-")
    project = os.path.join(scratch, "Godzilla Extract")
    os.makedirs(os.path.join(project, "modes"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.16.0"}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)

    def serve():
        return webui_shot.start_server(
            settings, scratch, app_cmd=[sys.executable, launcher],
            extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                       "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})[1]

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")

        def opened(url, first=False):
            """A page of its own (nothing kept in the browser), on the Modes tab."""
            page = browser.new_context(viewport={"width": W, "height": H}).new_page()
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            if first:
                webui_shot.api(url, "ui.pick_manufacturer", "stern")
                time.sleep(1)
                webui_shot.api(url, "ui.set_era", "spike2")
                time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(3)
            return page

        def ready(page):
            page.wait_for_selector(".bk-pal", timeout=45000)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            time.sleep(1.5)

        def seen(page, what):
            print(what, "| notes:", [t[:50] for t in page.locator(".bk-ws .note").all_inner_texts()],
                  "| row icons:", page.locator(".bk-warn-icon").count(),
                  "| line:", page.locator(".bk-hidden-h").all_inner_texts())

        def shoot(page, screen):
            page.mouse.move(5, 5)
            page.evaluate("() => { const w = document.querySelector('.bk-ws'), s = document.querySelector('.bk-scripts');"
                          " w.scrollTop += s.getBoundingClientRect().top - w.getBoundingClientRect().top - 230; }")
            time.sleep(0.6)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, screen)))
            seen(page, screen)

        try:
            url = serve()
            page = opened(url, first=True)
            if "--moved" in sys.argv:
                slug = webui_shot.api(url, "modes.new_blocks_mode", LEVELS["name"])
                time.sleep(1)
                webui_shot.api(url, "modes.blocks_save", slug, LEVELS)
                page.reload()
                ready(page)
                seen(page, "at first")
                page.locator(".bk-ws .note").get_by_role("button", name="Hide", exact=True).first.click()
                time.sleep(0.5)
                seen(page, "hidden")
                webui_shot.api(url, "modes.blocks_save", slug, dict(LEVELS, scripts=[ADDED] + LEVELS["scripts"]))
                page.reload()
                ready(page)
                shoot(page, "blocks_note_moved")
                line = page.locator(".bk-hidden-h")
                if line.count():
                    line.click()
                    seen(page, "opened")
                    page.get_by_role("button", name="Show again").first.click()
                    time.sleep(0.5)
                    seen(page, "shown again")
                browser.close()
                return
            slug = webui_shot.api(url, "modes.new_blocks_mode", "POWER SURGE")
            slug = slug if isinstance(slug, str) else "power_surge"
            time.sleep(1)
            webui_shot.api(url, "modes.blocks_save", slug, SURGE)
            page.reload()
            ready(page)
            shoot(page, "blocks_notes")
            hide = page.locator(".bk-ws .note").get_by_role("button", name="Hide", exact=True)
            while hide.count():
                hide.first.click()
                time.sleep(0.3)
            shoot(page, "blocks_notes_hidden")
            line = page.locator(".bk-hidden-h")
            if line.count():
                line.click()
            shoot(page, "blocks_notes_open")
            if line.count():
                page.reload()
                ready(page)
                seen(page, "after a reload")
                time.sleep(3)
                webui_shot.stop_all()
                url = serve()
                page = opened(url)
                ready(page)
                seen(page, "after a restart, new browser")
                page.locator(".bk-hidden-h").click()
                again = page.get_by_role("button", name="Show again")
                while again.count():
                    again.first.click()
                    time.sleep(0.3)
                seen(page, "shown again")
            other = webui_shot.api(url, "modes.new_blocks_mode", "MASER STORM")
            other = other if isinstance(other, str) else "maser_storm"
            time.sleep(1)
            webui_shot.api(url, "modes.blocks_save", other, starter(slug))
            time.sleep(1)
            page.reload()
            ready(page)
            page.get_by_text("POWER SURGE").first.click()
            time.sleep(3)
            shoot(page, "blocks_started_by_other")
            browser.close()
        finally:
            webui_shot.stop_all()


if __name__ == "__main__":
    main()
