"""Pictures of "Draft from a movie" for PAD-2779 (music from the movie), driven on a real project.

    python scripts/shot_pad2779.py REPO OUT PROJECT --film MOVIE --prefix before
    python scripts/shot_pad2779.py REPO OUT PROJECT --film MOVIE

Before: the window with the movie picked, and its review, which has no music.  After: the same with the movie's music,
"Another", and the kept ones in their slots.  PROJECT is a scratch copy: its draft is started over.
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
from shot_pad2468 import PICKERS, arg  # noqa: E402


def drive(page, out, prefix):
    def shoot(name):
        page.wait_for_timeout(600)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
        print("shot", name, flush=True)
    b = page.get_by_role
    after = prefix == "after"
    page.locator(".vid-draft").click()
    page.locator(".fd-modal").wait_for()
    b("button", name="Choose a movie…").click()
    page.wait_for_timeout(3000)
    shoot("draft-start")
    tick = lambda name: page.locator(".fd-want label", has_text=name).first.click()     # noqa: E731
    tick("Callouts")
    if after:
        tick("Clips")
    t = time.time()
    b("button", name="Make the draft").click()
    page.wait_for_timeout(4000)
    if after:
        shoot("draft-working")
    page.locator(".fd-tbl .tr").nth(2).wait_for(timeout=1800000)
    print("drafted in %.0f s" % (time.time() - t), flush=True)
    page.wait_for_timeout(9000)
    if not after:
        shoot("draft-music")
        return
    page.wait_for_function("!document.querySelector('.fd-modal .ft .progress') && !/Making previews/.test(document.querySelector('.fd-modal .ft').textContent)",
                           timeout=1800000)
    print("all heard in %.0f s" % (time.time() - t), flush=True)
    shoot("draft-music")
    page.locator(".fd-big button", has_text="Another").click()
    page.wait_for_timeout(1500)
    shoot("draft-music-another")
    page.wait_for_function("!document.querySelector('.fd-tunebox .small.muted.nw')", timeout=300000)
    for n in range(3):
        page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(n).click()
    page.wait_for_timeout(500)
    page.locator(".fd-modal .ft .btn.primary").click()
    page.locator(".fd-modal .note.ok, .fd-modal .note.err").first.wait_for(timeout=600000)
    shoot("draft-music-used")


def main():
    repo, out, project = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    scratch = tempfile.mkdtemp(prefix="PAD-2779-")
    launcher = os.path.join(scratch, "launch.py")
    head, tail = (LAUNCHER % repo).split("from pinball_decryptor.webui import host\n")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(head + PICKERS % (arg("--film"), []) + "from pinball_decryptor.webui import host\n" + tail)
    for name in (".film_draft.json", ".staged_changes.json"):
        try:
            os.remove(os.path.join(project, name))
        except OSError:
            pass
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge", args=["--mute-audio"]).new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "video")
            page.locator(".vid-tbl .tr, .vid-tbl [role=row]").nth(3).wait_for(timeout=120000)
            time.sleep(4)
            try:
                drive(page, out, prefix)
            except Exception:
                page.screenshot(path=os.path.join(scratch, "failed.png"))
                print("failed, see", os.path.join(scratch, "failed.png"))
                raise
            print("page errors:", errors)
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
