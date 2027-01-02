"""A Spooky machine's high score tables over remote access (PAD-2798).  Each family of titles has a score file of its
own: text lines (Halloween, Ultraman, Texas Chainsaw), JSON (Evil Dead, Beetlejuice, Scooby-Doo), a SkeletonGame data file
(Rick and Morty, Alice Cooper) or Godot's (Looney Tunes).

The games write their own lines only when a file is missing or can't be read, and a file with too few lines stops some of
them, so a line taken out is replaced by the game's own here.  Those are in the program, so they are listed below.
"""
import json
import re

from ...core import machine_scores, score_files
from ...core.godot_scores import GodotScores, clock
from ...core.score_yaml import YamlScores
from .settings import parse_scores

#: whose scores lie in /game on a card with both Halloween and Ultraman
WHERE = "cat /game/pad/home_owner 2>/dev/null"

_LETTERS = "Type 1 to %d letters. Spaces work too."
_UNKNOWN = "This app can't read this machine's score tables (the score file is not whole)."


def _ms(text):
    h, m, s = text.split(":")
    return round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)


class _Places(machine_scores.Tables):
    """Tables whose every place is a few values in a list or a dict: ``self.board`` is ``[(name, [[(container, key),
    ..], ..], [the game's own values, ..])]``, the name first, then the score, then what else goes with the player."""

    FOLDER, FILES = "", ()
    pad = 0                                         # a name is filled with spaces up to this

    def __init__(self, machine, title, say=None):
        super().__init__()
        self.title, self.machine = title, machine
        self.was = score_files.fetch(machine, "cd " + self.FOLDER, " ".join(self.FILES))
        if any(not self.was.get(f) for f in self.FILES):
            raise score_files.error("This machine has no saved scores yet. Let the game start once, then try again.")
        try:
            self.board = self.read({f: self.was[f].decode("utf-8") for f in self.FILES})
            whole = self.dump() == {f: self.was[f] for f in self.FILES}
            self.tables()
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            whole = False
        if not whole:
            raise score_files.error(_UNKNOWN)

    def read(self, text):
        raise NotImplementedError

    def dump(self):
        """``{file: bytes}`` of what :meth:`read` took apart."""
        raise NotImplementedError

    def score(self, table, values):
        """``(number, words or None)``"""
        return int(values[1]), None

    def tables(self):
        out = []
        for n, (name, places, own) in enumerate(self.board):
            lines = []
            for place in places:
                values = [c[k] for c, k in place]
                score, words = self.score(n, values)
                lines.append(([values[0].strip()], score, tuple(values) in own, *([{"shown": words}] if words else [])))
            out.append((name, lines))
        return out

    def rename(self, table, line, initials):
        where, key = self.board[table][1][line][0]
        where[key] = initials[0].ljust(self.pad)

    def remove(self, table, line):
        _name, places, own = self.board[table]
        if not own:
            raise score_files.error("This app doesn't know what the game puts in that place. Change its initials instead.")
        rows = [[c[k] for c, k in place] for place in places]
        del rows[line]
        last = list(own[min(len(rows), len(own) - 1)])
        if rows:
            last[1] = type(last[1])(score_files.last_line(int(last[1]), [int(r[1]) for r in rows]))
        for place, values in zip(places, rows + [last]):
            for (c, k), value in zip(place, values):
                c[k] = value

    def write(self, machine):
        new = self.dump()
        score_files.write(machine, "cd " + self.FOLDER, {f: b for f, b in new.items() if b != self.was[f]}, self.was)


def _one_line(name):
    return " ".join(name.split())


class _Text(_Places):
    """``[CLASSIC]`` with six names and scores, the last scores, then ``[MODE]`` blocks of key, name and data."""

    def read(self, text):
        self.lines = L = text[self.FILES[0]].split("\n")
        first = L.index("[CLASSIC]") + 1
        if L[first + 12] != "[LAST SCORES]":
            raise ValueError
        modes = [n for n, line in enumerate(L) if line == "[MODE]"]
        return ([("High Scores", [[(L, first + 2 * n), (L, first + 2 * n + 1)] for n in range(6)], self.classic())]
                + [row for n in modes for row in self.mode(L[n + 1], n + 2)])

    def dump(self):
        return {self.FILES[0]: "\n".join(self.lines).encode()}


