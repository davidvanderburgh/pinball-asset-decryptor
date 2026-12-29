"""PAD-2633 screenshots: the TV page with the posts real games of six makers sent on their emulators.

    python scripts/shot_pad2633.py <repo> <folder of recordings> <out-dir>

A recording is the server.jsonl of proof_pad2633_server.py. before: the old code's game; after: the new code's."""
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2608 as base  # noqa: E402
import webui_shot  # noqa: E402

GAMES = (("h78", "Halloween"), ("looney", "Looney Tunes"), ("rm", "Rick and Morty"), ("pb", "Queen"),
         ("cgc", "Medieval Madness"), ("jjp", "Guns N' Roses"))


def posts(folder, name, title):
    with open(os.path.join(folder, name + ".jsonl"), encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    return rows, [(r["t"], dict(r["post"], game=title)) for r in rows if "post" in r and r["post"].get("event")]


def send(port, host, doc):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=("127.0.0.%d" % host, 0))
    c.request("POST", "/scores", json.dumps(doc), {"Content-Type": "application/json", "Host": "127.0.0.1:%d" % port})
    assert c.getresponse().status in (200, 204)
    c.close()


def in_mode(live):
    """The last score sent while the first mode ran: how many posts that is."""
    begin = next(i for i, (_t, d) in enumerate(live) if d["event"] == "mode_start")
    return next(i for i, (_t, d) in enumerate(live) if i > begin and d["event"] == "mode_end")


def main():
    repo, folder, out = map(os.path.abspath, sys.argv[1:4])
    scratch = tempfile.mkdtemp(prefix="PAD-2633-shot-")
    from playwright.sync_api import sync_playwright
    proc, url, api = base.serve(repo, scratch)
    try:
        with sync_playwright() as p:
            api("network.live_do", "turn", True)
            end = time.time() + 30
            while not (webui_shot.state(url)["network"].get("live") or {}).get("tv"):
                assert time.time() < end, "no link"
                time.sleep(0.3)
            port = int(re.search(r":(\d+)/", webui_shot.state(url)["network"]["live"]["tv"]).group(1))
            page = base.screen(p, "http://127.0.0.1:%d/tv" % port, 1920, 1080)

            def shot(name):
                page.wait_for_timeout(2500)
                page.screenshot(path=os.path.join(out, name))
            rows, live = posts(folder, "h78before", "Halloween")
            over = next(r["t"] for r in rows if "GOLD RUSH: ended" in str(r.get("game")))
            for t, d in live:
                if t < over:
                    send(port, 2, d)
            shot("before_tv.png")
            _rows, live = posts(folder, "h78", "Halloween")
            for _t, d in live[:in_mode(live)]:
                send(port, 2, dict(d, game_number=77))
            shot("after_tv.png")
            begin = next(t for t, d in live if d["event"] == "mode_start") - 2
            for _t, d in [x for x in live if x[0] < begin]:
                send(port, 2, dict(d, game_number=78))
            page.wait_for_timeout(1500)
            todo = [(t - begin, d) for t, d in live if t >= begin]
            done = next(at for at, d in todo if d["event"] == "mode_end") + 2.5

            def act(ms):
                while todo and ms / 1000 >= todo[0][0]:
                    send(port, 2, dict(todo.pop(0)[1], game_number=78))
            base.film(page, done * 1000, act, os.path.join(out, "after_tv-motion.gif"), 0.42)
            for host, (name, title) in enumerate(GAMES, 2):
                _rows, live = posts(folder, name, title)
                for _t, d in live[:in_mode(live)]:
                    send(port, host, dict(d, game_number=79))
            shot("after_tv-makers.png")
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
