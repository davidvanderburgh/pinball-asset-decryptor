"""PAD-2789 proof shots: the Blocks editor's "When a drop target is hit" block.

    python scripts/shot_pad2789.py <repo to run> <out dir> --prefix before|after [--card <Spike 2 card>]

Serves <repo> as shot_pad2268 does on a scratch project made from a The Beatles card.  before: the same action said
once for each of F, A and B.  after: one block for the left bank and one for any drop target, then the list of banks
open.  Nothing is built.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402

CARD = os.path.join(r"E:\D-drive backup 2026-12-23\Pinball\images\Stern\spike2", "beatles-1_29_0.Release.8G.sdcard.raw")


def program(after, shots):
    n = S._num
    do = [{"op": "score", "points": n(500000)}]
    hats = ([{"kind": "drop_hit", "what": "left", "when": "running"}, {"kind": "drop_hit", "what": "*", "when": "running"}]
            if after else [{"kind": "shot", "shot": s, "when": "running"} for s in shots])
    return {"scripts": [{"hat": h, "do": do} for h in hats], "vars": [], "timers": []}


def main():
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--card", default=CARD)
    ap.add_argument("--shots", default="FAB drop F,FAB drop A,FAB drop B")
    a = ap.parse_args()
    after = a.prefix == "after"
    api, url, _project, _settings = S.serve(os.path.abspath(a.repo), a.card)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": S.W, "height": S.H}).new_page()
        S.open_blocks(page, api, url, program(after, a.shots.split(",")))
        page.get_by_role("button", name="Full screen").first.click()
        time.sleep(1)
        page.evaluate("""() => { document.querySelector('.bk-palette').scrollTop = 0;
            const w = [...document.querySelectorAll('.bk-w')].find((x) => /^When/.test(x.textContent.trim()));
            w.scrollIntoView({ block: 'center' }); }""")
        page.mouse.move(5, 5)
        time.sleep(1)
        print("problems:", page.locator(".bk-problem").count(), flush=True)
        path = os.path.join(a.out, "%s_drop-hit.png" % a.prefix)
        page.screenshot(path=path)
        print("shot", path, flush=True)
        if after:                                   # the banks to pick from
            box = page.evaluate("""() => { const s = [...document.querySelectorAll('select')].find((x) => /left drop targets/.test((x.selectedOptions[0] || {}).text || ''));
                let e = s; while (e && !e.getBoundingClientRect().width) e = e.parentElement;
                const r = e.getBoundingClientRect(); return [r.x + 30, r.y + r.height / 2, e.outerHTML.slice(0, 300)]; }""")
            page.mouse.click(box[0], box[1])
            time.sleep(1)
            path = os.path.join(a.out, "after_drop-hit-banks.png")
            page.screenshot(path=path)
            print("shot", path, flush=True)
        browser.close()


if __name__ == "__main__":
    main()
    os._exit(0)
