"""PAD-2815: house rules on the makers after Stern.  Every settings file here is made up.  Each game itself taking the values:
docs/validation/2027-01-02-pad-2815-house-rules-every-maker.md."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tarfile
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import house_rules as H, live_settings as L, machine_backups, machine_care, maker_machines, ssh_cgc
from pinball_decryptor.plugins.cgc import house_rules as CGC, remote_access as RA, score_feed as SF
from pinball_decryptor.plugins.pb import house_rules as PB
from pinball_decryptor.webui import rules_host as RH
from tests.test_pad2292_phone_page import _host, _on, _wait, app          # noqa: F401
from tests.test_pad2383_cgc_remote_access import MM, PF, START_SH

FAMILY, PARTY, TOURNAMENT = SETS = H.starters({"volume": 20})
#: what every made-up machine below starts with
START = {"balls": 3, "extra_balls": 4, "ball_save": 8, "tilt_warnings": 2, "volume": 32, "free_play": 0, "competition": 0}


# ------------------------------------------------------------------------------------------------ made-up machines
def jjp():
    def row(filename, name, low, high, kind="int"):
        return {"filename": filename, "name": name, "min": low, "max": high, "default": low, "valtype": kind, "subhead": ""}
    info = {"system": [row("ballspergame", "Balls Per Game", 1, 5), row("maxgameeb", "Game Extra Ball Limit", 0, 20),
                       row("ballsavetime", "Ball Save Time", 0, 99), row("tilt_warnings", "Tilt Warnings Start", 0, 10),
                       row("tilt_warnings_maxv2", "Tilt Warnings Max", 0, 10), row("competition", "Competition Mode", 0, 1)],
            "pricing": [row("freeplay", "Free Play", 0, 1)], "audio": [row("mastervol", "Master Volume", 0, 63)],
            "feature": [row("modesave", "Ball Save Time", 0, 9)]}               # a mode's own: not this one
    values = {"ballspergame": 3, "maxgameeb": 4, "ballsavetime": 8, "tilt_warnings": 2, "tilt_warnings_maxv2": 2,
              "mastervol": 32, "freeplay": 0, "competition": 0}
    root = "/jjpe/perm/vf/"
    return {root + "info/adj_info.json": json.dumps(info).encode(),
            **{root + "adj/" + k: struct.pack("<q", v) for k, v in values.items()}}


#: where each is in block 1, smallest, largest; the tilt's counts the swing that tilts
PB_AT = {"balls": (4, 1, 10), "extra_balls": (5, 0, 10), "ball_save": (6, 0, 30), "tilt_warnings": (7, 1, 6),
         "free_play": (8, 0, 1), "competition": (9, 0, 1)}


def pb():
    raw = bytearray(PB.SIZE)
    for entry, number, data in ((0, 1, bytes([9, 9, 9, 9, 3, 4, 8, 3, 0, 0, 77])), (32, 4, bytes([64])), (64, 7, b"the high scores")):
        struct.pack_into("<IIQQ", raw, entry, number, 1, 0x1000, len(data))
        raw[entry + 24] = sum(data) & 255
        raw[number * 4096:number * 4096 + len(data)] = data
    return {"/game/alien/nvram/alien.nvr": bytes(raw)}


def godot(eol="\n"):
    def block(key, now, low, high, step):
        return '%s={\n"current": %s,\n"default": 1,\n"increments": %s,\n"max_value": %s,\n"min_value": %s,\n"type": "INT"\n}\n' % (
            key, now, step, high, low)
    text = ("[settings]\n" + block("balls_per_game", 3, 1, 10, 1) + block("extra_ball_limit", 4, 0, 10, 1)
            + block("ball_save_timer", 8, 0, 30, 1) + block("tilt_warnings", 2, 0, 10, 1)
            + block("volume_master", "0.5", "0.0", "1.0", "0.05")
            + '".free_play"=1\nfree_play={\n"current": false,\n"default": false\n}\ntournament_mode={\n"current": false\n}\nshaker={\n"current": 7\n}\n')
    text = text.replace("\n", eol).encode()
    d = "/home/pinball/.local/share/godot/app_userdata/Dune/user_settings"
    return {d + ".cfg": text, d + "_backup.cfg": text}


def unity():
    """Evil Dead's shape."""
    def num(low, high, now, step=1):
        return {"options": [low, high], "increments": step, "which": now, "value": now, "default": 1}

    def pick(options, which):
        return {"options": options, "increments": 0, "which": which, "value": options[which]}
    d = "/game/game_settings/"
    return {d + "gameplay_settings.json": json.dumps({
                "balls_per_game": num(1, 5, 3), "maximumExtraBalls": num(0, 10, 4), "ball_save_timer": num(0, 20, 8),
                "tilt_warnings": num(0, 5, 2), "tournamentModeSetting": pick(["ON", "OFF"], 1), "coils": 24}, indent=2).encode(),
            d + "_machine_pricing.json": json.dumps({"free_play": pick(["ON", "OFF"], 1), "coins": 3}).encode(),
            d + "AV_settings.json": json.dumps({"main_volume": num(0, 20, 10)}).encode()}