#: Halloween's and Ultraman's champions: the game's number of each, its own name and its points, or a time
_VANITY = {
    1: ("PAT", 10000000), 2: ("LAK", "00:00:40.0"), 3: ("WEW", 10000000), 4: ("BMN", 10000000), 5: ("FM ", "00:00:40.0"),
    6: ("EMR", 10000000), 8: ("BUG", 10000000), 9: ("DAD", 10000000), 10: ("PAT", 10000000), 11: ("JYM", 10000000),
    12: ("GOB", "00:02:00.0"), 13: ("KAL", 10000000), 14: ("JAC", 5000000), 15: ("CON", 10000000), 16: ("RIL", 10000000),
    17: ("FUN", 10000000), 18: ("KYL", 10000000), 19: ("LRP", 10000000), 20: ("PUP", "00:15:00.0"), 21: ("RD ", 20),
    22: ("MAT", 5),
    23: ("LAK", 5000000), 24: ("MAT", "00:00:40.0"), 25: ("WEW", 10000000), 26: ("BMN", 10000000),
    27: ("FM ", "00:00:40.0"), 28: ("EMR", 10000000), 29: ("DJA", 10000000), 30: ("BUG", 10000000), 31: ("DAD", 10000000),
    32: ("PAT", 10000000), 33: ("KAL", 10000000), 34: ("JYM", 10000000), 35: ("BUG", 6), 36: ("BIL", 10000000),
    37: ("CON", 10000000), 38: ("RIL", 10000000), 39: ("FUN", 10000000), 40: ("KYL", 10000000), 41: ("LRP", 10000000),
    42: ("PUP", "00:15:00.0"), 43: ("MAT", 5), 44: ("RD ", 20)}


class _Halloween(_Text):
    FOLDER, FILES = "/game", ("highscores.config",)
    OWN = "default_highscores.config"
    names = machine_scores.names(3, "A-Z ", _LETTERS % 3)

    def classic(self):
        got = score_files.fetch(self.machine, "cd /game/code/config", self.OWN).get(self.OWN, b"")
        return [(s["initials"], str(s["score"])) for s in parse_scores(got.decode("utf-8", "replace"))]

    def mode(self, key, at):
        if not key.endswith("Vanity"):                  # a mode's best time, with nobody's name
            return []
        self.awards, self.awards_at = json.loads(self.lines[at + 1]), at + 1
        out = []
        for a in self.awards:
            who, what = _VANITY.get(a["AwardName"], (None, None))
            own = [(who, 0, what) if isinstance(what, str) else (who, what, "00:00:00.0")] if who else []
            out.append((_one_line(a["PrettyName"]), [[(a, "Initials"), (a, "PointsData"), (a, "TimeData")]], own))
        return out

    awards = None

    def dump(self):
        if self.awards is not None:
            self.lines[self.awards_at] = json.dumps(self.awards, ensure_ascii=False, separators=(",", ":"))
        return super().dump()

    def score(self, table, values):
        if table and not values[1] and _ms(values[2]):
            return _ms(values[2]), clock(_ms(values[2]))
        return super().score(table, values)


class _Chainsaw(_Text):
    FOLDER, FILES, pad = "/game/audits", ("highscores.tcm",), 6
    names = machine_scores.names(6, "A-Z ", _LETTERS % 6)
    MODES = {"COOK": "ADC", "HITCHHIKER": "ASL", "GRANDPA": "BCC", "GAS STATION": "BCS", "LEATHERFACE": "BNE",
             "WOODS CHASE": "CLC", "GRAVE ROBBING": "NOP", "DINNER": "CMX", "HOOK MULTIBALL": "CMY", "DOOR FRENZY": "DEC",
             "KIRK": "INC", "JERRY": "LDA", "FRANKLIN": "LDX", "PAM": "LSR", "NIGHT CHASE": "STA", "SALLY": "TXA",
             "THE FAMILY": "NOP"}

    def classic(self):
        return [("HILTON", "4000000"), ("BUD", "3500000"), ("CHUCK", "3000000"), ("GRADY", "2500000"), ("BUG", "1500000"),
                ("JAIME", "1000000")]

    def mode(self, key, at):
        own = self.MODES.get(key)
        return [("TOP " + key, [[(self.lines, at), (self.lines, at + 1)]], [(own, "5000000")] if own else [])]


