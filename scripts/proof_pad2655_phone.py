"""PAD-2655 emulator proof, the phone: the requests the phone page sends to save names and set each one's handicap.

    python3 scripts/proof_pad2655_phone.py <port> Ann:2 Bob:-2       (no names: cleared)"""
import json
import sys
import urllib.request


def ask(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%s%s" % (sys.argv[1], path), json.dumps(body).encode() if body else None,
                                 {"X-PAD-Key": "proof" + "z" * 20, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=10))


want = dict((n, int(lv)) for n, lv in (a.split(":") for a in sys.argv[2:]))
print(ask("/p/names", {"names": list(want)}))
for one in ask("/p/players")["players"]:
    if one["name"] in want:
        print(one["name"], ask("/p/player", {"id": one["id"], "level": want[one["name"]]}))