def scooby():
    def num(low, high, now):
        return {"min": low, "max": high, "current_value": now, "step": 1}
    return {"/game/code/config/settings.json": json.dumps({
        "high_scores": [{"name": "REX", "value": 700000}], "balls_per_game": num(1, 5, 3), "ball_save_timer": num(0, 20, 8),
        "tilt_warnings": num(0, 5, 2), "master_volume": num(0, 10, 5),
        "free_play": {"options": ["OFF", "ON"], "current_value": 0},
        "tournament_mode": {"options": ["OFF", "ON"], "current_value": 0}}, indent=1).encode()}


def beetlejuice():
    return {"/game/code/config/beetlejuice_settings.json": json.dumps({
        "BALLS PER GAME": "3", "MAX EXTRA BALLS": "4", "BALL SAVE TIMEOUT": "8", "TILT WARNINGS": "2", "MASTER VOLUME": "6",
        "FREE PLAY": "0", "TOURNAMENT MODE": "0", "SHAKER": "5"}, indent=1).encode()}


def proc(d="/game/houdini/local_config/", template="/game/houdini/config/"):
    default = """\
Standard:
  'Balls Per Game':
    options: [1, 10]
    increments: 1
    default: 3   # three
  'Max Number of Extra Balls':
    options: [0,10]
    increments: 1
    default: 4
  'Ball Save Timer':
    options: [0, 30]
    increments: 2
    default: 8
  'Tilt Warnings':
    options: [0, 5]
    increments: 1
    default: 2
  'Free Play':
    options: ['On', 'Off']
    default: 'Off'
  'Tournament Mode':
    options: ['On','Off']
    default: 'Off'
Sound:
  'Initial volume':
    options: [0,11.5]
    increments: .5
    default: 5
"""
    user = ("Coils:\n" + "".join("  coil%03d: 15\n" % i for i in range(150)) + "Sound: {Initial volume: 5, Music: 3}\n"
            "Standard: {Ball Save Timer: 8, Balls Per Game: 3, Free Play: 'Off', Max Number of Extra Balls: 4,\n"
            "  Tilt Warnings: 2, Tournament Mode: 'Off'}\n")
    return {d + "game_user_settings.yaml": user.encode(), d + "game_user_settings.yaml.bak": user.encode(),
            template + "game_default_settings.yaml": default.encode()}


def rick():
    d = "/game/RickAndMorty/config/"
    return proc(d, d)


def dp():
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "d.db")
        with contextlib.closing(sqlite3.connect(path)) as con, con:
            con.execute("create table setting (id integer primary key, title text, options text, value text)")
            con.execute("create table score (name text, points integer)")
            con.execute("insert into score values ('DUDE', 900)")
            con.executemany("insert into setting values (?, ?, ?, ?)", [
                (1, "Balls per game", "1,10", "3"), (123, "Max E.B. Total", "0,10", "4"), (4, "Ball saver length", "0,30", "8"),
                (2, "Tilt warnings", "0,5", "2"), (5, "Master volume", "0,63", "32"), (85, "Free play", "1,0;Yes,No", "0"),
                (122, "Tournament Mode", "1,0;Yes,No", "0"), (9, "Shaker", "0,5", "3")])
        with open(path, "rb") as f:
            return {"/home/dp/game/v1/database/database.db": f.read()}