class _EvilDead(_Places):
    FOLDER, FILES, pad = "/game/audits", ("highscores.json", "modehighscores.json"), 6
    names = machine_scores.names(6, "A-Z0-9 ", "Type 1 to 6 letters or digits. Spaces work too.")
    CLASSIC = [("HILTON", 60000000), ("BUD", 50000000), ("CHUCK", 40000000), ("GRADY", 30000000), ("BUG", 20000000),
               ("JAIME", 10000000)]
    MODES = {"Evil Awakens": "SAM", "Hacked to Bits": "ASL", "It Won't Let Us Leave": "BCC", "Undying Love": "BCS",
             "Chased By Evil": "ASH", "Hello Lover": "BNE", "Give Me Back My Hand": "CLC", "Evil Ash": "NOP",
             "Double Deadites": "CMX", "Deadite Frenzy": "ROR", "Boomstick Multiball": "CMY", "Cabin Multiball": "DEC",
             "Sanity Laughing": "LDA", "Cheryl Multiball": "LDX", "Henrietta Multiball": "LSR", "Video Mode": "POP",
             "Mirror Mirror": "PNG", "Kitchen Fight": "LDY", "Destroy the Book": "INC", "Kandarian Demon": "TXA",
             "Hero from the Sky": "BUD", "Delta 88": "CAR", "Hail to the King": "BUG", "Midnight Madness": "BEN"}

    def read(self, text):
        self.top, self.modes = (json.loads(text[f]) for f in self.FILES)
        if len(self.top) != len(self.CLASSIC):
            raise ValueError
        return ([("High Scores", [[(s, "playerName"), (s, "theScore")]
                                  for s in sorted(self.top, key=lambda s: s["scorePlace"])], self.CLASSIC)]
                + [("TOP " + s["modeName"].upper(), [[(s, "playerName"), (s, "theScore")]],
                    [(self.MODES[s["modeName"]], 10000000)] if s["modeName"] in self.MODES else []) for s in self.modes])

    def dump(self):
        return {f: json.dumps(j, ensure_ascii=False, indent=2).encode() for f, j in zip(self.FILES, (self.top, self.modes))}


class _Beetlejuice(_Places):
    FOLDER, FILES = "/game/code/config", ("beetlejuice_scores.json",)
    names = machine_scores.names(7, "A-Z ", _LETTERS % 7)
    CLASSIC = [("GARTH", "100000000"), ("POPPIE", "50000000"), ("REBEL", "33333300"), ("BARLOW", "25000000"),
               ("NEBULA", "20000000")]
    #: by the game's number of the mode
    MODES = {"-2": ("BUG", "10"), "-3": ("DJ", "20000000"), "-4": ("LUKE", "3"), "-5": ("AJ", "100"),
             **{mode: (who, "20000000") for mode, who in (
                 ("72", "KC"), ("29", "BRADY"), ("32", "CHRIS"), ("35", "XJH"), ("36", "TORY"), ("37", "ADAM"),
                 ("42", "BRAD"), ("43", "MRBOY"), ("38", "DON"), ("67", "LOSTSOUL"), ("68", "STANLEY"), ("55", "JUNO"),
                 ("56", "LYDIA"), ("40", "BUG"), ("41", "DJ"), ("39", "LUKE"))}}

    def read(self, text):
        self.all = a = json.loads(text[self.FILES[0]])
        out = [("High Scores", [[(a, "high_score_%d_name" % n), (a, "high_score_%d_score" % n)] for n in range(5)],
                self.CLASSIC)]
        for n in range(int(a["vanity_award_count"])):
            v = "vanity_award_%d_" % n
            own = self.MODES.get(a[v + "mode"])
            out.append((_one_line(a[v + "vanity_name"]), [[(a, v + "player_name"), (a, v + "score")]], [own] if own else []))
        return out

    def dump(self):
        return {self.FILES[0]: json.dumps(self.all, ensure_ascii=False, separators=(",", ":")).encode()}


class _Scooby(_Places):
    FOLDER, FILES = "/game/code/config", ("settings.json",)
    names = machine_scores.names(3, "A-Z ", _LETTERS % 3)
    #: name, points, which character they played
    CLASSIC = [("SHARONA  ", 900000, 2), ("EROS", 800000, 2), ("REX", 700000, 2), ("BUG", 600000, 3),
               ("SQUIRREL", 500000, 4)]
    AWARDS = {
        "CHARLIE THE ROBOT CHAMPION": ("CHARLIE", 300000, 5), "MINER 49ER CHAMPION": ("HANK", 300000, 7),
        "WITCH & ZOMBIE CHAMPION": ("ZEKE", 300000, 11), "SPACE KOOK CHAMPION": ("HENRY", 300000, 8),
        "BLACK KNIGHT CHAMPION": ("SSR", 300000, 10), "CREEPER CHAMPION": ("MR. C", 300000, 9),
        "CAPTAIN CUTLER CHAMPION": ("CAP", 300000, 6), "HIGHEST SANDWICH": ("SHAGGY", 5, 3),
        "FASTEST DAPHNE MODE": ("DAPHNE", 300, 0), "LONGEST SUCCESSFUL PLAN": ("FRED", 3, 1),
        "FASTEST SCOOBY MODE": ("SCOOBY", 300, 2), "FASTEST VELMA MODE": ("VELMA", 300, 4),
        "SCOOBY CHAMPION": ("SCOOBY", 500000, 2), "SHAGGY CHAMPION": ("SHAGGY", 500000, 3),
        "VELMA CHAMPION": ("VELMA", 500000, 4), "FRED CHAMPION": ("FRED", 500000, 1), "DAPHNE CHAMPION": ("DAPHNE", 500000, 0),
        "SCOOBY SNACK CHAMPION": ("SCOOBY", 20, 2), "LONGEST COMBO": ("FRED", 3, 1)}

    def read(self, text):
        self.all = json.loads(text[self.FILES[0]])
        out = [("High Scores", [[(s, "name"), (s, "value"), (s, "character")] for s in self.all["high_scores"]],
                self.CLASSIC)]
        for a in self.all["vanity_awards"]:
            name, who = _one_line(a["vanity_name"]), a["player_initials"]
            own = self.AWARDS.get(name)
            out.append((name, [[(who, "name"), (a, "stat"), (who, "character")]], [own] if own else []))
        return out

    def score(self, table, values):
        if self.board_name(table).startswith("FASTEST"):
            return values[1], "%d:%02d" % divmod(int(values[1]), 60)
        return super().score(table, values)

    def board_name(self, table):
        return self.board[table][0]

    def dump(self):
        return {self.FILES[0]: json.dumps(self.all, ensure_ascii=False, indent=2).encode()}


