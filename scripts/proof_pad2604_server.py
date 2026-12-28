"""PAD-2604 rig proof: the real mode board server, on the emulated machine's date.

    python3 scripts/proof_pad2604_server.py <dir of proof_pad2604_stage.py> <port> <clock_offset file> <state file>

The rig's clock_offset file moves the game's clock; the server reads the same one. As the other machine of the board,
Mick's Basement Arcade posts one small run in the first week."""
import http.server
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor import mode_board_server as S  # noqa: E402
from pinball_decryptor.core import weekly as W  # noqa: E402

folder, port, offset, state = sys.argv[1:5]


def clock():
    try:
        with open(offset) as f:
            return time.time() + int(f.read().strip() or 0)
    except (OSError, ValueError):
        return time.time()


boards = S.Boards([os.path.join(folder, "board.json")], state, clock)
with open(os.path.join(folder, "invites.json"), encoding="utf-8") as f:
    inv = json.load(f)["Mick's Basement Arcade"]
m = inv["weekly"]["modes"][0]
if W.week_at(clock()) == inv["weekly"]["from"]:
    body = json.dumps({"source": S.SOURCE, "v": 1, "board": inv["id"], "machine": inv["machine"], "rules": m["rules"][0],
                       "week": inv["weekly"]["from"], "mode": m["mode"], "game": "Basement", "port": "g 1", "game_number": 1,
                       "game_type": "standard", "time": int(clock()), "run": "00112233aabbccdd", "scores": [120001],
                       "results": [{"player": 1, "points": 120000, "won": False, "seconds": 20}]}).encode()
    print("basement:", boards.take(body, S.sign(inv["key"], body)), flush=True)
http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), S.make_handler(boards, lambda n: print("news:", n, flush=True))).serve_forever()