#: name: (maker, files, the settings that game lacks, what it can't have exactly)
GAMES = {"Guns N' Roses": ("jjp", jjp, (), {}), "Alien": ("pb", pb, (), {}), "Dune": ("bof", godot, (), {}),
         "Looney Tunes": ("spooky", lambda: {k.replace("/home/pinball", "/root"): v for k, v in godot("\r\n").items()}, (), {}),
         "Evil Dead": ("spooky", unity, (), {}), "Scooby-Doo": ("spooky", scooby, ("extra_balls",), {}),
         "Beetlejuice": ("spooky", beetlejuice, (), {"volume": 34}), "Rick and Morty": ("spooky", rick, (), {"volume": 29}),
         "Houdini": ("ap", proc, (), {"volume": 29}), "The Big Lebowski": ("dp", dp, (), {})}


class Maker:
    """A machine of another maker: its files, and in which order things were done to it."""
    user, host, port = "root", "192.0.2.5", 22

    def __init__(self, kind, files):
        self._care_kind, self.files, self.order, self.closed = kind, files, [], 0

    def sh(self, script, timeout=60, check=True):
        return 0, "pinprog-sum /game/alien/pinprog\n" if "sha1sum" in script else ""

    def pause_game(self, *_a, **_k):
        self.order.append("held")

    def resume_game(self, *_a, **_k):
        self.order.append("started")

    def close(self):
        self.closed += 1


class Files:
    """live_settings.LiveFiles on a :class:`Maker`: the real one is tried in a shell further down."""

    def __init__(self, machine, find):
        self.data = {p: d for p, d in machine.files.items() if p.endswith("adj_info.json") == ("adj_info" in find)}
        self.paths = list(self.data)

    def write(self, machine, new, gone=()):
        machine.order.append("written")
        machine.files.update(new)
        for p in gone:
            machine.files.pop(p, None)


@pytest.fixture
def world(monkeypatch):
    it = SimpleNamespace(playing=False)
    monkeypatch.setattr(L, "LiveFiles", Files)
    monkeypatch.setitem(PB._known, "pinprog-sum", (PB_AT, 126))
    monkeypatch.setattr(machine_care, "game_on", lambda _m: "the_game")
    monkeypatch.setattr(machine_care, "playing_now", lambda _m: it.playing)
    monkeypatch.setattr(machine_backups, "take", lambda m, *a, **k: m.order.append("backed up"))
    return it


def _rules(m):
    return H._module(m._care_kind).Rules(m, "the_game")


# ------------------------------------------------------------------------------------------------ one scale
def test_every_volume_is_on_one_scale():
    assert [L.volumes(0, 63)[i][:2] for i in (0, 20, 63)] == [(0, 0), (20, 20), (63, 63)]
    assert L.volumes(0, 126, 2)[10] == (10, 20, "20") and L.volumes(0.0, 1.0, 0.05)[-1] == (63, 1.0, "1")
    knob = L.Knob(L.volumes(0, 11), 6)
    assert knob.get() == 34 and knob.fit(1) == 6 and knob.fit(0) == 0           # quiet never turns into silent
    assert knob.put(33) == 34 and knob.at == 6                                  # already the nearest it has


def test_a_value_the_menu_does_not_have_becomes_the_nearest():
    knob = L.Knob(L.numbers(0, 30, 2), 8)
    assert [knob.fit(v) for v in (0, 1, 5, 15, 99)] == [0, 2, 4, 14, 30] and knob.limits() == (0, 30)
    extra = L.Knob(L.any_or_none("no", "yes"), "yes")
    assert (extra.get(), extra.fit(0), extra.fit(3), extra.word(3)) == (L.MANY, 0, L.MANY, "On")


# ------------------------------------------------------------------------------------------------ every maker
@pytest.mark.parametrize("name", GAMES)
def test_a_set_goes_on_and_nothing_else_changes(world, name):
    kind, files, lacks, other = GAMES[name]
    m = Maker(kind, files())
    before, rest = H.current(m), _rules(m).scores()
    assert before["values"] == {**{k: v for k, v in START.items() if k not in lacks}, **other}
    for one in (FAMILY, TOURNAMENT, PARTY):
        m.order.clear()
        got = H.switch(m, one["values"], name)
        assert got["status"] == "done" and got["lacks"] == [H.SETTINGS[k][0] for k in one["values"] if k in lacks]
        assert m.order == ["backed up", "held", "written", "started"]
        now = H.current(m)
        assert now == got["now"] and H.which_on(now, SETS) == one["id"]
        for k, v in one["values"].items():
            assert k in lacks or now["values"][k] == before["fits"][k][v - H.SETTINGS[k][1]]
        assert {k: v for k, v in now["values"].items() if k not in one["values"]} == {
            k: v for k, v in before["values"].items() if k not in one["values"]}
        assert _rules(m).scores() == rest
    assert H.switch(m, PARTY["values"], name)["status"] == "same" and len(m.order) == 4