class _Looney(GodotScores):
    def __init__(self, machine, title, say=None):
        super().__init__(machine, title, 'cd "$(ls -d /home/*/.local/share/godot/app_userdata/GDToons '
                                         '/root/.local/share/godot/app_userdata/GDToons 2>/dev/null | head -n 1)"')


_DATA = "game_user_data.yaml"
_OWN = "game_default_data.yaml"


class _Rick(YamlScores):
    names = machine_scores.names(10, "A-Z .", "Type 1 to 10 letters. Spaces and dots work too.")
    TITLES = "custom_high_scores.yaml"

    def __init__(self, machine, title, say=None):
        folder = "cd /game/RickAndMorty/config"
        got = score_files.fetch(machine, folder, "%s %s" % (_OWN, self.TITLES))
        self._titles = {}
        key = None
        for line in got.get(self.TITLES, b"").decode("utf-8", "replace").splitlines():
            m = re.match(r"(\w+):\s*$", line)
            key = m[1] if m else key
            m = re.match(r"\s+titles:\s*\[\s*(?:'((?:[^']|'')*)'|\"([^\"]*)\")\s*\]", line)
            if m and key:
                self._titles[key] = (m[1] or m[2] or "").replace("''", "'")
        super().__init__(machine, title, folder, (_DATA, _DATA + ".bak"), got.get(_OWN, b""))

    def name_of(self, key):
        return "High Scores" if key == "ClassicHighScores" else self._titles.get(key) or key

    def wanted(self, key):                              # 473 more, one for each dimension of each adventure
        return not key.endswith("_CHALLENGE") or not self.at_factory(key)


class _Alice(YamlScores):
    names = machine_scores.names(6, "A-Z ", _LETTERS % 6)
    CO_OP = {"TeamCoOPScoreData": "TEAM COOP SCORE", "CoOPScoreData": "COOP SCORE",
             "1v3CoOPScoreData1": "1VS3 HEAD SCORE", "1v3CoOPScoreData2": "1VS3 TEAM SCORE"}

    def __init__(self, machine, title, say=None):
        folder = "cd /game/code/config"
        super().__init__(machine, title, folder, (_DATA, _DATA + ".bak"),
                         score_files.fetch(machine, folder, _OWN).get(_OWN, b""))

    def name_of(self, key):
        if key in self.CO_OP or key in ("ClassicHighScores", "ChopHighScoreData"):
            return self.CO_OP.get(key) or ("High Scores" if key[0:2] == "Cl" else "CHOP HOUSE")
        who = re.sub(r"(HighScore|Time)Data$", "", key)
        who = {"Pit": "PIT CREATURE", "BDB": "BILLION DOLLAR BABY"}.get(who, who.upper())
        return who + (" SPEED RUN" if key.endswith("TimeData") else " MODE")

    def words(self, key, score):
        return "%d:%02d" % divmod(int(score), 60) if key.endswith("TimeData") else None

    def padded(self, key, text):
        return text if key == "ClassicHighScores" else text.ljust(6)


TITLES = {"halloween_78": _Halloween, "ultraman": _Halloween, "texas_chainsaw": _Chainsaw, "evil_dead": _EvilDead,
          "beetlejuice": _Beetlejuice, "scooby_doo": _Scooby, "legends_of_tera": _Looney, "rick_and_morty": _Rick,
          "alice_cooper": _Alice}


def Scores(machine, title, say=None):
    if title not in TITLES:
        raise score_files.error("This app doesn't know this game's score tables.")
    return TITLES[title](machine, title, say)
