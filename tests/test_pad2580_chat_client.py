"""PAD-2580: the vote's client the C runtimes share (tools/jjp_emu/pad_chat.h: Jersey Jack, Pinball Brothers, Chicago
Gaming), against the app's real server and its real count of the votes. Drawing it and each game's own way of doing what
won are proven on the emulator."""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import phone_page, registry, twitch_votes as TV
from tests import test_pad2101_jjp_score_feed as J
from tests import test_pad2555_chat_runtime as C
from tests import test_spike2_mode_roster as R

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLIENT = ROOT / "tools" / "jjp_emu" / "pad_chat.h"
NAMES = ROOT / "tools" / "jjp_emu" / "pad_names.h"
FAST = 5.0                                      # the app's clock runs this many times as fast as the machine's


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    if not sys.platform.startswith("linux") or not shutil.which("gcc"):
        pytest.skip("the harness builds with gcc on Linux")
    out = str(tmp_path_factory.mktemp("h") / "jjp_feed_harness")
    subprocess.run(["gcc", "-O1", "-g", "-fsanitize=address,undefined", "-o", out, J.HARNESS, "-lpthread"], check=True)
    return out


class Hub:
    """The app's side: its own Rounds, and a chat that always types the number of *pick*."""

    def __init__(self, pick, stop_at=""):
        self.pick, self.on, self.docs, self.voters, self.stop_at = pick, True, [], 0, stop_at
        self.stopped = threading.Event()
        self.rounds = TV.Rounds(lambda: {"seconds": 15, "gap": 600, "choices": 4, "ticks": {}, "auto": True, "open": True},
                                clock=lambda: time.monotonic() * FAST)

    def __getattr__(self, name):
        return lambda *a, **k: None

    def key(self):
        return "k" * 25

    def chat_on(self):
        return self.on

    def chat_asked(self, address, doc):
        self.docs.append(doc)
        out = self.rounds.machine(address, doc)
        if out and out["state"] == "open":
            for i, (name, _n) in enumerate(out["opts"]):
                if name == self.pick:
                    self.voters += 1
                    self.rounds.vote("viewer%d" % self.voters, i + 1)
            if self.stop_at == "open":
                self.stopped.set()
        return out


