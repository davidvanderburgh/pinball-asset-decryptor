"""Pictures of "Draft from a movie" for PAD-2654 (the film's own lines for the callouts), driven on a real project.

    python scripts/shot_pad2654.py REPO OUT PROJECT --film MOVIE --prefix before
    python scripts/shot_pad2654.py REPO OUT PROJECT --film MOVIE [--clips] [--word turtle]

PROJECT is a scratch copy: its draft is started over, and what is kept is used in it.  Without --clips only the callouts are
drafted, which is quick when PAD_DRAFT_CACHE has heard the film already.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2468 as base  # noqa: E402

BEFORE = "before" in sys.argv
WORD = sys.argv[sys.argv.index("--word") + 1] if "--word" in sys.argv else "turtle"


def draft(page, api, url, out):
    def shoot(name):
        page.wait_for_timeout(600)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % ("before" if BEFORE else "after", name)))
        print("shot", name, flush=True)

    def part(name):
        page.locator(".fd-bar .seg button", has_text=name).click()
        page.wait_for_timeout(1500)
    b = page.get_by_role
    page.locator(".vid-draft").click()
    page.locator(".fd-modal").wait_for()
    b("button", name="Choose a movie…").click()
    page.wait_for_timeout(2500)
    shoot("draft-start")
    if not BEFORE and "--clips" not in sys.argv:
        page.locator(".fd-want .chk", has_text="Clips").click()
        page.wait_for_timeout(400)
    t = time.time()
    b("button", name="Make the draft").click()
    page.locator(".fd-tbl .tr").nth(2).wait_for(timeout=1200000)
    print("drafted in %.0f s" % (time.time() - t), flush=True)
    if BEFORE:
        page.wait_for_function("document.querySelectorAll('.fd-tbl .fd-still img').length > 5", timeout=120000)
        page.wait_for_timeout(9000)
        shoot("draft-review")
        return
    if "--clips" in sys.argv:
        page.wait_for_timeout(9000)
        shoot("draft-clips")
        part("Callouts")
    page.wait_for_function("document.querySelectorAll('.fd-tune button:not([disabled])').length > 1", timeout=60000)
    page.locator(".fd-bar .seg button", has_text="Good").click()
    page.wait_for_timeout(1500)
    page.locator(".fd-tbl .fd-two").nth(4).click()
    page.wait_for_timeout(2500)
    shoot("draft-review")
    page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(0).click()
    page.locator(".fd-tbl .fd-acts button", has_text="Keep").nth(1).click()
    b("button", name="Find a line in the movie…").click()
    page.locator(".fd-find.wide input").fill(WORD)
    page.wait_for_timeout(1200)
    page.locator(".fd-tbl .tr button.icon").nth(5).click()
    page.wait_for_function("[...document.querySelectorAll('audio')].some((a) => !a.paused && a.currentTime > 0)", timeout=20000)
    print("a found line plays", flush=True)
    shoot("draft-find")
    b("button", name="Use this one").nth(5).click()
    page.wait_for_timeout(2000)
    b("button", name="Back to the callouts").click()
    page.wait_for_timeout(500)
    shoot("draft-own")
    t = time.time()
    page.locator(".fd-modal .ft .btn.primary").click()
    page.locator(".fd-modal .note.ok").wait_for(timeout=300000)
    print("used in %.0f s: %s" % (time.time() - t, page.locator(".fd-modal .note.ok").inner_text()), flush=True)
    shoot("draft-used")
    with open(os.path.join(os.path.abspath(sys.argv[3]), ".staged_changes.json"), encoding="utf-8") as f:
        print("staged:", json.dumps(json.load(f).get("audio"), indent=1), flush=True)
    page.locator(".fd-modal .ft button", has_text="Take the").click()
    page.wait_for_timeout(2500)
    with open(os.path.join(os.path.abspath(sys.argv[3]), ".staged_changes.json"), encoding="utf-8") as f:
        print("after taking back:", json.load(f).get("audio"), flush=True)
    print("note:", page.locator(".fd-modal .note.ok").inner_text(), flush=True)


if __name__ == "__main__":
    base.draft = draft
    base.main()