@pytest.mark.parametrize("name", GAMES)
def test_back_to_what_it_was_is_the_same_files_again(world, name):
    """So not one character beside the values moved."""
    kind, files, _lacks, _other = GAMES[name]
    m, stock = Maker(kind, files()), files()
    was = H.current(m)["values"]
    H.switch(m, {k: v for k, v in TOURNAMENT["values"].items() if k in was}, name)
    assert m.files != stock
    H.switch(m, {k: v for k, v in was.items()}, name)
    if kind == "dp":
        assert _rules(m).scores() and H.current(m)["values"] == was             # a database may lay itself out anew
    else:
        assert m.files == stock


@pytest.mark.parametrize("name", GAMES)
def test_not_in_a_game_and_asked_when_nobody_can_tell(world, name):
    kind, files, _lacks, _other = GAMES[name]
    m = Maker(kind, files())
    world.playing = True
    with pytest.raises(machine_care.CareError, match="A game is being played"):
        H.switch(m, FAMILY["values"], name)
    world.playing = None
    assert H.switch(m, FAMILY["values"], name)["status"] == "ask" and m.order == [] and m.files == files()
    assert H.switch(m, FAMILY["values"], name, sure=True)["status"] == "done"


@pytest.mark.parametrize("name, spoil", [
    ("Guns N' Roses", lambda d: d[:7]), ("Alien", lambda d: d[:0x1004] + b"\x09" + d[0x1005:]), ("Alien", lambda d: d[:-1]),
    ("Dune", lambda d: d + d), ("Dune", lambda d: d.replace(b'"current": 3', b'"current": three')),
    ("Evil Dead", lambda d: d.replace(b'"value"', b'"valeu"')), ("Scooby-Doo", lambda d: d.replace(b'"max"', b'"most"')),
    ("The Big Lebowski", lambda d: d[:1500])])
def test_a_file_pad_does_not_know_is_refused_before_the_game_stops(world, name, spoil):
    kind, files, _lacks, _other = GAMES[name]
    m = Maker(kind, files())
    for p in m.files:
        if not p.endswith("adj_info.json"):
            m.files[p] = spoil(m.files[p])
    with pytest.raises(machine_care.CareError, match="can't be read"):
        H.switch(m, FAMILY["values"], name)
    assert m.order == []


def test_a_machine_with_no_settings_yet(world):
    for kind in ("jjp", "bof", "spooky", "ap", "dp", "pb"):
        with pytest.raises(machine_care.CareError, match="no saved settings yet"):
            H.switch(Maker(kind, {}), FAMILY["values"])


def test_alien_takes_every_sum_over_again(world):
    """One wrong sum and the game puts every setting back to the factory's."""
    m = Maker("pb", pb())
    H.switch(m, dict(TOURNAMENT["values"], volume=20))
    raw, = m.files.values()
    for entry, number, size in ((0, 1, 11), (32, 4, 1), (64, 7, 15)):
        assert raw[entry + 24] == sum(raw[number * 4096:number * 4096 + size]) & 255
    assert raw[0x1000 + 7] == 2 and raw[0x4000] == 40                           # one warning is the second swing; twos


def test_a_jersey_jack_keeps_its_most_warnings_above_the_first(world):
    m = Maker("jjp", jjp())
    H.switch(m, {"tilt_warnings": 5})
    assert m.files["/jjpe/perm/vf/adj/tilt_warnings_maxv2"] == struct.pack("<q", 5)
    assert m.files["/jjpe/perm/vf/info/adj_info.json"] == jjp()["/jjpe/perm/vf/info/adj_info.json"]


def test_the_copy_a_game_falls_back_on_says_the_same(world):
    for name in ("Dune", "Houdini", "Rick and Morty"):
        kind, files, _lacks, _other = GAMES[name]
        m = Maker(kind, files())
        H.switch(m, FAMILY["values"])
        live, copy = (m.files[p] for p in m.files if "default" not in p)
        assert live == copy != next(iter(files().values()))


def test_a_settings_file_the_game_would_take_for_damaged_is_not_written(world):
    m = Maker("ap", {p: re.sub(rb"  coil.*\n", b"", d) for p, d in proc().items()})
    with pytest.raises(machine_care.CareError, match="too small"):
        H.switch(m, FAMILY["values"])
    assert m.order == ["backed up", "held", "started"]


