"""PAD-2555 emulator proof, the app's side: the real phone page's server, the real votes and the real chat reader, which
reads a stand-in for Twitch's chat server on this PC. Nothing goes to Twitch.

    python3 scripts/proof_pad2555_server.py <port> <out dir> <rounds.json>

<rounds.json>: ``[{"on": ["award points", ...], "for": "KAIJU RUSH", "votes": 5, "against": 2}, ...]``: which choices are
ticked for the 1st, 2nd... vote, the one most of the chat types, and "tie" / "votes": 0. The last one stays.
<out dir> gets server.jsonl. A number in <out dir>/speed slows the votes' clock with the game's (a film)."""
import json
import os
import socket
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pinball_decryptor.core import champion_photos, phone_page, twitch_votes  # noqa: E402

PORT, OUT = int(sys.argv[1]), sys.argv[2]
ROUNDS = json.load(open(sys.argv[3], encoding="utf-8"))
KEY = "proof" + "z" * 20
lock = threading.Lock()
os.makedirs(OUT, exist_ok=True)


def log(**what):
    with lock, open(os.path.join(OUT, "server.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=round(time.time(), 3), **what), ensure_ascii=False) + "\n")


class Clock:
    """Seconds of the game: the job writes the emulator's speed to <out dir>/speed."""

    def __init__(self):
        self.now, self.was, self.lock = 0.0, time.monotonic(), threading.Lock()

    def speed(self):
        try:
            return float(open(os.path.join(OUT, "speed")).read())
        except (OSError, ValueError):
            return 1.0

    def __call__(self):
        with self.lock:
            t = time.monotonic()
            self.now, self.was = self.now + (t - self.was) * self.speed(), t
            return self.now


class ChatServer(threading.Thread):
    """Twitch's chat server as far as a reader sees it: the lines are the ones the real one sent."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port, self.there = self.sock.getsockname()[1], None

    def run(self):
        while True:
            c, _ = self.sock.accept()
            got = b""
            while b"JOIN #" not in got or not got.endswith(b"\r\n"):
                got += c.recv(4096)
            channel = got.split(b"JOIN #")[1].split(b"\r\n")[0].decode()
            c.sendall((":tmi.twitch.tv 001 justinfan1 :Welcome, GLHF!\r\n@emote-only=0;room-id=1;slow=0 "
                       ":tmi.twitch.tv ROOMSTATE #%s\r\n" % channel).encode())
            self.there, self.channel = c, channel

    def type(self, who, text):
        self.there.sendall(("@badge-info=;display-name=Viewer%d;user-id=%d;user-type= :viewer%d!viewer%d@viewer%d.tmi."
                            "twitch.tv PRIVMSG #%s :%s\r\n" % (who, who, who, who, who, self.channel, text)).encode())


clock, chat_server = Clock(), ChatServer()
number = [0]


def plan():
    return ROUNDS[min(number[0], len(ROUNDS) - 1)]


def settings():
    on = set(plan()["on"])
    return {"seconds": plan().get("seconds", 12), "gap": 5, "choices": plan().get("choices", 3), "auto": True, "open": True,
            "ticks": {twitch_votes.key_of(do, name): do in on or name in on for do, name in rounds.can}}


def typing(names, p):
    """The chat of one vote, spread over its first two thirds."""
    lines = []
    if p.get("tie"):
        lines = [(i, str(i % 2 + 1)) for i in range(4)]
    elif p.get("votes", 5):
        best = names.index(p["for"]) + 1 if p.get("for") in names else 1
        other = best % len(names) + 1
        lines = [(1, str(other)), (1, str(best)), (2, "!vote %d" % best), (50, "nice shot!"), (3, str(other)), (51, "2 balls??")]
        lines += [(10 + i, str(best)) for i in range(p.get("votes", 5) - 2)]        # viewer 1 changed their mind
        lines += [(30 + i, str(other)) for i in range(p.get("against", 2) - 1)] + [(2, str(best)), (52, "9")]
    begun = clock()
    for i, (who, text) in enumerate(lines):
        while clock() < begun + 1 + i * 7.0 / len(lines):
            time.sleep(0.05)
        chat_server.type(who, text)
        log(typed=[who, text])


def said(what, **facts):
    log(said=what, round=number[0], **facts)
    if what == "open":
        threading.Thread(target=typing, args=(facts["names"], plan()), daemon=True).start()
    elif what in ("done", "none"):
        number[0] += 1


rounds = twitch_votes.Rounds(settings, said, clock=clock)


class Hub:
    def key(self):
        return KEY

    def watch(self):
        pass

    unwatch = ticked = watch

    def page_text(self):
        return {"lang": "en", "words": {}}

    def phone_on(self):
        return True

    def alerts_on(self):
        return False

    league_on = alerts_on

    def score_posted(self, address, doc):
        log(post=doc)

    def names_for(self, address, game, plain=False, levels=False):
        return None

    def voice(self, rev, player):
        return None

    def champions(self, address, game, mode):
        return champion_photos.NOTHING

    def chat_on(self):
        return not os.path.exists(os.path.join(OUT, "chat_off"))

    def chat_asked(self, address, doc):
        out = rounds.machine(address, doc)
        log(asked=doc, answer=out)
        return out

    def state(self):
        return {"title": "", "buttons": [], "note": "", "scores": None, "parts": {}, "names": {}}


chat_server.start()
twitch_votes.Chat("somechannel", rounds.vote, lambda s: log(chat=s), server=("127.0.0.1", chat_server.port), tls=False).start()
phone_page.PhoneServer.handle_error = lambda *a: traceback.print_exc()          # say it in server.out
HOME = os.environ.get("PAD_PROOF_HOME")                 # this PC's address, when the game cannot use 127.0.0.1
server = phone_page.PhoneServer(Hub(), port=PORT, bind="0.0.0.0" if HOME else "127.0.0.1", home=phone_page._Home(
    lambda: phone_page.home_networks({}, [HOME])) if HOME else None).start()
print("up", flush=True)
while True:
    time.sleep(60)
