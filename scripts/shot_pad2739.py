"""PAD-2739 proof shots: the Blocks editor's drop target conditions.

    python scripts/shot_pad2739.py <repo to run> <out dir> --prefix before|after [--card <Spike 2 card>]

Serves <repo> as shot_pad2268 does on a scratch project made from the card and shoots the Conditions group of the
palette, <prefix>_drop-conditions.png (after: the pointer on the bank condition); after, also the two conditions inside
If blocks, after_drop-conditions-script.png. Nothing is built.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402

CARD = os.path.join(r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2", "deadpool_le-1_16_0.Release.8G.sdcard.raw")


def program(after):
    n = S._num
    do = [{"op": "score", "points": n(500000)}]
    if after:
        do = [{"op": "if", "cond": {"k": "drops", "what": "bashpool", "target": 2, "state": "down"},
               "then": [{"op": "score", "points": n(500000)}], "else": []},
              {"op": "if", "cond": {"k": "drops", "what": "left", "target": 0, "state": "some"},
               "then": [{"op": "score", "points": n(1000000)}], "else": []},
              {"op": "if", "cond": {"k": "drops", "what": "*", "target": 0, "state": "down"},
               "then": [{"op": "score", "points": n(5000000)}, {"op": "drop", "what": "*", "to": "up"}], "else": []}]
    return {"scripts": [{"hat": {"kind": "any_shot", "when": "running"}, "do": do}], "vars": [], "timers": []}


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--card", default=CARD)
    a = ap.parse_args()
    after = a.prefix == "after"
    api, url, _project, _settings = S.serve(os.path.abspath(a.repo), a.card)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": S.W, "height": S.H}).new_page()
        S.open_blocks(page, api, url, program(after))
        page.evaluate("""() => { const p = document.querySelector('.bk-palette');
            const h = [...p.querySelectorAll('.bk-pal-h')].find((x) => x.textContent.trim() === 'Conditions');
            p.scrollTop += h.getBoundingClientRect().top - p.getBoundingClientRect().top - 40; }""")
        page.mouse.move(5, 5)
        time.sleep(1)
        path = os.path.join(a.out, "%s_drop-conditions-script.png" % a.prefix)
        if after:
            page.evaluate("""() => { const c = [...document.querySelectorAll('.bk-w')].filter((x) => /^(is|are)$/.test(x.textContent.trim()));
                c[0].scrollIntoView({ block: 'center' }); }""")
            time.sleep(1)
            page.screenshot(path=path)
            print("shot", path, "problems:", page.locator(".bk-problem").count(), flush=True)
            page.locator(".bk-pal", has_text="drop target").last.hover()
            time.sleep(1.5)
        path = os.path.join(a.out, "%s_drop-conditions.png" % a.prefix)
        page.screenshot(path=path)
        print("shot", path, flush=True)
        browser.close()


if __name__ == "__main__":
    main()
    os._exit(0)