# ------------------------------------------------------------------------------------------------ the files, in a real shell
class Shell:
    """A machine whose commands run here, its /var/lib/pad in a folder of the test's."""
    user = "root"

    def __init__(self, folder):
        self.folder, self._care_kind, self.disk, self.sftp, self.cut = str(folder), "bof", [], self, False

    def _run(self, script):
        return subprocess.run(["sh", "-c", script.replace("/var/lib/pad", self.folder + "/pad")], capture_output=True)

    def sh(self, script, timeout=60, check=True):
        got = self._run(script)
        return got.returncode, got.stdout.decode()

    def raw(self, script):
        return self._run(script).stdout

    def remount(self, path, writable):
        self.disk.append((path, writable))

    @contextlib.contextmanager
    def open(self, path, _mode):
        out = io.BytesIO()
        yield out
        with open(path.replace("/var/lib/pad", self.folder + "/pad"), "wb") as f:
            f.write(out.getvalue()[:-1] if self.cut else out.getvalue())


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("sha1sum"), reason="a Linux machine's own tools")
def test_the_files_change_places_in_a_real_shell(tmp_path):
    m = Shell(tmp_path)
    d = tmp_path / "the game"
    d.mkdir()
    a, b, j = d / "real.cfg", d / "it's.cfg", d / "journal"
    for p in (a, b, j):
        p.write_bytes(b"old " + p.name.encode())
    a.chmod(0o640)
    (d / "link.cfg").symlink_to(a)
    find = "for f in link.cfg \"it's.cfg\" journal none; do echo \"%s/$f\"; done" % d
    files = L.LiveFiles(m, find)
    assert files.paths == [str(a), str(b), str(j)] and files.data[str(b)] == b"old it's.cfg"
    files.write(m, {str(a): b"new a", str(b): b"new b"}, [str(j)])
    assert (a.read_bytes(), b.read_bytes(), j.exists(), (d / "link.cfg").is_symlink()) == (b"new a", b"new b", False, True)
    assert a.stat().st_mode & 0o777 == 0o640 and m.disk == [("/", True), ("/", False)]
    assert sorted(p.name for p in d.iterdir()) == ["it's.cfg", "link.cfg", "real.cfg"] and not list((tmp_path / "pad").iterdir())

    m.cut, j_again = True, b"back"                                              # what arrives is not what was sent
    j.write_bytes(j_again)
    with pytest.raises(machine_care.CareError, match="They are as they were"):
        files.write(m, {str(a): b"newer a", str(b): b"newer b"}, [str(j)])
    assert (a.read_bytes(), b.read_bytes(), j.read_bytes()) == (b"new a", b"new b", j_again)
    assert len(list(d.iterdir())) == 4 and not list((tmp_path / "pad").iterdir()) and m.disk[-1] == ("/", False)


def test_an_answer_cut_short_is_no_settings():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("game/a.cfg")
        info.size = 900
        t.addfile(info, io.BytesIO(b"x" * 900))
    m = Maker("bof", {})
    m.sh, m.raw = lambda *a, **k: (0, "/game/a.cfg\n"), lambda _c: buf.getvalue()[:700]
    with pytest.raises(machine_care.CareError, match="can't be read"):
        L.LiveFiles(m, "echo /game/a.cfg")


# ------------------------------------------------------------------------------------------------ is a game on
@pytest.mark.parametrize("kind", ["jjp", "pb", "bof", "spooky", "ap", "dp"])
def test_the_modes_record_says_whether_a_game_is_on(kind):
    m = Maker(kind, {})
    asked = []

    def sh(answer):
        def one(script, timeout=60, check=True):
            asked.append(script)
            return 0, answer
        return one
    place, trace = machine_care._trace_of(m)
    assert trace and (trace != '"$T"' or "T=" in place)
    clock = "now 100000 up 5000.0\nseen %d booted 100000 5000.0\n"
    m.sh = sh("[trace] 12 ms game 4 start at 99900\n" + clock % 99990)
    assert machine_care.playing_now(m) is True
    m.sh = sh("[trace] 99 ms game 4 over\n" + clock % 99990)
    assert machine_care.playing_now(m) is False
    m.sh = sh(clock % 0)                                                        # a card without PAD's modes
    assert machine_care.playing_now(m) is None
    assert all(place in s for s in asked)


