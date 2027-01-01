"""PAD-2655 emulator proof, the app's side: the real phone page's server, names book and Players list, for a rig.

    python3 scripts/proof_pad2655_server.py <port> <out dir>

<out dir> gets server.jsonl: each post with its answer. The key in the phone's link is "proof" and 20 z's."""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import phone_page, player_names, players  # noqa: E402

PORT, OUT = int(sys.argv[1]), sys.argv[2]
lock = threading.Lock()


def log(**what):
    with lock, open(os.path.join(OUT, "server.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=round(time.time(), 3), **what)) + "\n")


class Hub:
    def __init__(self):
        self.book = player_names.Book(speak=lambda names: {n: b"" for n in names})
        self.players = players.Players(os.path.join(OUT, "players.json"))

    key = lambda self: "proof" + "z" * 20                   # noqa: E731
    watch = unwatch = ticked = lambda self: None            # noqa: E731
    phone_on = lambda self: True                            # noqa: E731
    alerts_on = league_on = live_on = chat_on = lambda self: False      # noqa: E731
    page_text = lambda self: {"lang": "en", "words": {}}    # noqa: E731
    champions = lambda self, *a: None                       # noqa: E731

    def score_posted(self, address, doc):
        log(post=doc)

    def names_for(self, address, game, plain=False, levels=False):
        names = self.book.typed
        got = self.book.answer(names, plain, self.players.levels(names) if levels else ()) if names else None
        log(answer=got, levels=levels)
        return got

    def type_names(self, names):
        names = self.book.type(names)
        self.players.keep(names)
        return names

    def players_list(self):
        return {"rev": 1, "players": self.players.all()}

    def change_player(self, one, what, value=None):
        return "" if what == "level" and self.players.set_level(one, value) else "no"

    def voice(self, rev, player):
        return self.book.wav(rev, player)

    def state(self):
        return {}


os.makedirs(OUT, exist_ok=True)
HOME = os.environ.get("PAD_PROOF_HOME")                 # this PC's address, when the game cannot use 127.0.0.1
server = phone_page.PhoneServer(Hub(), port=PORT, bind="0.0.0.0" if HOME else "127.0.0.1", home=phone_page._Home(
    lambda: phone_page.home_networks({}, [HOME])) if HOME else None).start()
print("up", flush=True)
while True:
    time.sleep(60)
