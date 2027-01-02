"""The high score tables of a game made with Godot, over remote access (PAD-2798): Barrels of Fun's Labyrinth and Dune,
Spooky's Looney Tunes, which share their score code.

``app_userdata/<game>/user_data.cfg`` is Godot's ConfigFile text, with a twin ``user_data_backup.cfg``.  Each place of a
table is a dictionary in a section of its own kind of table::

    [classic_scores]

    grand_champ={
    "inits": "WITCH",
    "key": "score",
    "score": 5025370,
    "title": "GRAND CHAMP"
    }

Only the bytes of the values that change are replaced.  The game knows its own lines: as it starts it puts the one of a
place that is not in the file there, and saves the file, so the last place of a table a line was taken from is left out.
"""
import re

from . import machine_scores, score_files

FILE, TWIN = "user_data.cfg", "user_data_backup.cfg"
_BLOCK = re.compile(rb'^\[(\w+)\]$|^(\w+)=\{\n(.*?)^\}\n', re.M | re.S)
_FIELD = re.compile(rb'^"(\w+)": (.*?),?$', re.M)
_RANKED = re.compile(r"^(?:grand_champ|high_score(\d+))$")
#: what belongs to the place; the rest is the player's and moves with the score
_PLACE = ("title", "key", "lower_is_better", "disabled")
#: a section that is not a table: the scores of the last game
_NOT = ("last_scores",)


def parse(raw):
    """``{(section, place): ({field: (start, end) of its value}, (start, end) of the whole place)}``"""
    out, section = {}, ""
    for m in _BLOCK.finditer(raw):
        if m[1]:
            section = m[1].decode()
            continue
        fields = {f[1].decode(): (m.start(3) + f.start(2), m.start(3) + f.end(2)) for f in _FIELD.finditer(m[3])}
        out[section, m[2].decode()] = fields, m.span()
    return out


def _string(raw):
    if raw[:1] != b'"' or raw[-1:] != b'"':
        raise ValueError("a name is not text")
    return re.sub(r'\\(.)', r'\1', raw[1:-1].decode("utf-8"))


def _text(text):
    return b'"' + text.replace("\\", "\\\\").replace('"', '\\"').encode("utf-8") + b'"'


def clock(ms):
    """A time in milliseconds as a player reads it: ``10:00.00``."""
    return "%d:%02d.%02d" % (ms // 60000, ms // 1000 % 60, ms // 10 % 100)


class GodotScores(machine_scores.Tables):
    """The tables in *folder* (shell that goes to the game's user folder)."""

    names = machine_scores.names(10, "A-Z ", "Type 1 to 10 letters. Spaces work too.")

    def __init__(self, machine, title, folder):
        super().__init__()
        self.title, self.folder = title, folder
        self.was = score_files.fetch(machine, folder, "%s %s" % (FILE, TWIN))
        if FILE not in self.was:
            raise score_files.error("This machine has no saved scores yet. Let the game start once, then try again.")
        self.raw = self.was[FILE]
        try:
            self._read()
        except (ValueError, KeyError) as e:
            raise score_files.error("This app can't read this machine's score tables (%s)." % e) from None

    def _read(self):
        self.places = parse(self.raw)
        if self.raw.count(b"={\n") != len(self.places) or not any(s == "classic_scores" for s, _p in self.places):
            raise ValueError("the score file is cut short")
        ladders, single = {}, []
        for (section, place), (fields, _span) in self.places.items():
            if section in _NOT or not {"inits", "score"} <= set(fields):
                continue
            m = _RANKED.match(place)
            if m:
                ladders.setdefault(section, []).append((int(m[1] or 0), (section, place)))
            else:
                single.append((self._value((section, place), "title", place), [(section, place)]))
        # the game puts a place that was missing at the end of its section, so the file's own order says nothing
        self.ladders = [("HIGH SCORES" if s == "classic_scores" else s.replace("_scores", "").replace("_", " ").upper(),
                         [p for _n, p in sorted(places)]) for s, places in ladders.items()] + sorted(single)
        self.tables()

    def _bytes(self, place, field):
        a, b = self.places[place][0][field]
        return self.raw[a:b]

    def _value(self, place, field, other=""):
        return _string(self._bytes(place, field)) if field in self.places[place][0] else other

    def _timed(self, place):
        fields = self.places[place][0]
        return ("lower_is_better" in fields and self._bytes(place, "lower_is_better") == b"true"
                or self._value(place, "key").endswith(("_speed", "_split")))

    def tables(self):
        out = []
        for name, places in self.ladders:
            lines = []
            for p in places:
                score = int(self._bytes(p, "score"))
                lines.append(([self._value(p, "inits")], score, False, *([{"shown": clock(score)}] if self._timed(p) else [])))
            out.append((name, lines))
        return out

    def _splice(self, edits):
        for (a, b), new in sorted(edits, reverse=True):
            self.raw = self.raw[:a] + new + self.raw[b:]

    def rename(self, table, line, initials):
        self._splice([(self.places[self.ladders[table][1][line]][0]["inits"], _text(initials[0]))])

    def remove(self, table, line):
        name, places = self.ladders[table]
        edits = []
        for to, src in zip(places[line:], places[line + 1:]):
            into, out = self.places[to][0], self.places[src][0]
            edits += [(into[f], self._bytes(src, f)) for f in into if f in out and f not in _PLACE]
        edits.append((self.places[places[-1]][1], b""))
        self._splice(edits)
        self.short[name] = sum(len(p) for n, p in self.ladders if n == name)

    def write(self, machine):
        # the game reads the twin when the file itself can't be read: both are the same, as the game leaves them
        score_files.write(machine, self.folder, {FILE: self.raw, TWIN: self.raw}, self.was, like={TWIN: FILE})