# ------------------------------------------------------------------------------------------------ Chicago Gaming
LIMITS = {"balls": (1, 10), "extra_balls": (0, 10), "ball_save": (3, 15), "tilt_warnings": (1, 10), "volume": (0, 31),
          "free_play": (0, 1), "competition": (0, 1)}


class Chicago:
    """A machine whose game runs with PAD's library: it takes what is asked between games."""
    _care_kind, user = "cgc", "root"

    def __init__(self, **how):
        self.now = {"balls": 3, "extra_balls": 4, "ball_save": 8, "tilt_warnings": 2, "volume": 16, "free_play": 0, "competition": 0}
        self.idle, self.number, self.result, self.asked, self.stuck, self.up = 1, 0, 0, [], (), 500.0
        self.__dict__.update(how)

    def sh(self, script, timeout=60, check=True):
        got = re.search(r"'(\d+) (.*) end'", script)
        if got:
            values = {k: int(v) for k, v in (p.split("=") for p in got.group(2).split())}
            self.asked.append(values)
            self.number, self.result = int(got.group(1)), CGC.DONE if self.idle else CGC.IN_GAME
            if self.idle:
                self.now.update({k: v for k, v in values.items() if k not in self.stuck})
        if "pad-house.state" not in script:
            return 0, "mm_remake\n"
        if self.up is None:
            return 0, "up 500.00\n"
        rows = "".join("%s %d %d %d\n" % ((k, v) + LIMITS[k]) for k, v in self.now.items())
        return 0, "up 500.20\npad-house 1 %d %d %d %d\n%s" % (self.up * 100, self.idle, self.number, self.result, rows)

    def pause_game(self, *_a, **_k):
        raise AssertionError("nothing stops a Chicago Gaming game")


def test_a_chicago_gaming_game_changes_as_it_runs():
    m = Chicago()
    before = H.current(m)
    assert before["values"] == dict(START, volume=33) and before["limits"]["ball_save"] == [3, 15]
    got = H.switch(m, dict(TOURNAMENT["values"], volume=20), "Medieval Madness")
    assert got["status"] == "done" and got["live"] and got["now"]["values"]["volume"] == 20
    assert m.now == dict(m.now, balls=3, extra_balls=0, ball_save=5, tilt_warnings=1, volume=10, competition=1)
    assert len(m.asked) == 1 and "free_play" not in m.asked[0] and "balls" not in m.asked[0]   # only what moves
    assert H.switch(m, TOURNAMENT["values"])["status"] == "same" and len(m.asked) == 1


def test_a_chicago_gaming_game_in_play_is_left_alone():
    m = Chicago(idle=0)
    with pytest.raises(machine_care.CareError, match="A game is being played on Medieval Madness"):
        H.switch(m, FAMILY["values"], "Medieval Madness")
    assert m.asked == []
    m = Chicago()
    rules = CGC.Rules(m, "mm_remake")
    rules.put("balls", 5)
    m.idle = 0                                                                  # Start was pressed in between
    with pytest.raises(machine_care.CareError, match="Switch when it is over"):
        rules.write(m)
    assert m.now["balls"] == 3


def test_a_change_that_only_half_goes_on_is_taken_back(monkeypatch):
    monkeypatch.setattr(CGC.time, "sleep", lambda _s: None)
    m = Chicago(stuck=("ball_save",))
    with pytest.raises(machine_care.CareError, match="They are as they were"):
        H.switch(m, FAMILY["values"])
    assert m.now == Chicago().now and len(m.asked) == 2


@pytest.mark.parametrize("up", [None, 100.0])
def test_a_card_from_before_says_what_to_do(up):
    """No library on it, or what one said before the game stopped."""
    with pytest.raises(machine_care.CareError, match="Write it again with this version"):
        H.current(Chicago(up=up))


