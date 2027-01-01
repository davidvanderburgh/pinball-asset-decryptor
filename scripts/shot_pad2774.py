"""Pictures for PAD-2774 (a film that has to be played whole is played by the graphics card): the draft window's tip, the
window at work with the log open, and the help.

    python scripts/shot_pad2774.py REPO OUT PROJECT MOVIE before|after

PROJECT is a scratch copy: its draft is started over.
"""
import json
import os
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2286 import LAUNCHER, W, H  # noqa: E402
from shot_pad2468 import PICKERS  # noqa: E402


def main():
    repo, out, project, film = (os.path.abspath(a) for a in sys.argv[1:5])
    prefix = sys.argv[5]
    scratch = tempfile.mkdtemp(prefix="PAD-2774-")
    launcher = os.path.join(scratch, "launch.py")
    line = "from pinball_decryptor.webui import host\n"
    with open(launcher, "w", encoding="utf-8") as f:
        head, tail = (LAUNCHER % repo).split(line)
        f.write(head + PICKERS % (film, []) + line + tail)
    if os.path.exists(os.path.join(project, ".film_draft.json")):
        os.remove(os.path.join(project, ".film_draft.json"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_SPLIT_CARD": "0",
                   "PAD_DRAFT_CACHE": os.path.join(scratch, "drafts"), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": W, "height": H})

            def shoot(name):
                page.wait_for_timeout(600)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name, flush=True)
            page.add_init_script("try { localStorage.setItem('pad.log.open', '1'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.set_era", "spike2")
            time.sleep(1)
            webui_shot.api(url, "ui.select_tab", "video")
            page.locator(".vid-tbl .tr, .vid-tbl [role=row]").nth(3).wait_for(timeout=120000)
            time.sleep(3)
            page.locator(".vid-draft").click()
            page.locator(".fd-modal").wait_for()
            page.get_by_role("button", name="Choose a movie…").click()
            page.wait_for_timeout(2500)
            page.locator(".fd-modal label", has_text="Clips").first.hover()
            page.wait_for_timeout(1200)
            shoot("draft-start")
            page.get_by_role("button", name="Make the draft").click()
            page.wait_for_timeout(50000)
            shoot("draft-working")
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
            shoot("draft-log")
            page.locator(".topbar .sx-help").click()
            page.wait_for_timeout(1500)
            words = page.get_by_text("A whole movie takes", exact=False).last
            if not words.count():
                page.get_by_text("Draft from a movie").last.click()
            words.scroll_into_view_if_needed(timeout=8000)
            shoot("help-draft")
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
