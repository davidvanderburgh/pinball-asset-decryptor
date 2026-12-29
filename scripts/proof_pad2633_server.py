"""PAD-2633 emulator proof, the app's side: proof_pad2555_server.py (the real phone page's server; a chat vote starts the
modes) with the TV and stream pages on as well.  Same arguments.

What the TV page shows is asked for as the page asks (GET /live/state?after=N), and every change goes into server.jsonl on
the same clock as the posts ("page").  GLOG names the game's own log: each of its lines about a mode or a ball is noted as
it appears ("game"), so the two can be compared; "asked" is what the machine tells the chat, its score with it.

    python3 scripts/proof_pad2633_server.py --table <server.jsonl>     how late the page was for each start and end"""
import http.client
import json
import os
import re
import runpy
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
TOLD = re.compile(r"mode|ball|game|STARTED|ended|end:", re.I)


def table(path):
    rows = [json.loads(ln) for ln in open(path, encoding="utf-8")]
    posts = [r for r in rows if "post" in r]
    pages = [(r["t"], (r["page"]["machines"] or [{}])[0]) for r in rows if "page" in r]
    print("live posts:", " ".join("%s=%d" % (e, sum(p["post"].get("event") == e for p in posts)) for e in (
        "game_start", "ball_start", "score", "mode_start", "mode_end", "ball_end", "player_change", "game_end")))
    for p in posts:
        doc = p["post"]
        if doc.get("event") in ("mode_start", "mode_end"):
            on = doc["event"] == "mode_start"
            hit = next((t for t, m in pages if t >= p["t"] - 0.01 and (doc["mode"] in m.get("modes", [])) == on), None)
            said = [r for r in rows if "game" in r and abs(r["t"] - p["t"]) < 1.5 and doc["mode"].lower() in r["game"].lower()]
            print("%s %s: posted %.3f, page %s after the post%s" % (
                doc["event"], doc["mode"], p["t"], "NEVER" if hit is None else "%.0f ms" % ((hit - p["t"]) * 1000),
                ", game's log %+.0f ms: %s" % ((p["t"] - said[0]["t"]) * 1000, said[0]["game"][:90]) if said else ""))
    # what the machine itself says its score is, against what the page shows a second later
    late, worst, n = [], 0.0, 0
    for r in rows:
        a = r.get("asked") or {}
        if not isinstance(a.get("score"), int):
            continue
        after = [m for t, m in pages if t <= r["t"] + 1.0 and m.get("playing")]
        if not after or not after[-1].get("scores") or not after[-1].get("player"):
            continue
        n += 1
        got = int(after[-1]["scores"][after[-1]["player"] - 1])
        if got < a["score"]:
            late.append((round(r["t"], 1), a["score"], got))
    print("score asked %d times, still behind on the page a second later: %d %s" % (n, len(late), late[:6]))


if len(sys.argv) == 3 and sys.argv[1] == "--table":
    table(sys.argv[2])
    sys.exit()

from pinball_decryptor.core import live_pages, phone_page  # noqa: E402
from pinball_decryptor.webui import live_host  # noqa: E402

PORT, OUT = int(sys.argv[1]), sys.argv[2]
os.makedirs(OUT, exist_ok=True)
lock = threading.Lock()


def note(**what):
    with lock, open(os.path.join(OUT, "server.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=round(time.time(), 3), **what), ensure_ascii=False) + "\n")


class Pages:                                                 # live_host.LiveHost as far as the pages ask it
    records = live_pages.Records()
    shown = live_host.LiveHost.shown


def start(server, _start=phone_page.PhoneServer.start):
    hub = type(server.hub)
    posted = hub.score_posted
    hub.live_on = lambda self: True
    hub.live_state = lambda self, machines: Pages.shown(Pages, machines)
    hub.live_text = lambda self: {"lang": "en", "words": dict(phone_page.LIVE_TEXT)}

    def heard(self, address, doc):
        posted(self, address, doc)
        Pages.records.heard(address, doc)
    hub.score_posted = heard
    up = _start(server)
    threading.Thread(target=look, daemon=True).start()
    threading.Thread(target=follow, daemon=True).start()
    return up


def look():
    after = -1
    while True:
        try:
            c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
            c.request("GET", "/live/state?after=%d" % after, headers={"Host": "127.0.0.1:%d" % PORT})
            r = c.getresponse()
            body = r.read()
            if r.status == 200:
                doc = json.loads(body)
                if doc["rev"] != after:
                    note(page=dict(rev=doc["rev"], machines=doc["machines"]))
                after = doc["rev"]
            else:
                note(page_answer=r.status)
                time.sleep(1)
        except (OSError, ValueError, http.client.HTTPException) as e:
            note(page_error=str(e))
            time.sleep(0.5)


def follow():
    path, f = os.environ.get("GLOG", ""), None
    while path:
        try:
            if f is None:
                f = open(path, errors="replace")
            line = f.readline()
            if line:
                if TOLD.search(line):
                    note(game=line.strip()[:200])
            else:
                if os.path.getsize(path) < f.tell():
                    f = None
                time.sleep(0.01)
        except OSError:
            f = None
            time.sleep(0.2)


phone_page.PhoneServer.start = start
runpy.run_path(os.path.join(HERE, "proof_pad2555_server.py"), run_name="__main__")
