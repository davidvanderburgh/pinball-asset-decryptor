"""PAD-2750 emulator proof, the app's side: takes a machine's posts, answers with two players' names as the phone page does,
and gives every post to the app's own trophies.

    proof_pad2750_server.py <port> <out dir>          <out>/posts.jsonl, <out>/awards.txt
    proof_pad2750_server.py --check <out dir>         what the run showed; exit 1 when a mode's run is missing or wrong"""
import http.server
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import trophies  # noqa: E402

NAMES = ["Ann", "Bob"]


def book(folder):
    t = trophies.Trophies(os.path.join(folder, "trophies.json"), os.path.join(folder, "trophies"), list, time.time)
    if not t.view():
        for name, rule in (("Win WON", {"kind": "mode", "mode": "WON"}), ("Win LOST", {"kind": "mode", "mode": "LOST"}),
                           ("Play LOST", {"kind": "mode", "mode": "LOST", "won": False}),
                           ("1000 in a run of LOST", {"kind": "board", "mode": "LOST", "points": 1000})):
            assert t.put("", name, rule)[0]
    return t


def check(folder):
    rows = [json.loads(ln) for ln in open(os.path.join(folder, "posts.jsonl"), encoding="utf-8")]
    docs, bad, on, runs = [d for _t, d in rows], [], {}, []
    for d in docs:
        e, m = d.get("event"), d.get("mode")
        if e == "mode_start":
            on[m] = d["player"]
        elif e == "mode_result":
            runs.append((m, d["player"], d["won"], d["points"]))
            if on.get(m) != d["player"]:
                bad.append("%s's run began with player %s and was told as player %s's" % (m, on.get(m), d["player"]))
            on[m] = "told"
        elif e == "mode_end":
            if on.pop(m, None) != "told":
                bad.append("a mode_end of %s with no mode_result before it" % m)
    for r in runs:
        print("run: %-5s player %s  %s  %s points" % (r[0], r[1], "won " if r[2] else "lost", r[3]))
    if any(won != (m == "WON") for m, _p, won, _n in runs):
        bad.append("won and lost are mixed up")
    for m in ("WON", "LOST"):
        if {p for mm, p, _w, _n in runs if mm == m} != {1, 2}:
            bad.append("%s was not told for both players" % m)
    got = open(os.path.join(folder, "awards.txt"), encoding="utf-8").read().split("\n") if os.path.exists(os.path.join(folder, "awards.txt")) else []
    print("\n".join("trophy: " + g for g in got if g))
    if sum(g.startswith("Win WON -> ") for g in got) != 2 or any(g.startswith("Win LOST") for g in got):
        bad.append("the trophies are not one Win WON each")
    print("\n".join("BAD: " + b for b in bad) or "GOOD: %d runs, each told once, before its end, as its own player's" % len(runs))
    return bool(bad)


def serve(port, folder):
    os.makedirs(folder, exist_ok=True)
    t = book(folder)

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            answer = json.dumps({"rev": 1, "names": NAMES}).encode()
            try:
                self.keep(json.loads(body))                 # kept first: a sender may close as soon as it reads the 200
            except ValueError:
                pass
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def keep(self, doc):
            with open(os.path.join(folder, "posts.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps([time.time(), doc]) + "\n")
            names = {v["id"]: v["name"] for v in t.view()}
            for a in t.heard(self.client_address[0], doc, NAMES):
                with open(os.path.join(folder, "awards.txt"), "a", encoding="utf-8") as f:
                    f.write("%s -> %s\n" % (names[a["trophy"]], a["name"]))

        def log_message(self, *a):
            pass
    http.server.HTTPServer(("0.0.0.0", int(port)), H).serve_forever()


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        sys.exit(check(sys.argv[2]))
    serve(sys.argv[1], sys.argv[2])
