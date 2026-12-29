"""PAD-2681 proof shots: the Blocks editor's drop target blocks.

    python scripts/shot_pad2681.py <repo to run> <out dir> --prefix before|after [--card <Spike 2 card>] [--name <suffix>]

Serves <repo> as shot_pad2268 does on a scratch project made from the card and shoots the Mechanisms group of the
palette, <prefix>_drop-targets<suffix>.png; after, with the drop target blocks in the script and the pointer on the
palette's first one. Nothing is built.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402

CARD = os.path.join(r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2", "deadpool_le-1_16_0.Release.8G.sdcard.raw")


def program(drops):
    n = S._num
    return {"scripts": [
        {"hat": {"kind": "mode_start"}, "do": [{"op": "score", "points": n(1000000)}]
         + [{"op": "drop", "what": w, "to": t} for w, t in drops]},
        {"hat": {"kind": "any_shot", "when": "running"}, "do": [{"op": "score", "points": n(500000)}]},
    ], "vars": [], "timers": []}


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--card", default=CARD)
    ap.add_argument("--name", default="")
    ap.add_argument("--drops", default="*:up bashpool:down")
    a = ap.parse_args()
    drops = [d.split(":") for d in a.drops.split()] if a.prefix == "after" else []
    api, url, _project, _settings = S.serve(os.path.abspath(a.repo), a.card)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": S.W, "height": S.H}).new_page()
        S.open_blocks(page, api, url, program(drops))
        page.evaluate("""() => { const p = document.querySelector('.bk-palette');
            const h = [...p.querySelectorAll('.bk-pal-h')].find((x) => x.textContent.trim() === 'Mechanisms');
            p.scrollTop += h.getBoundingClientRect().top - p.getBoundingClientRect().top - 40; }""")
        page.mouse.move(5, 5)
        time.sleep(1)
        first = page.locator(".bk-pal", has_text="drop target").first
        if drops and first.count():
            first.hover()
            time.sleep(1.5)
        path = os.path.join(a.out, "%s_drop-targets%s.png" % (a.prefix, a.name))
        page.screenshot(path=path)
        print("shot", path, "problems:", page.locator(".bk-problem").count(), flush=True)
        if drops:          # the blocks as rows of the script
            page.mouse.move(5, 5)
            page.evaluate("""() => { const w = [...document.querySelectorAll('.bk-w')].find((x) => x.textContent.trim() === 'Reset the');
                if (w) w.scrollIntoView({block: 'center'}); }""")
            time.sleep(1)
            path = os.path.join(a.out, "%s_drop-targets-script%s.png" % (a.prefix, a.name))
            page.screenshot(path=path)
            print("shot", path, flush=True)
        browser.close()


if __name__ == "__main__":
    main()
    os._exit(0)
