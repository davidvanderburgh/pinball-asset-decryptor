"""The app's server for scripts/shot_pad2555.py: the real server on this computer only, a stand-in for Twitch's chat with
made-up viewers, and a stand-in for the machine. Nothing here reaches Twitch."""
import json
import os
import random
import socket
import sys
import threading
import time

SPEC = json.loads(os.environ["PAD2555"])
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.core import machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, phone_host  # noqa: E402

SPEED = SPEC.get("speed", 5)                                # the votes' clock, so a picture does not take minutes
phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)
CAN = [["mode 0", "KAIJU RUSH"], ["mode 1", "STORM SURGE"], ["stock rule 12", "BATTLE VS EBIRAH"],
       ["stock wizard 1", "MONSTER ZERO"], ["award points", ""], ["award save", ""], ["award ball", ""],
       ["award extra", ""], ["handicap points", ""], ["handicap flippers", ""], ["handicap lights", ""]]


class StandIn:
    def __init__(self, host_of_votes):
        self.host, self.there, self.typed = host_of_votes, None, 0
        self.sock = socket.create_server(("127.0.0.1", 0))
        for f in (self.chat, self.machine):
            threading.Thread(target=f, daemon=True).start()

    def chat(self):
        while True:
            c, _ = self.sock.accept()
            for raw in c.makefile("rb"):
                if raw.startswith(b"JOIN #"):
                    c.sendall(b":tmi.twitch.tv 001 x :Welcome, GLHF!\r\n@room-id=1 :tmi.twitch.tv ROOMSTATE "
                              + raw[5:].strip() + b"\r\n")
                    self.there = c

    def type(self, text):
        self.typed += 1
        self.there.sendall(("@user-id=%d :v!v@v.tmi.twitch.tv PRIVMSG #chan :%s\r\n" % (self.typed, text)).encode())

    def machine(self):
        rng, want, done = random.Random(5), True, None
        script, now = [list(one) for one in SPEC.get("votes") or []], None      # a script: [[seconds into the vote, choice]] a vote
        while True:
            time.sleep(0.2)
            if not self.host.on or self.there is None:
                continue
            doc = {"game": SPEC.get("game") or "godzilla_le-1.17", "player": 1, "ball": 1, "in_play": 1, "busy": 0}
            if want:
                doc["can"] = SPEC.get("can") or CAN
            if done:
                doc["done"] = done
            out = self.host.asked("192.168.1.50", doc) or {}
            want, done = out.get("want"), {"id": out["id"], "ok": 1, "why": ""} if out.get("do") else None
            if SPEC.get("votes"):
                if out.get("state") == "open":
                    if now is None or now[0] != out["id"]:
                        now = out["id"], time.monotonic(), script.pop(0) if script else []
                    while now[2] and time.monotonic() - now[1] >= now[2][0][0]:
                        self.type(str(now[2].pop(0)[1]))
            elif out.get("state") == "open" and out["left"] > 8:
                self.type(rng.choice("1122223 ") + rng.choice(["", " !!", " please"]))


try:
    from pinball_decryptor.core import twitch_votes
    from pinball_decryptor.webui import twitch_host
except ImportError:                                         # the app before the ticket
    pass
else:
    real_rounds, real_init = twitch_votes.Rounds, twitch_host.TwitchHost.__init__
    twitch_votes.Rounds = lambda settings, said: real_rounds(settings, said, lambda: time.monotonic() * SPEED,
                                                             random.Random(SPEC["seed"]) if "seed" in SPEC else random)
    twitch_host.TwitchHost.tls = False

    def init(self, *a):
        real_init(self, *a)
        self.server = StandIn(self).sock.getsockname()
    twitch_host.TwitchHost.__init__ = init

if __name__ == "__main__":
    sys.exit(host.main(sys.argv[1:]))
