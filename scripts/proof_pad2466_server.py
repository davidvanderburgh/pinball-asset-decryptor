"""PAD-2466 emulator proof, the app's side and the phone's: the real phone page's server with the real photo store.

    python3 scripts/proof_pad2466_server.py <port> <out dir> [--seed "<title>" INITIALS SCORE] [--by-hand]

A high score a machine posts becomes an offer; a few seconds later a drawn picture (no real person) is sent for it over
http as a phone sends its photo, with the initials "PAD" where the page asks for them. --seed keeps one photo from the
start, --by-hand sends none itself (a real browser does). <out dir> gets server.jsonl: every post, list, picture handed
out and photo. Touch <out dir>/remove to remove every photo, as Remove in the app does (it becomes <out dir>/removed)."""
import json
import os
import sys
import threading
import time
import traceback
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
from pinball_decryptor.core import champion_photos, phone_page  # noqa: E402
from shot_pad2466 import drawing  # noqa: E402

args = sys.argv[1:]
PORT, OUT, KEY = int(args[0]), args[1], "proof" + "z" * 20
lock = threading.Lock()


def log(**what):
    with lock, open(os.path.join(OUT, "server.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=round(time.time(), 3), **what), ensure_ascii=False) + "\n")


class Hub:
    def __init__(self):
        self.photos = champion_photos.Store(os.path.join(OUT, "photos"))
        self.offers = champion_photos.Offers(self.photos)

    def key(self):
        return KEY

    def watch(self):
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

    def names_for(self, address, game, plain=False, levels=False):
        return None

    def voice(self, rev, player):
        return b""

    def score_posted(self, address, doc):
        made = self.offers.heard(address, doc)
        log(post=doc, offer=made)

    def champions(self, address, game, mode):
        self.offers.asked(address, mode)
        told = self.photos.listing(game)
        log(list=game, mode=mode, photos=len(self.photos.of(game)))
        return told

    def champion_picture(self, one, w, h, kind):
        got = self.photos.picture(one, w, h, kind)
        log(picture=one, size=[w, h], kind=kind, bytes=len(got or b""))
        return got

    def photo_taken(self, offer, data, initials):
        entry, why = self.offers.take(offer, data, initials)
        log(photo=entry and {k: entry[k] for k in ("id", "game", "initials", "score")}, why=why)
        return why or ""

    def photo_skipped(self, offer):
        self.offers.drop(offer)

    def state(self):
        game = server.board.view("")
        return {"title": (game or {}).get("game") or "Pinball machine", "buttons": [], "note": "", "scores": game,
                "parts": {"scores": True, "screen": False, "buttons": False}, "names": {"names": [], "note": ""},
                "offers": [{"id": o["id"], "initials": o["initials"], "name": o["name"], "player": o["player"],
                            "score": str(o["score"]), "game": o["game"]} for o in self.offers.waiting()]}


os.makedirs(OUT, exist_ok=True)
face = os.path.join(OUT, "face.jpg")
drawing(face, (1200, 1600))
hub = Hub()
if "--seed" in args:
    i = args.index("--seed")
    hub.photos.add(open(face, "rb").read(), args[i + 1], args[i + 2], int(args[i + 3]))
phone_page.PhoneServer.handle_error = lambda *a: traceback.print_exc()          # say it in server.out
server = phone_page.PhoneServer(hub, port=PORT, bind="127.0.0.1").start()
print("up", flush=True)
while True:
    time.sleep(1)
    if os.path.exists(os.path.join(OUT, "remove")):
        for e in hub.photos.all():
            hub.photos.remove(e["id"])
        os.replace(os.path.join(OUT, "remove"), os.path.join(OUT, "removed"))
        log(removed="all")
    for o in [] if "--by-hand" in args else hub.offers.waiting():
        time.sleep(3)
        req = urllib.request.Request(
            "http://127.0.0.1:%d/p/photo" % PORT, open(face, "rb").read(),
            {"Content-Type": "image/jpeg", "X-PAD-Key": KEY, phone_page.OFFER_HEADER: o["id"],
             phone_page.INITIALS_HEADER: "" if o["initials"] else "PAD"})
        print(urllib.request.urlopen(req, timeout=20).read(), flush=True)