def play(exe, tmp_path, pick, script, stop_at=""):
    hub = Hub(pick, stop_at)
    server = phone_page.PhoneServer(hub, port=0, bind="127.0.0.1").start()
    if stop_at:
        threading.Thread(target=lambda: hub.stopped.wait(30) and server.close(), daemon=True).start()
    d = tmp_path / "modes"
    d.mkdir()
    (d / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\ntitle Test 1.0\nport g 1\nlive\n" % server.port)
    (tmp_path / "s.txt").write_text(script)
    try:
        p = subprocess.run([exe, str(d), str(tmp_path / "s.txt")], capture_output=True, text=True, timeout=90)
    finally:
        server.close()
    assert p.returncode == 0, p.stderr
    return hub, p.stdout.splitlines(), p.stderr


GAME = "chat\nstart\nball 1\nscore 1 500000\nscorehook\nsleep %d\nattract\nsleep 1500\n"


def test_a_vote_from_the_first_ask_to_the_word_that_it_was_done(exe, tmp_path):
    hub, out, log = play(exe, tmp_path, "GOLD RUSH", GAME % 12000)
    assert out[0] == "ON 1" and "the app has votes on" in log
    assert ["mode 0", "GOLD RUSH"] in next(d["can"] for d in hub.docs if "can" in d)
    assert "SHOWS open 3" in out and "SHOWS won 3" in out
    assert out.count("DID mode 0") == 1                             # too early at first, tried again, and done once
    done = [d["done"] for d in hub.docs if "done" in d]
    assert done and done[0]["ok"] == 1 and "vote %d is open" % done[0]["id"] in log
    assert hub.docs[-1].get("over") == 1                            # the game's end is told, and then it is quiet
    assert all(json.loads(json.dumps(d))["game"] == "Test 1.0" for d in hub.docs)


def test_the_lights_come_back_when_the_game_ends(exe, tmp_path):
    _hub, out, _log = play(exe, tmp_path, "LIGHTS OUT", GAME % 9000)
    assert [x for x in out if x.startswith("DARK")] == ["DARK 1", "DARK 0"]


def test_an_app_that_goes_away_in_a_vote_stops_nothing(exe, tmp_path):
    _hub, out, log = play(exe, tmp_path, "GOLD RUSH", GAME % 9000, stop_at="open")
    assert "SHOWS open 3" in out and "the app is not there" in log and not [x for x in out if x.startswith("DID")]


def test_votes_that_are_off_are_never_asked_for(exe, tmp_path, monkeypatch):
    monkeypatch.setattr(Hub, "chat_on", lambda self: False)
    hub, out, log = play(exe, tmp_path, "GOLD RUSH", GAME % 2500)
    assert out == ["ON 1"] and not hub.docs


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """The reader itself, on what the app really says and on damaged answers (as Stern's is tested)."""
    src, names = CLIENT.read_text(encoding="utf-8"), NAMES.read_text(encoding="utf-8")
    i = src.index("struct ct_set {")
    fns = "\n".join(["#define CT_NAME 40\n#define ct_eq(a, b) (!strcmp(a, b))", src[i:src.index("};", i) + 2]] + [
        R._lift(s, sig) for s, sig in (
            (names, "static const char *nm_ws(const char *p, const char *end)"),
            (names, "static const char *nm_str(const char *p, const char *end, char *out, unsigned cap)"),
            (names, "static const char *nm_skip(const char *p, const char *end)"),
            (src, "static const char *ct_num(const char *p, const char *end, unsigned *v)"),
            (src, "static const char *ct_opts(const char *p, const char *end, struct ct_set *o)"),
            (src, "static int ct_read(const char *body, unsigned len, struct ct_set *o, unsigned *chat)"))])
    d = tmp_path_factory.mktemp("chat")
    ours = C.answers()
    first = next(a for a in ours if a["state"] == "open")
    (d / "in.txt").write_text("".join(json.dumps(a, ensure_ascii=False, separators=(",", ":")) + "\n" for a in [first] + ours),
                              encoding="utf-8", newline="\n")
    out = R._host_run(d, C.MAIN.replace("@FNS@", fns), args=[str(d / "in.txt")],
                      flags=("-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined"))
    return ours, out.splitlines()


def test_the_apps_own_answers_are_read(ran):
    C.test_the_apps_own_answers_are_read(ran)


def test_a_damaged_answer_never_reads_past_its_end(ran):
    C.test_a_damaged_answer_never_reads_past_its_end(ran)


# ------------------------------------------------------------------------------------------------ which makers

def test_every_maker_with_a_way_back_to_the_app_offers_it(monkeypatch):
    registry.load_plugins()
    makers = {m.key: m for m in registry.all_manufacturers()}
    monkeypatch.setattr(makers["stern"], "_era", "spike2")      # an earlier test may have left it on another
    assert {k for k, m in makers.items() if TV.offered(m)} == {"stern", "jjp", "pb", "bof", "spooky", "ap", "dp", "cgc", "pedretti"}
    assert not TV.offered(None)


def test_every_runtime_says_it_can_vote():
    """The header that makes the app say its votes are on, in each family's own sender."""
    for rel in ("spike2_emu/modes/sdk/pad_mode_runtime.c", "jjp_emu/jjp_feed.c", "proc_modes/padmodes_dp.py",
                "spooky_emu/modes/proc/padmodes_proc.py", "spooky_emu/modes/godot/pad_modes.gd", "spooky_emu/modes/unity/PadModes.cs"):
        text = (ROOT / "tools" / rel).read_text(encoding="utf-8")
        assert phone_page.CHAT_HEADER in text or rel.endswith("padmodes_dp.py"), rel


def test_only_what_a_makers_games_can_do_is_listed_before_a_game():
    def does(key):
        return [do for do, _name in TV.effects(SimpleNamespace(key=key))]
    assert does("stern") == does("spooky") == list(TV.EFFECTS)
    assert "handicap flippers" not in does("jjp") + does("pb") + does("bof")
    assert does("cgc") == ["award points", "award save", "handicap points", "handicap lights"]


def test_what_is_left_out_matches_the_runtimes():
    """A maker's runtime that can do an effect must not have it left out (the page would never show it)."""
    said = {"jjp": "tools/jjp_emu/jjp_chat.c", "pb": "tools/padvm/pb_chat.h", "cgc": "tools/cgc_emu/cgc_chat.h"}
    for key, rel in said.items():
        can = set(re.findall(r'chat_can\("((?:award|handicap) \w+)"', (ROOT / rel).read_text(encoding="utf-8")))
        assert can and not can & set(TV.LEFT_OUT[key]), key
