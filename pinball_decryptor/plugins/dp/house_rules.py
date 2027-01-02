"""The settings house rules switch on The Big Lebowski (PAD-2815): Dutch Pinball's part of :mod:`...core.house_rules`.

The game keeps them in the table ``setting`` of its SQLite file, as text, beside its audits, players and scores.  PAD fetches
the file, changes the rows in a copy and puts that in its place; a journal the game left is used up on the way and goes."""
import contextlib
import os
import sqlite3
import tempfile

from ...core import live_settings as L

#: setting: the row's number and its title, which both have to be right
ROWS = {"balls": (1, "Balls per game"), "extra_balls": (123, "Max E.B. Total"), "ball_save": (4, "Ball saver length"),
        "tilt_warnings": (2, "Tilt warnings"), "volume": (5, "Master volume"), "free_play": (85, "Free play"),
        "competition": (122, "Tournament Mode")}
_IDS = ",".join(str(i) for i, _t in ROWS.values())


@contextlib.contextmanager
def _open(files):
    """The database of *files* (``{path: bytes}``: it and its journal) in a folder of its own."""
    with tempfile.TemporaryDirectory(prefix="pad-rules-") as folder:
        for path, raw in files.items():
            with open(os.path.join(folder, path.rsplit("/", 1)[1]), "wb") as f:
                f.write(raw)
        con = sqlite3.connect(os.path.join(folder, "database.db"))
        try:
            yield con, os.path.join(folder, "database.db")
        finally:
            con.close()


class Rules(L.FileRules):
    FIND = ('D="/home/dp/game/$(cat /home/dp/game/version)/database/database.db"; '
            'for f in "$D" "$D-journal" "$D-wal"; do echo "$f"; done')

    def read(self, data):
        try:
            with _open(data) as (con, _path):
                if con.execute("pragma integrity_check").fetchone()[0] != "ok":
                    raise ValueError("the game's file is damaged")
                rows = {i: (t, o, v) for i, t, o, v in con.execute("select id, title, options, value from setting")}
        except sqlite3.Error:
            raise ValueError("the game's file is damaged") from None
        knobs = {}
        for setting, (number, title) in ROWS.items():
            got_title, options, value = rows.get(number, ("", "", ""))
            if got_title != title:
                continue
            if options.startswith("1,0;"):
                knobs[setting] = L.Knob(L.flag("0", "1"), value)
                continue
            low, high = (int(n) for n in options.split(","))
            steps = (L.volumes if setting == "volume" else L.numbers)(low, high)
            knobs[setting] = L.Knob(steps, int(value))
        return knobs

    def _new(self):
        db = self.files.paths[0]
        change = [(str(k.at), ROWS[s][0]) for s, k in self.knobs.items() if k.at != k.was]
        if not change:
            return dict(self.files.data)
        with _open(self.files.data) as (con, path):
            with con:
                con.executemany("update setting set value = ? where id = ?", change)
            con.execute("pragma journal_mode = delete")
            con.close()
            with open(path, "rb") as f:
                return {db: f.read()}

    def scores(self):
        """Every row of every table, without the seven values."""
        with _open(self._new()) as (con, _path):
            lines = []
            for name, in con.execute("select name from sqlite_master where type = 'table' order by name").fetchall():
                kept = ("select id, title, options, case when id in (%s) then '' else value end from setting" % _IDS
                        if name == "setting" else 'select * from "%s"' % name)
                lines += ["%s %r" % (name, row) for row in con.execute(kept + " order by rowid")]
        return "\n".join(lines).encode("utf-8", "replace")

    def write(self, machine):
        new = self._new()
        if new != self.files.data:
            self.files.write(machine, new, [p for p in self.files.paths if p not in new])