def test_the_shipped_library_is_built_from_the_source_here():
    tools = SF.tools_dir()
    spec = importlib.util.spec_from_file_location("cgc_build_house", os.path.join(tools, "build_house.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with open(os.path.join(tools, "cgc_house.sha256"), encoding="ascii") as f:
        assert f.read().strip() == mod.source_hash(), "run tools/cgc_emu/build_house.py and commit both files"
    so = RA.house_library()
    assert so[:4] == b"\x7fELF" and so[18:20] == b"\x28\x00"                    # an ARM object
    assert set(re.findall(rb"GLIBC_[0-9.]+", so)) == {b"GLIBC_2.4"}             # every CGC system has at least this
    for name in H.SETTINGS:
        assert name.encode() in so


@pytest.mark.parametrize("root, text", [(MM, START_SH), (PF, b"#!/bin/bash\nbinary_name=pin\n  nice -n -20 ./$binary_name\n")])
def test_the_library_goes_in_the_start_script_beside_the_others_and_out_again(root, text):
    on = ssh_cgc.hook_house(text, True, root)
    assert on.count(b"LD_PRELOAD=") == 1 and ssh_cgc.hook_house(on, True, root) == on
    assert ssh_cgc.hook_house(on, False, root) == text and on.splitlines()[-1] == text.splitlines()[-1]
    feed = ssh_cgc.hook_start(text, True, root)
    both = ssh_cgc.hook_house(feed, True, root)
    assert both.count(b"LD_PRELOAD=") == 2 and ssh_cgc.hook_house(both, False, root) == feed
    assert ssh_cgc.hook_start(both, False, root) == on


def test_the_library_is_a_plain_file_and_opens_no_login():
    files = ssh_cgc.house_files(MM)
    cmds = ssh_cgc.debugfs_commands(files, {"house-lib": "/tmp/f"}, files)
    assert any("write /tmp/f %s" % files["house-lib"] in c.replace('"', "") for c in cmds)
    assert not any(ssh_cgc.SSH_DIR in c for c in cmds)
    assert ssh_cgc.debugfs_commands({}, {}, files) == ["rm %s" % files["house-lib"]]


# ------------------------------------------------------------------------------------------------ the PIN
def test_only_a_stern_has_its_pin_on_the_card(world):
    assert H.own_pin("stern") and not any(H.own_pin(k) for k in ("jjp", "pb", "bof", "spooky", "ap", "dp", "cgc", "", None))
    assert H.live("cgc") and not any(H.live(k) for k in ("stern", "jjp", "pb", "bof", "spooky", "ap", "dp", "", None))
    m = Maker("jjp", jjp())
    assert H.check_pin(m, " 2468 ", "Wonka", "2468") == "" and H.check_pin(m, "1357", "Wonka", "2468") == H.WRONG_PIN
    for none in ("", "24", "24680", "abcd", "２４６８", None, 2468):
        assert H.check_pin(m, "2468", "Wonka", none) == H.NO_CODE % "Wonka"


def test_the_apps_own_pin_guards_the_phone_and_is_never_shown(app, world, monkeypatch, caplog):       # noqa: F811
    m = Maker("bof", godot())
    monkeypatch.setattr(RH.RulesHost, "_connect", lambda self, address: m)
    with app.open(mfr="bof") as w:
        r = w.window.service("shellx").rules
        w.run(lambda: (r._rows.__setitem__("m1", ("Dune", "root@127.0.0.1")), r._makers.__setitem__("m1", "bof"), r._publish()))
        form = w.call("shellx.rules_form", "m1")
        assert not form["card_pin"] and not form["code"] and not form["live"]
        why = w.call("shellx.rules_save", SETS, True, "", "m1")                 # asked for, and none typed
        assert why and not form["saved"]
        assert w.call("shellx.rules_save", SETS, True, "24a8", "m1") and w.call("shellx.rules_save", SETS, True, "2468", "m1") == ""
        assert w.call("shellx.rules_form", "m1")["code"] is True                # that there is one, not which
        assert r.turn("m1", "family", pin="1111", who="phone") == (H.WRONG_PIN, False, "") and m.order == []
        assert r.turn("m1", "family", pin="2468", who="phone")[0] == "" and m.order[-1] == "started"
        assert w.call("shellx.rules_save", SETS, True, "", "m1") == ""          # saved again without typing it: it stays
        assert r.turn("m1", "party", pin="2468", who="phone")[0] == ""
        _on(w)
        _host(w)
        _wait(lambda: r.for_phones()["machines"])
        seen = json.dumps([w.state("shellx"), r.for_phones(), w.state("shell"), w.call("shellx.rules_form", "m1")], default=str)
        assert "2468" not in seen + caplog.text and "1111" not in seen + caplog.text


def test_every_maker_with_remote_access_has_house_rules():
    for kind in ["stern"] + list(maker_machines.DETECT):
        assert H.offered(kind), kind
        assert hasattr(H._module(kind), "Rules")
    assert not H.offered("nobody")
