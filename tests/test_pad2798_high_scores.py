"""PAD-2798: the high score tables of every maker's machines, read and corrected over remote access.  Every save here is
made up; the shell that runs on a machine runs here too, on a folder that stands for the machine's disk."""
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_backups, machine_care, machine_scores as H, score_files, score_yaml
from pinball_decryptor.plugins.ap import settings as ap_settings
from pinball_decryptor.plugins.pb import machine_scores as PB


def _sh():
    if sys.platform != "win32":
        return shutil.which("sh")
    git = shutil.which("git")                           # Git's own shell and tools; "bash" there can be WSL
    for up in range(1, 4) if git else ():
        at = os.path.join(git, *[".."] * (up + 1), "usr", "bin", "sh.exe")
        if os.path.isfile(at):
            return os.path.abspath(at)
    return None


SH = _sh()
pytestmark = pytest.mark.skipif(not SH, reason="needs a POSIX shell")
_DISK = re.compile(r"(?<![\w.}$*-])/(?=(?:game|games|home|root|jjpe|var|usr|etc|data)(?:[/\s;\"')]|$))")


class Box:
    """A machine whose disk is a folder; it runs the scripts it is sent."""
    host, port, identity = "127.0.0.1", 22, None

    def __init__(self, root, kind):
        self.root, self._care_kind, self.held, self.starts, self.writable, self.garble = root, kind, 0, 0, 0, None
        self.sftp, self.game = self, None
        self.disk = root.as_posix() + "/"
        self.env = dict(os.environ)
        if sys.platform == "win32":
            self.env["PATH"] = os.path.dirname(SH) + os.pathsep + self.env["PATH"]

    def put(self, path, data):
        p = self.root / path.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    def got(self, path):
        return (self.root / path.lstrip("/")).read_bytes()

    def raw(self, script, stdin=b""):
        if self.garble and "put()" in script:
            script = script.replace("\nsync\n", "\nprintf x >> %s\nsync\n" % self.garble)
        return subprocess.run([SH, "-c", _DISK.sub(lambda m: self.disk, script)], input=stdin, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout

    def sh(self, script, stdin=b"", timeout=60, check=True):
        if "put()" in script:
            assert self.held == 1, "written while the game runs"
        return 0, self.raw(script, stdin).decode("utf-8", "replace")

    def open(self, path, mode="rb"):
        p = self.root / path.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        return open(p, mode)

    def remount(self, path, writable):
        self.writable += 1 if writable else -1

    def pause_game(self):
        self.held += 1

    def resume_game(self, text=None):
        self.held -= 1
        self.starts += 1
        if self.game:
            self.game()


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(machine_care, "playing_now", lambda machine: False)
    monkeypatch.setattr(machine_backups, "_who", lambda machine: ("id", "127.0.0.1"))
    monkeypatch.setattr(machine_backups, "take", lambda machine, *a, **k: {"path": "backup.zip"})
    monkeypatch.setattr(score_files, "cache_path", lambda name: str(tmp_path / "learned" / name))
    monkeypatch.setattr(H, "SETTLE_EVERY", 0.01)
    monkeypatch.setattr(H, "SETTLE", 5)
    return lambda kind: Box(tmp_path / "disk", kind)


# ------------------------------------------------------------------ a made-up save of each maker
def jjp(m):
    def record(name, score, size=288, wide=128, tail=b""):
        return (name.encode().ljust(wide, b"\0") + struct.pack("<q", score) + tail).ljust(size, b"\0")
    m.put("/jjpe/gen1/setenv.sh", "GAMENAME=TestGame\n")
    own = [900, 800, 700, 600, 500, 400, 300, 200, 100]
    lines = [("ANN LEE", 5000)] + [("OWN%d" % n, s) for n, s in enumerate(own[:8])]
    vf = "/jjpe/perm/vf/"
    # what an older, longer name left in the file is not the name
    m.put(vf + "misc/high_scores4", record("ANN LEE\0LONGER", 5000, tail=b"own bytes") + b"".join(record(*x) for x in lines[1:]))
    m.put(vf + "misc/today_high_scores2", record("ANN LEE", 5000, 296) + 3 * record(" ", 0, 296))
    m.put(vf + "misc/boxingchamp2", record("BOB", 77))
    m.put(vf + "misc/playagamechamp", record("CAT", 5, 24, 16))
    m.put(vf + "misc/photos/hs/GC_%012dANN LEE.png" % 5000, b"picture")
    for n, s in enumerate(own):
        m.put(vf + "adj/" + ("hstd%dbackup" % n if n else "hstdchampbackup"), struct.pack("<q", s))
    m.put(vf + "adj/hstdnamelen", struct.pack("<q", 1))
    m.put(vf + "info/adj_info.json", json.dumps({"high_score": [None, {"filename": "boxingchampcredit2",
                                                                      "name": "Boxing Champ Credits"}]}))
    m.game = lambda: [m.put(vf + "misc/" + n, d) for n, d in (("boxingchamp2", record("OWNBOX", 1)),
                                                              ("playagamechamp", record("OWNPLAY", 1, 24, 16)))
                      if not (m.root / (vf + "misc/" + n).lstrip("/")).exists()]


def pb(m):
    def area(kind, version, body):
        return struct.pack("<IB11xQB7x", kind, version << 4, len(body), sum(body) & 255)
    main = b"".join(bytes.fromhex("%010d" % s) + w for w, s in
                    ((b"ANN", 9000), (b"OWB", 800), (b"OWC", 700), (b"OWD", 600), (b"OWE", 500))) + b"\x10\0"
    champs = bytearray(36)
    for _n, who, at, what, own, figure in PB.CHAMPS["alien"][1]:
        champs[who:who + 3] = own.encode()
        champs[at:at + (1 if what != "score" else 5)] = bytes([figure]) if what != "score" else bytes.fromhex("%010d" % figure)
    nvram = bytearray(0x20000)
    nvram[:64] = area(8, 2, main) + area(17, 2, bytes(champs))
    nvram[0x8000:0x8000 + len(main)], nvram[0x11000:0x11000 + 36] = main, champs
    m.put("/etc/pinball.conf", "gamedir=%sgame/alien\n" % m.disk)
    m.put("/game/alien/nvram/alien.nvr", bytes(nvram))
    m.put("/game/alien/pinprog", b"the game program")


GODOT = """[classic_scores]

grand_champ={
"inits": "ANN",
"key": "score",
"score": 9000,
"title": "GRAND CHAMP"
}
high_score1={
"inits": "OWB",
"key": "score",
"score": 800,
"title": "HIGH SCORE 1"
}

[champ_scores]

maze={
"inits": "OWC",
"key": "maze_speed",
"lower_is_better": true,
"score": 61500,
"title": "FASTEST MAZE"
}

[audits]

games=5
"""


def bof(m):
    from pinball_decryptor.core.machine_care import BOF_USER
    m.put("/home/pinball/updatecode.sh", "cp /media/lab.fun .\n")
    folder = BOF_USER + "/app_userdata/GDCraze/"
    m.put(folder + "user_data.cfg", GODOT)

    def starts():
        text = m.got(folder + "user_data.cfg").decode()
        if "high_score1=" not in text:                  # the game's own line, where the game puts it
            m.put(folder + "user_data.cfg", text.replace("\n[champ_scores]", GODOT[GODOT.index("high_score1"):GODOT.index(
                "\n[champ_scores]")] + "\n[champ_scores]"))
    m.game = starts


def ap(m):
    m.put("/usr/local/lib/pad/game", "houdini\n")
    m.put("/usr/local/lib/pad/src", m.disk + "game/houdini/game.py\n")
    own = "ClassicHighScores:\n  - {inits: OWA, score: 900}\n  - {inits: 'NO', score: 800}   # second\nNeedlesChamp:\n  - {inits: OWC, score: 7}\n"
    m.put("/game/houdini/config/game_default_data.yaml", own)
    m.put("/game/local_config/game_user_data.yaml",
          "Audits: {Games: 4}\r\nClassicHighScores:\r\n- {date: 'Sun Mar 03 21:11:09 2019', inits: ANN LEE, score: 5000}\r\n"
          "- {inits: OWA, score: 900}\r\nNeedlesChamp:\r\n- {inits: BOB, score: 70}\r\nNetwork: {password: not ours}\r\n"
          "RecentInits:\r\n- ANN LEE\r\n- BOB\r\n")


def rick(m):
    m.put("/usr/local/lib/pad/game", "rick_and_morty\n")
    c = "/game/RickAndMorty/config/"
    m.put(c + "game_default_data.yaml", "ClassicHighScores:\n  - inits: OWA\n    morty: a\n    score: 900\n  - inits: OWB\n"
          "    morty: b\n    score: 800\nMostJerryHSD:\n  - inits: OWC\n    morty: c\n    score: 2\n"
          "X_CHALLENGE:\n  - inits: OWD\n    morty: d\n    score: 1\n")
    m.put(c + "custom_high_scores.yaml", "MostJerryHSD:\n  titles: ['The Most Jerry']\n")
    data = ("ClassicHighScores:\n- inits: ANN LEE\n  morty: z\n  score: 5000\n- inits: OWA\n  morty: a\n  score: 900\n"
            "LastScoreData:\n- inits: ANN LEE\n  score: 5000\n"
            "MostJerryHSD:\n- inits: BOB\n  morty: y\n  score: 70\nX_CHALLENGE:\n- inits: OWD\n  morty: d\n  score: 1\n")
    m.put(c + "game_user_data.yaml", data)
    m.put(c + "game_user_data.yaml.bak", data)


def _spooky(m, title):
    m.put("/game/code/uptest/padssh/game", title + "\n")


CLASSIC = "[CLASSIC]\n%s\n5000\nOWA\n900\nOWB\n800\nOWC\n700\nOWD\n600\nOWE\n500\n[LAST SCORES]\n1\n2\n3\n4\n"


def halloween(m):
    _spooky(m, "halloween_78")
    m.put("/game/code/config/default_highscores.config", "[CLASSIC]\nOWA\n900\nOWB\n800\nOWC\n700\nOWD\n600\nOWE\n500\nOWF\n400\n")
    awards = [{"AwardName": 22, "PrettyName": "Dirty\nPool", "Initials": "BOB", "TimeData": "00:00:00.0", "PointsData": 9},
              {"AwardName": 2, "PrettyName": "Fastest", "Initials": "CAT", "TimeData": "00:01:05.5", "PointsData": 0}]
    m.put("/game/highscores.config", CLASSIC % "ANN" + "0\n[MODE]\nHalloweenVanity\nYOU\n%s\n[MODE]\nTheNightTimes\nYOU\n{}\n"
          % json.dumps(awards, separators=(",", ":")))


def chainsaw(m):
    _spooky(m, "texas_chainsaw")
    m.put("/game/audits/highscores.tcm", CLASSIC % "ANN LE" + "[MODE]\nCOOK\nBOB\n70\n")


def evil_dead(m):
    _spooky(m, "evil_dead")

    def one(who, score, mode, place):
        return {"theScore": score, "playerName": who, "modeName": mode, "playerIndex": -1, "scoreBeaten": False, "scorePlace": place}
    m.put("/game/audits/highscores.json", json.dumps([one(w, s, None, n) for n, (w, s) in enumerate(
        (("ANN", 5000), ("OWA", 900), ("OWB", 800), ("OWC", 700), ("OWD", 600), ("OWE", 500)))], indent=2))
    m.put("/game/audits/modehighscores.json", json.dumps([one("BOB", 70, "Evil Ash", -1)], indent=2))


def beetlejuice(m):
    _spooky(m, "beetlejuice")
    d = {"BEETLEJUICE SOFTWARE VERSION": "1"}
    for n, (w, s) in enumerate((("ANN", 5000), ("OWA", 900), ("OWB", 800), ("OWC", 700), ("OWD", 600))):
        d.update({"high_score_%d_name" % n: w, "high_score_%d_score" % n: str(s)})
    d.update(vanity_award_count="1", vanity_award_0_mode="38", vanity_award_0_vanity_name="AS SEEN ON TV",
             vanity_award_0_player_name="BOB", vanity_award_0_score="70")
    m.put("/game/code/config/beetlejuice_scores.json", json.dumps(d, separators=(",", ":")))


def scooby(m):
    _spooky(m, "scooby_doo")
    m.put("/game/code/config/settings.json", json.dumps({
        "volume": 5, "high_scores": [{"name": w, "value": s, "character": c} for w, s, c in (
            ("ANN", 5000000, 4), ("OWA", 900, 1), ("OWB", 800, 2), ("OWC", 700, 3), ("OWD", 600, 0))],
        "vanity_awards": [{"vanity_name": "FASTEST\nVELMA MODE", "stat": 65,
                           "player_initials": {"name": "BOB", "value": 1, "character": 3}}]}, indent=2))


def tbl(m):
    from pinball_decryptor.core.machine_care import DP_DIR
    assert "version" in DP_DIR
    m.put("/home/dp/game/version", "1.15\n")
    at = m.root / "home/dp/game/1.15/database"
    at.mkdir(parents=True)
    db = sqlite3.connect(str(at / "database.db"))
    db.executescript("""
        CREATE TABLE setting(id INTEGER, value TEXT); INSERT INTO setting VALUES(177, '1');
        CREATE TABLE player(id INTEGER, initials TEXT, firstname TEXT, lastname TEXT);
        CREATE TABLE game_player(id INTEGER, player_id INTEGER, mode TEXT, score INTEGER, bowling_score INTEGER,
            bowling_loops INTEGER, finished INTEGER, created TEXT, deleted INTEGER);
        INSERT INTO player VALUES(1,'ANN','Ann','Lee'),(2,'BOB',NULL,NULL);
        INSERT INTO game_player VALUES(1,1,'regular',5000000,60,NULL,1,'2026-01-01',0),
            (2,2,'regular',950000,NULL,NULL,1,'2026-01-02',0),(3,NULL,'regular',9000000,NULL,NULL,1,'2026-01-03',0),
            (4,1,'regular',8000000,NULL,NULL,0,'2026-01-04',0),(5,1,'regular',7000000,NULL,NULL,1,'2026-01-05',1);""")
    db.commit()
    db.close()


MAKES = {"jjp": ("jjp", jjp), "pb": ("pb", pb), "bof": ("bof", bof), "ap": ("ap", ap), "tbl": ("dp", tbl),
         "rick": ("spooky", rick), "halloween": ("spooky", halloween), "chainsaw": ("spooky", chainsaw),
         "evil_dead": ("spooky", evil_dead), "beetlejuice": ("spooky", beetlejuice), "scooby": ("spooky", scooby)}


@pytest.fixture(params=sorted(MAKES))
def machine(request, box, monkeypatch):
    kind, make = MAKES[request.param]
    m = box(kind)
    m.root.mkdir()
    make(m)
    monkeypatch.setattr(PB, "_teach", lambda program: [["OWA", 900], ["OWB", 800], ["OWC", 700], ["OWD", 600], ["OWE", 500]])
    m.name = request.param
    return m


def _files(m):
    return {p.relative_to(m.root).as_posix(): p.read_bytes() for p in m.root.rglob("*") if p.is_file()}


def lines(table):
    return [(x["initials"], x["score"]) for x in table["lines"]]


# ------------------------------------------------------------------ every maker
def test_reading_changes_nothing_and_finds_the_players_score(machine):
    before = _files(machine)
    got = H.read(machine)
    assert _files(machine) == before and machine.starts == 0
    top = got["tables"][0]["lines"][0]
    assert top["initials"][0].startswith("ANN") and not top["own"]
    assert got["tables"][0]["lines"][1]["own"] == (machine.name not in ("evil_dead", "beetlejuice", "scooby", "chainsaw",
                                                                        "bof"))
    json.dumps(got)


def test_new_initials_reach_the_machine_and_nothing_else_changes(machine):
    got = H.read(machine)
    now, _back = H.change(machine, got["stamp"], 0, 0, ["ZED"])
    assert lines(now["tables"][0])[0] == (["ZED"], got["tables"][0]["lines"][0]["score"])
    assert lines(now["tables"][0])[1:] == lines(got["tables"][0])[1:]
    rest = (now["tables"][1:], got["tables"][1:])
    if machine.name == "tbl":                           # the player's initials, wherever they stand
        rest = [[t for t in r if t["name"] != "Bowling High Scores"] for r in rest]
        assert lines(now["tables"][1])[0] == (["ZED"], 60)
    assert rest[0] == rest[1]
    assert (machine.held, machine.starts, machine.writable) == (0, 1, 0)
    assert not [n for n in _files(machine) if "padtmp" in n or "scores-" in n], "nothing of the change is left lying there"


def test_a_line_taken_out_moves_the_others_up_and_keeps_the_places(machine):
    got = H.read(machine)
    before = lines(got["tables"][0])
    now, _back = H.change(machine, got["stamp"], 0, 0)
    after = lines(now["tables"][0])
    assert after[:len(before) - 1] == before[1:] and len(after) == len(before)
    assert after[-1][1] <= after[-2][1] and after[-1][0][0].strip()
    if machine.name != "tbl":
        assert now["tables"][1:] == got["tables"][1:]


def test_a_champion_taken_out_is_the_games_own_again(machine):
    got = H.read(machine)
    at = next((n for n, t in enumerate(got["tables"]) if n and len(t["lines"]) == 1 and "Today" not in t["name"] and not t["lines"][0].get("fixed")), None)
    if at is None:
        pytest.skip("its champion has no line of a player here")
    if machine.name == "bof":
        machine.game = lambda text=GODOT: machine.put(_godot_path(), text)
    now, _back = H.change(machine, got["stamp"], at, 0)
    assert [t["name"] for t in now["tables"]] == [t["name"] for t in got["tables"]]
    assert "note" not in now
    assert lines(now["tables"][0]) == lines(got["tables"][0])
    if machine.name not in ("bof", "pb"):
        assert lines(now["tables"][at]) != lines(got["tables"][at])


def _godot_path():
    from pinball_decryptor.core.machine_care import BOF_USER
    return BOF_USER + "/app_userdata/GDCraze/user_data.cfg"


def test_scores_that_changed_since_they_were_read_are_left_alone(machine):
    before = _files(machine)
    with pytest.raises(machine_care.CareError, match="changed since"):
        H.change(machine, "another", 0, 0)
    after = {n: d for n, d in _files(machine).items()}
    assert after == before and machine.held == 0


def test_a_write_that_reads_back_wrong_is_taken_back(machine):
    before = _files(machine)
    got = H.read(machine)
    machine.garble = {"jjp": "misc/high_scores4", "pb": "nvram/alien.nvr", "bof": "user_data.cfg", "tbl": "database.db",
                      "ap": "game_user_data.yaml", "rick": "game_user_data.yaml", "halloween": "highscores.config",
                      "chainsaw": "highscores.tcm", "evil_dead": "highscores.json",
                      "beetlejuice": "beetlejuice_scores.json", "scooby": "settings.json"}[machine.name].replace("misc/", "")
    with pytest.raises(machine_care.CareError, match="as they were"):
        H.change(machine, got["stamp"], 0, 0, ["ZED"])
    assert _files(machine) == before and machine.writable == 0 and machine.held == 0


def test_a_cut_off_file_is_refused(machine):
    name, most = {"jjp": ("jjpe/perm/vf/misc/high_scores4", 1000), "pb": ("game/alien/nvram/alien.nvr", 5000),
                  "bof": (_godot_path().lstrip("/"), 120), "tbl": ("home/dp/game/1.15/database/database.db", 900),
                  "ap": ("game/local_config/game_user_data.yaml", 0), "rick": ("game/RickAndMorty/config/game_user_data.yaml", 0),
                  "halloween": ("game/highscores.config", 30), "chainsaw": ("game/audits/highscores.tcm", 30),
                  "evil_dead": ("game/audits/highscores.json", 90),
                  "beetlejuice": ("game/code/config/beetlejuice_scores.json", 90),
                  "scooby": ("game/code/config/settings.json", 90)}[machine.name]
    machine.put(name, machine.got(name)[:most])
    with pytest.raises(machine_care.CareError):
        H.read(machine)


# ------------------------------------------------------------------ one maker's own
def _made(box, name):
    kind, make = MAKES[name]
    m = box(kind)
    m.root.mkdir()
    make(m)
    return m


def test_a_jersey_jack_rename_brings_the_picture_along_and_keeps_the_rest_of_the_record(box):
    m = _made(box, "jjp")
    got = H.read(m)
    assert [t["name"] for t in got["tables"]] == ["High Scores", "Today's High Scores", "Boxing Champ", "Playagame Champ"]
    assert len(got["tables"][1]["lines"]) == 1, "the blank places of today's table are not scores"
    H.change(m, got["stamp"], 0, 0, ["ZED"])
    at = "/jjpe/perm/vf/misc/"
    assert m.got(at + "photos/hs/GC_000000005000ZED.png") == b"picture"
    record = m.got(at + "high_scores4")[:288]
    assert record[:128] == b"ZED".ljust(128, b"\0") and record[136:145] == b"own bytes"
    got = H.read(m)
    now, _back = H.change(m, got["stamp"], 1, 0)
    assert [t["name"] for t in now["tables"]] == ["High Scores", "Boxing Champ", "Playagame Champ"], "today's table is blank"


def test_a_jersey_jack_set_to_short_names_takes_three_letters(box):
    m = _made(box, "jjp")
    m.put("/jjpe/perm/vf/adj/hstdnamelen", bytes(8))
    assert H.read(m)["names"]["most"] == 3


def test_an_american_file_keeps_its_line_ends_and_password_and_drops_the_name_from_the_quick_picks(box):
    m = _made(box, "ap")
    got = H.read(m)
    assert [t["name"] for t in got["tables"]] == ["High Scores", "Needles Champ"]
    H.change(m, got["stamp"], 0, 0, ["NO"])
    text = m.got("/game/local_config/game_user_data.yaml")
    assert b"2019', inits: 'NO', score: 5000}\r\n" in text and b"Network: {password: not ours}\r\n" in text
    assert b"ANN LEE" not in text and text.count(b"\n") == text.count(b"\r\n")
    now, _back = H.change(m, H.read(m)["stamp"], 0, 0)
    assert lines(now["tables"][0]) == [(["OWA"], 900), (["NO"], 800)]


def test_an_american_game_with_a_folder_of_its_own_uses_that(box):
    m = _made(box, "ap")
    m.put("/game/local_config/houdiniGame/game_user_data.yaml", m.got("/game/local_config/game_user_data.yaml"))
    m.put("/game/local_config/houdiniGame/game_user_settings.yaml", "Machine: {Limit High Score to 3 Characters: 'On'}\n")
    got = H.read(m)
    assert got["names"]["most"] == 3
    H.change(m, got["stamp"], 0, 0, ["ZED"])
    assert b"ZED" in m.got("/game/local_config/houdiniGame/game_user_data.yaml")
    assert b"ZED" not in m.got("/game/local_config/game_user_data.yaml")


def test_rick_and_morty_keeps_both_copies_the_same_and_leaves_untouched_challenges_out(box):
    m = _made(box, "rick")
    got = H.read(m)
    assert [t["name"] for t in got["tables"]] == ["High Scores", "The Most Jerry"]
    H.change(m, got["stamp"], 0, 0)
    c = "/game/RickAndMorty/config/game_user_data.yaml"
    assert m.got(c) == m.got(c + ".bak")
    assert b"- inits: OWA\n  morty: a\n  score: 900\n- inits: 'OWB'\n  morty: 'b'\n  score: 800\n" in m.got(c)


def test_the_character_goes_with_the_score(box):
    m = _made(box, "scooby")
    got = H.read(m)
    assert got["tables"][1]["lines"][0]["shown"] == "1:05"
    H.change(m, got["stamp"], 0, 0)
    assert [x["character"] for x in json.loads(m.got("/game/code/config/settings.json"))["high_scores"]] == [1, 2, 3, 0, 4]


def test_times_are_shown_as_times(box):
    assert H.read(_made(box, "halloween"))["tables"][2]["lines"][0]["shown"] == "1:05.50"


def test_the_big_lebowski(box):
    m = _made(box, "tbl")
    got = H.read(m)
    assert lines(got["tables"][0]) == [(["ANN"], 5000000), (["THE"], 1000000), (["BOB"], 950000), (["NAM"], 900000), (["TDK"], 800000)]
    assert [bool(x.get("fixed")) for x in got["tables"][0]["lines"]] == [False, True, False, True, True]
    assert got["tables"][0]["lines"][0]["full"] == "Ann Lee"
    with pytest.raises(machine_care.CareError, match="Another player"):
        H.change(m, got["stamp"], 0, 0, ["BOB"])
    with pytest.raises(machine_care.CareError, match="own score"):
        H.change(m, got["stamp"], 0, 1)
    now, _back = H.change(m, got["stamp"], 1, 0)        # the bowling score goes, the game's score stays
    assert lines(now["tables"][1])[0] == (["THE"], 50) and now["tables"][0] == got["tables"][0]
    db = sqlite3.connect(str(m.root / "home/dp/game/1.15/database/database.db"))
    assert db.execute("SELECT count(*) FROM game_player").fetchone() == (5,), "the audits count the games"
    db.close()


def test_a_score_the_game_has_not_put_back_yet_is_said(box, monkeypatch):
    m = _made(box, "bof")
    m.game = None
    monkeypatch.setattr(H, "SETTLE", 0.1)
    got = H.read(m)
    now, _back = H.change(m, got["stamp"], 0, 0)
    assert "Read again" in now["note"] and len(now["tables"][0]["lines"]) == 1


def test_a_game_this_app_doesnt_know_is_said(box):
    m = _made(box, "halloween")
    _spooky(m, "another_game")
    with pytest.raises(machine_care.CareError, match="doesn't know this game"):
        H.read(m)


@pytest.mark.parametrize("text, rule, got", [
    ("ann lee", H.names(11, "A-Z ", ""), ["ANN LEE"]), ("toolongname", H.names(10, "A-Z ", ""), None),
    ("a.b", H.names(3, "A-Z .", "", least=3), ["A.B"]), ("ab", H.names(3, "A-Z .", "", least=3), None),
    ("a1", H.names(3, "A-Z ", ""), None), ("  ", H.names(3, "A-Z ", ""), None)])
def test_what_each_machine_takes(text, rule, got):
    assert H.typed(text, 1, rule) == got


def test_the_american_tab_lists_the_records_without_champ_in_their_key():
    text = ("ClassicHighScores:\n  - {inits: A, score: 9}\nFastestRace:\n  - {inits: B, score: 300}\n"
            "LastScoreData:\n  - {inits: C, score: 1}\nX_CHALLENGE:\n  - {inits: D, score: 1}\nRecentInits:\n  - 'E'\n")
    assert [s["label"] for s in ap_settings.parse_data(text)] == ["ClassicHighScores/1", "FastestRace/1"]


def test_every_byte_of_a_data_file_is_kept():
    text = "# a remark\nA:\n- {inits: X, score: 1}\n\nB: {x: 1,\n  y: 2}\nC:\n  - inits: Y\n    score: 2\nplain: 5"
    assert score_yaml.emit(score_yaml.parse(text)) == text


def test_every_maker_offered_has_its_part():
    import importlib
    for kind in H.MAKERS:
        part = importlib.import_module("pinball_decryptor.plugins.%s.machine_scores" % kind)
        assert part.Scores and part.WHERE
    assert not H.offered("cgc") and not H.offered("pedretti")


@pytest.mark.parametrize("game, said", [("GunsNRoses", "Guns N' Roses"), ("lab", "Jim Henson's Labyrinth"),
                                        ("tbl", "The Big Lebowski"), ("halloween_78", "Halloween"),
                                        ("alien", "Alien"), ("fallout_le", "Fallout LE")])
def test_the_page_says_the_games_title(game, said):
    from pinball_decryptor.webui.tabs.network import _game_name
    assert _game_name(game) == said


def test_two_undos_in_a_row_work_though_the_first_makes_the_folder_anew(box, monkeypatch):
    m = _made(box, "bof")
    folder = m.root / _godot_path().lstrip("/").rsplit("/", 1)[0]
    saves = {}

    def take(machine, *a, **k):
        name = "backup%d" % len(saves)
        saves[name] = machine.got(_godot_path())
        return {"path": name}

    def restore(machine, path):
        folder.rename(str(folder) + ".old%d" % len(saves))      # a new folder, as a restore makes one
        machine.put(_godot_path(), saves.pop(path))
    monkeypatch.setattr(machine_backups, "take", take)
    monkeypatch.setattr(machine_backups, "restored", lambda *a: None)
    monkeypatch.setattr(machine_care, "restore_settings", restore)
    first = H.read(m)
    one, back1 = H.change(m, first["stamp"], 0, 0, ["ZED"])
    _two, back2 = H.change(m, one["stamp"], 0, 0, ["YAK"])
    assert lines(H.undo(m, back2, [back1])["tables"][0])[0][0] == ["ZED"]
    assert H.undo(m, back1)["stamp"] == first["stamp"]


@pytest.mark.parametrize("assets", [False, True])
@pytest.mark.parametrize("name, file", [("beetlejuice", "beetlejuice_scores.json"), ("scooby", "settings.json")])
def test_the_scores_are_in_the_backup_whatever_the_folders(box, name, file, assets):
    m = _made(box, name)
    if assets:
        (m.root / "game/code/assets").mkdir()
    _rc, said = m.sh("cd /game/.. && " + machine_care.SPK_PATHS + '; echo "$L"')
    assert "game/code/config" + ("/" + file if assets else "") in said.split()


def test_a_shipped_settings_file_stays_out_of_the_backup(box):
    m = _made(box, "halloween")
    m.put("/game/code/config/settings.json", "{}")
    (m.root / "game/code/assets").mkdir()
    _rc, said = m.sh("cd /game/.. && " + machine_care.SPK_PATHS + '; echo "$L"')
    assert "settings.json" not in said
