"""PAD-2467 emulator proof, the app's side: the real phone page's server, names book and voice answers, for a rig.

    python3 scripts/proof_pad2467_server.py <port> <voices dir> <out dir> [name ...]

<voices dir>: <name>.wav, made beforehand with player_names.speak on the PC (the voice is Windows' own). <out dir> gets
server.jsonl: each post with its answer, each voice handed out. The key in the phone's link is "proof" and 20 z's.
Names given are typed at once, for a rig with no phone page beside it."""
import json
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import phone_page, player_names  # noqa: E402

PORT, VOICES, OUT = int(sys.argv[1]), sys.argv[2], sys.argv[3]
KEY = "proof" + "z" * 20
lock = threading.Lock()


def log(**what):
    with lock, open(os.path.join(OUT, "server.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=round(time.time(), 3), **what), ensure_ascii=False) + "\n")


def made(names):
    out = {}
    for n in names:
        path = os.path.join(VOICES, n + ".wav")
        out[n] = open(path, "rb").read() if os.path.isfile(path) else b""
    return out


class Hub:
    def __init__(self):
        self.book = player_names.Book(speak=made)

    def key(self):
        return KEY

    def watch(self):                    # the screen's viewers: none here
        pass

    unwatch = ticked = watch

    def page_text(self):
        return {"lang": "en", "words": {t: t for t in phone_page.PAGE_TEXT}}

    def phone_on(self):
        return True

    def alerts_on(self):
        return False

    def league_on(self):
        return False

    def score_posted(self, address, doc):
        log(post=doc)

    def names_for(self, address, game, plain=False, levels=False):
        got = self.book.answer(self.book.typed, plain) if self.book.typed else None
        log(answer=got, plain=plain)
        return got

    def type_names(self, names):
        kept = self.book.type(names)
        log(typed=kept)
        open(os.path.join(OUT, "typed"), "w").close()
        return kept

    def voice(self, rev, player):
        wav = self.book.wav(rev, player)
        log(voice=[rev, player, len(wav or b"")])
        return wav

    def state(self):
        game = server.board.view("")
        takes = bool(game and game.pop("takes", False))
        if game:
            game.pop("source", None)
            if game["playing"]:
                game["names"] = self.book.typed
        return {"title": (game or {}).get("game") or "Pinball machine", "buttons": [], "note": "", "scores": game,
                "parts": {"scores": True, "screen": False, "buttons": False},
                "names": {"names": self.book.typed, "note": "" if takes or not game else "not taken"}}


os.makedirs(OUT, exist_ok=True)
hub = Hub()
if sys.argv[4:]:
    hub.type_names(sys.argv[4:])
phone_page.PhoneServer.handle_error = lambda *a: traceback.print_exc()          # say it in server.out
server = phone_page.PhoneServer(hub, port=PORT, bind="127.0.0.1").start()
print("up", flush=True)
while True:
    time.sleep(60)
