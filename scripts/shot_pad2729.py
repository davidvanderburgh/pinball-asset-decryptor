"""The start of "Draft from a movie" with the help of its Callouts box open, for PAD-2729.

    python scripts/shot_pad2729.py REPO OUT PROJECT --film MOVIE --prefix before|after

PROJECT is a scratch project with a clip and a callout in it.  Nothing is drafted, so no speech model is loaded.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2468 as base  # noqa: E402

PREFIX = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"


def draft(page, api, url, out):
    page.locator(".vid-draft").click()
    page.locator(".fd-modal").wait_for()
    page.get_by_role("button", name="Choose a movie…").click()
    page.wait_for_timeout(2500)
    page.locator(".fd-want .chk", has_text="Callouts").hover()
    page.wait_for_timeout(1500)
    page.screenshot(path=os.path.join(out, "%s_draft-start.png" % PREFIX))
    print("shot", flush=True)


if __name__ == "__main__":
    base.draft = draft
    base.main()
