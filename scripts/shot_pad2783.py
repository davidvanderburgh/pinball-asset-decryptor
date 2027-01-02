"""PAD-2783: a video mode from a sentence, shot from any checkout.

    python scripts/shot_pad2783.py <repo> <out dir> <before|after> [light]

Before: the New video mode window and the tab after it made one. After: the sentence's box in that window, and the plan
of a sentence it cannot use all of (this writes a real plan, about half a minute)."""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_getting_started_videos as M  # noqa: E402
import shot_pad1671 as E  # noqa: E402


def open_tab(pw, repo, light=False):
    M.REPO = os.path.abspath(repo)
    work = tempfile.mkdtemp(prefix="PAD-2783-shot-")
    app = M.App(pw, work, {"theme": "light" if light else "dark", "ui_language": "en"})
    proj = E.make_project(M.REPO, work)
    M.to_spike2(app)
    app.api("extract.use_recent", "output", proj)
    app.api("ui.select_tab", "vmodes")
    app.wait(lambda: app.state("vmodes").get("modes"), 30)
    time.sleep(1.0)
    return app, proj


def main():
    from playwright.sync_api import sync_playwright
    repo, out, prefix = sys.argv[1:4]
    with sync_playwright() as pw:
        app, _proj = open_tab(pw, repo, "light" in sys.argv[4:])
        pg = app.page
        try:
            pg.click("button:has-text('New video mode')")
            time.sleep(1.5)
            pg.screenshot(path=os.path.join(out, prefix + "_new-video-mode.png"))
            if prefix == "before":
                pg.click(".vm-new button:has-text('Make it')")
                time.sleep(3)
                pg.screenshot(path=os.path.join(out, "before_made.png"))
            else:                           # a plan with words that no line of it uses, marked
                pg.fill(".vmw-box textarea", "a cowboy rides his horse from a stampede of angry bulls while his "
                                             "grandmother knits a scarf")
                pg.screenshot(path=os.path.join(out, prefix + "_new-video-mode.png"))
                pg.click(".vm-new button:has-text('Plan it')")
                app.wait(lambda: (app.state("vmodes").get("words") or {}).get("plan"), 240)
                time.sleep(1)
                pg.screenshot(path=os.path.join(out, prefix + "_plan-left-out.png"))
            print("shot", prefix, "errors:", app.errors)
        finally:
            app.close()


if __name__ == "__main__":
    main()
