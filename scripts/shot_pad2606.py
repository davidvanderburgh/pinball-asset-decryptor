"""PAD-2606: the Getting started page and the editor's tour, shot from any checkout.

    python scripts/shot_pad2606.py <repo> <out dir> <before|after> <getting-started|editor-tour-zoom> [zoom] [light] [lang]

Each screen is a run of its own (its own server and browser), so several can run side by side.
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_getting_started_videos as M  # noqa: E402
import shot_pad1671 as E  # noqa: E402


def main():
    from playwright.sync_api import sync_playwright
    repo, out, prefix, screen = sys.argv[1:5]
    more = sys.argv[5:]
    zoom = next((int(a) for a in more if a.isdigit()), 125 if screen == "editor-tour-zoom" else 100)
    M.REPO = os.path.abspath(repo)
    work = tempfile.mkdtemp(prefix="PAD-2606-shot-")
    settings = {"theme": "light" if "light" in more else "dark", "ui_language": "de" if "de" in more else "en"}
    with sync_playwright() as pw:
        app = M.App(pw, work, settings)
        try:
            pg = app.page
            if screen == "getting-started":
                M.to_spike2(app)
                app.api("shell.zoom", zoom / 100)
                app.api("shellx.getting_started_open")
                time.sleep(1.0)
                pg.click(".sx-gs-task:has-text('Swap a video'), .sx-gs-task >> nth=3")
            else:
                proj = E.make_project(M.REPO, work)
                M.to_spike2(app)
                app.api("extract.use_recent", "output", proj)
                app.api("ui.select_tab", "vmodes")
                app.wait(lambda: app.state("vmodes").get("modes"), 30)
                app.api("vmodes.select", "night-harbour")
                time.sleep(1.0)
                app.api("shell.zoom", zoom / 100)
                pg.click(".vm-page .pagehead button:has-text('Edit')")
                pg.wait_for_function("window.__vmEditor && window.__vmEditor.ready", timeout=30000)
                time.sleep(0.8)
                pg.keyboard.press("ArrowRight")             # The stage
                time.sleep(0.4)
                pg.keyboard.press("ArrowRight")             # Assets
            time.sleep(1.2)
            pg.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, screen)))
            print("shot", prefix, screen, "errors:", app.errors)
        finally:
            app.close()


if __name__ == "__main__":
    main()
