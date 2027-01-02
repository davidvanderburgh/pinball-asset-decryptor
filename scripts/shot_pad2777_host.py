"""The app's server for scripts/shot_pad2777.py: the real app and phone page on this computer only, with two machines
whose settings are kept here instead of on a machine."""
import json
import os
import sys
import time

SPEC = json.loads(os.environ["PAD2467"])
sys.path.insert(0, SPEC["repo"])
from pinball_decryptor.core import house_rules, machine_backups, machine_care, machine_scan, phone_firewall  # noqa: E402
from pinball_decryptor.webui import host, phone_host, rules_host  # noqa: E402

phone_host.PhoneHost.port, phone_host.PhoneHost.bind = 0, "127.0.0.1"
machine_scan.local_addresses = lambda: ["192.168.1.20"]
phone_firewall.check = lambda *a: ("", False)
LIMITS = {"balls": (1, 10), "extra_balls": (0, 10), "ball_save": (0, 15), "tilt_warnings": (0, 3), "volume": (0, 64),
          "free_play": (0, 1), "competition": (0, 1)}
KEPT = {a: dict(balls=3, extra_balls=5, ball_save=8, tilt_warnings=2, volume=20, free_play=1, competition=0)
        for a in ("192.0.2.71", "192.0.2.41")}


class Machine:
    def __init__(self, address):
        self.address = address

    def pause_game(self):
        time.sleep(2)

    def resume_game(self):
        pass

    close = resume_game


class Plugin:
    class Rules:
        def __init__(self, machine, _game):
            self.at, self.title = dict(KEPT[machine.address]), "game"

        def get(self, k):
            return self.at[k]

        def limits(self, k):
            return LIMITS[k]

        def fit(self, k, v):
            return max(LIMITS[k][0], min(LIMITS[k][1], v))

        def put(self, k, v):
            self.at[k] = self.fit(k, v)
            return self.at[k]

        def scores(self):
            return b""

        def write(self, machine):
            KEPT[machine.address] = self.at

    @staticmethod
    def pin(_machine):
        return "2468"


house_rules._plugin = lambda _machine: Plugin
machine_care.game_on = lambda _machine: "game"
machine_care.playing_now = lambda _machine: False
machine_backups._who = lambda machine: ("m", machine.address)
machine_backups.take = lambda *a, **k: None
rules_host.RulesHost._connect = lambda _self, address: Machine(address)

if __name__ == "__main__":
    sys.exit(host.main(sys.argv[1:]))
