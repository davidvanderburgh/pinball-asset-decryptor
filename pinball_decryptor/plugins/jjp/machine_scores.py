"""A Jersey Jack machine's high score tables over remote access (PAD-2798).

``/jjpe/perm/vf/misc`` has ``high_scores<n>`` (nine lines), ``today_high_scores<n>`` and a file for each champion, all
plain records: a name that ends in a zero, a 64-bit score, then bytes of the game's own.  The scores a fresh table gets
are settings (``vf/adj/hstd*backup``).  The game writes a champion's file itself when there is none.
"""
import json
import re
import shlex
import struct

from ...core import machine_scores, score_files
from .settings import CHAMP, HS_TABLE, _champ_names, _display

MISC = "/jjpe/perm/vf/misc"
WHERE = "ls -di /jjpe/perm 2>/dev/null"

_TODAY = re.compile(r"^today_high_scores\d*$")
_WORDS = ("misc/high_scores* misc/today_high_scores* misc/*champ* adj/hstdchampbackup adj/hstd[1-8]backup adj/hstdnamelen "
          "info/adj_info.json")
#: the name both games whose own table could be read have on its last line; a game's own names are locked in its program
_LAST = "JERSEY JACK"


def _layout(name, size):
    """``(record, name field)`` of a score file, or None when it is not one this app knows."""
    if HS_TABLE.match(name):
        got = 288, 128
    elif _TODAY.match(name):
        got = 296, 128
    elif CHAMP.match(name) and size in (24, 288):
        got = (24, 16) if size == 24 else (288, 128)
    else:
        return None
    return got if size and not size % got[0] else None


class _File:
    def __init__(self, name, data, layout):
        self.name, (size, self.wide) = name, layout
        self.records = [data[i:i + size] for i in range(0, len(data), size)]

    def line(self, n):
        r = self.records[n]
        return r[:self.wide].split(b"\0")[0].decode("latin-1"), struct.unpack_from("<q", r, self.wide)[0]

    def put(self, n, name=None, score=None):
        r = self.records[n]
        if name is not None:                        # what an older, longer name left behind goes too
            r = name.encode("ascii").ljust(self.wide, b"\0") + r[self.wide:]
        if score is not None:
            r = r[:self.wide] + struct.pack("<q", score) + r[self.wide + 8:]
        self.records[n] = r


class Scores(machine_scores.Tables):
    def __init__(self, machine, title, say=None):
        super().__init__()
        self.title, self.machine = title, machine
        got = score_files.fetch(machine, "cd /jjpe/perm/vf", _WORDS)
        self.was = {n[5:]: d for n, d in got.items() if n.startswith("misc/")}
        self.new = {}                               # pictures, and the champions' files that go
        adj = {n[4:]: int.from_bytes(d[:8], "little", signed=True) for n, d in got.items() if n.startswith("adj/")}
        self.own = [adj.get("hstdchampbackup")] + [adj.get("hstd%dbackup" % n) for n in range(1, 9)]
        most = 3 if adj.get("hstdnamelen") == 0 else 11
        self.names = machine_scores.names(most, "A-Z0-9 .'&!?-",
                                          "Type 1 to %d letters or digits. A space and . ' & ! ? - work too." % most)
        try:
            champs = _champ_names(json.loads(got.get("info/adj_info.json", b"{}").decode("utf-8", "replace")))
        except (ValueError, AttributeError):
            champs = {}
        files = [_File(n, d, _layout(n, len(d))) for n, d in self.was.items() if _layout(n, len(d))]
        main = [f for f in files if HS_TABLE.match(f.name)]
        if len(main) != 1:
            raise score_files.error("This app can't read this machine's score tables (%s)."
                                    % ("the score file is not whole" if any(map(HS_TABLE.match, self.was)) else
                                       "there is no score file. Let the game start once, then try again"))
        today = [f for f in files if _TODAY.match(f.name)]
        rest = sorted((_display(f.name, 0, champs), f.name, f) for f in files if f not in main + today)
        self.board = ([("High Scores", main[0])] + [("Today's High Scores", f) for f in today]
                      + [(name, f) for name, _n, f in rest])

    def _filled(self, f):
        """The places with a score; today's table starts out blank."""
        return [n for n in range(len(f.records)) if not _TODAY.match(f.name) or f.line(n)[0].strip() or f.line(n)[1]]

    def tables(self):
        out = []
        for name, f in self.board:
            ladder = HS_TABLE.match(f.name)
            lines = [([who.strip()], score, bool(ladder) and score in self.own)
                     for who, score in map(f.line, self._filled(f))]
            if lines:
                out.append((name, lines))
        return out

    def _picked(self, table):
        return [(name, f) for name, f in self.board if self._filled(f)][table]

    def rename(self, table, line, initials):
        _name, f = self._picked(table)
        at = self._filled(f)[line]
        old, score = f.line(at)
        f.put(at, name=initials[0])
        # the picture a player took is found by score and name.  The old one stays: today's table may show it as well
        end, to = "%012d%s.png" % (score, old), "%012d%s.png" % (score, initials[0])
        if "/" not in old and score >= 0:
            for path, data in score_files.fetch(self.machine, "cd " + MISC, "photos/*/*" + shlex.quote(end)).items():
                new = path[:-len(end)] + to
                self.was.setdefault(path, data)
                self.new[new] = path, data

    def remove(self, table, line):
        name, f = self._picked(table)
        at = self._filled(f)[line]
        if not HS_TABLE.match(f.name) and not _TODAY.match(f.name):
            self.new[f.name] = None, None
            f.records = []
            self.short[name] = sum(len(self._filled(g)) or 1 for n, g in self.board if n == name)
            return
        gone = f.records.pop(at)
        f.records.append(bytes(len(gone)))
        last = len(f.records) - 1
        if _TODAY.match(f.name):
            f.put(last, name=" ")
            return
        above = [f.line(n)[1] for n in range(last)]
        own = self.own[last] if last < len(self.own) else None
        if own is None:
            own = above[-1]
        # the line may still be there, or be the one that goes
        who = next((r[:f.wide].split(b"\0")[0].decode("latin-1") for r in [gone, *f.records[:last]]
                    if struct.unpack_from("<q", r, f.wide)[0] == own), _LAST)
        f.put(last, name=who, score=score_files.last_line(own, above))

    def write(self, machine):
        changes = {f.name: b"".join(f.records) for _name, f in self.board if f.records}
        changes.update((n, data) for n, (_like, data) in self.new.items())
        score_files.write(machine, "cd " + MISC, changes, self.was, like={n: like for n, (like, _d) in self.new.items()})
