"""PAD-2686 screenshots and GIFs: the moments on the TV page and the stream overlay after a machine was turned off and on,
which makes its games count from 1 again.

    python scripts/shot_pad2686.py <repo> <out-dir> <before|after> [stills] [motion]

houdini: tests/data/pad2686_houdini.json, every post of American Pinball's Houdini in the emulator, turned on twice
(scripts/proof_pad2686_rig.sh).  spike1: a Stern Spike 1 machine, which only sends finished games, as its sender writes them."""
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import webui_shot  # noqa: E402
from shot_pad2657 import FITS, actor  # noqa: E402

NAMES = ["KAT", "DAV"]             # as typed on the machine or in the app: a champion without a name waits half a minute for one
RECORDED = os.path.join(HERE, "..", "tests", "data", "pad2686_houdini.json")


def report(scores):
    return {"source": "PAD score feed", "game": "Ghostbusters LE 1.17", "port": "ghostbusters_le 1.17", "game_number": 1,
            "game_type": None, "challenge": None, "time": None, "players": len(scores), "scores": scores,
            "insider": [None] * len(scores), "names": NAMES}


def stories():
    """name -> (posts before the page is opened, [(seconds, post)] while it is on)"""
    out = {"spike1": ([report([48210370, 61544820])], [(0, report([88120450, 73650990]))])}
    if os.path.exists(RECORDED):
        with open(RECORDED, encoding="utf-8") as f:
            first, second = json.load(f)
        end = next(i for i, (_t, d) in enumerate(second) if d.get("event") == "game_end")
        named = lambda d: dict(d, names=NAMES[:len(d["scores"])]) if d.get("scores") else d       # noqa: E731
        out["houdini"] = [named(d) for _t, d in first + second[:end]], [(t, named(d)) for t, d in second[end:]]
    return out


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what, only = sys.argv[4:] or ["stills", "motion"], os.environ.get("ONLY", "").split()
    scratch = tempfile.mkdtemp(prefix="PAD-2686-shot-")
    from playwright.sync_api import sync_playwright
    proc, url, api = S.serve(repo, scratch)
    try:
        with sync_playwright() as p:
            api("network.live_do", "turn", True)
            while not (webui_shot.state(url)["network"].get("live") or {}).get("tv"):
                time.sleep(0.3)
            port = int(re.search(r":(\d+)/", webui_shot.state(url)["network"]["live"]["tv"]).group(1))

            def post(doc, host=2):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=("127.0.0.%d" % host, 0))
                c.request("POST", "/scores", json.dumps(doc), {"Content-Type": "application/json", "Host": "127.0.0.1:%d" % port})
                assert c.getresponse().status in (200, 204)
                c.close()

            for name, (before, rest) in stories().items():
                for path, w, h, scale in (("tv", 1280, 720, 0.5), ("overlay", 1280, 300, 0.7)):
                    shot = "%s-%s" % (path, name)
                    if only and shot not in only:
                        continue
                    for kind in what:
                        api("network.live_do", "clear")
                        time.sleep(0.3)
                        S.Feed(port).over(3, S.DEADPOOL, [402118650, 388764100], initials="MIK")
                        for doc in before:
                            post(doc)
                        b = p.chromium.launch(channel="msedge")
                        page = b.new_page(viewport={"width": w, "height": h})
                        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                        page.goto("http://127.0.0.1:%d/%s" % (port, path))
                        if path == "overlay":
                            page.wait_for_timeout(32000)        # the first game's final scores are gone by then
                            page.evaluate(S.BEHIND)
                        page.wait_for_timeout(1300)
                        todo = [d for _t, d in rest]
                        if kind == "stills":
                            page.evaluate("""() => { window.saw = new Set(); const look = () => { for (const q of ['.flight', '.crown-moment', '.rise',
                                '#banner:not([hidden])', '#game:not([hidden])']) if (document.querySelector(q)) saw.add(q); requestAnimationFrame(look); }; look(); }""")
                            for doc in todo:
                                post(doc)
                            page.wait_for_timeout(4300)
                            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, shot)))
                            page.wait_for_timeout(8000)
                            print(prefix, shot, "port", port, "seen:", page.evaluate("[...saw]"), page.evaluate(FITS), flush=True)
                        else:
                            first = rest[0][0]
                            S.film(page, 11500 if path == "tv" else 8000,
                                   actor([900 + (t - first) * 1000 for t, _d in rest], lambda: post(todo.pop(0))),
                                   os.path.join(out, "%s_%s-motion.gif" % (prefix, shot)), scale)
                        b.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
