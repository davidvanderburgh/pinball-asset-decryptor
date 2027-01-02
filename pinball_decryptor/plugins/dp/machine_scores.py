"""The Big Lebowski's high score tables over remote access (PAD-2798).

The game keeps no tables: each time it shows one it asks its database (SQLite) for the best games with a player's profile,
together with five lines of its own that are in the program.  So a line taken out is a game marked deleted, as the
machine's own menu marks them, and initials are the profile's.  The games stay in the audits.
"""
import contextlib
import os
import sqlite3
import tempfile
import time

from ...core import machine_scores, score_files
from ...core.machine_care import DP_DIR

WHERE = DP_DIR + '; readlink -f "$G"'

DB = "database.db"
_FOLDER = '{ %s; cd "$G/database"; }' % DP_DIR
#: the game was ended while it saved: what reads the database next puts it right
_MEND = ("python3 -c \"import sqlite3; sqlite3.connect('%s').execute('select count(*) from game').fetchall()\" "
         ">/dev/null 2>&1 || sqlite3 %s 'select count(*) from game' >/dev/null 2>&1; echo" % (DB, DB))

_NAMES = ("THE", "NAM", "TDK", "DUD", "SMK")
#: the game's own lines, by its setting for how hard they are (1 to 5)
_LEVEL = 177
_SCORES = ((1000000, 900000, 800000, 700000, 600000), (7500000, 6000000, 5000000, 4000000, 3000000),
           (20000000, 17500000, 15000000, 12500000, 10000000), (50000000, 45000000, 40000000, 35000000, 30000000),
           (100000000, 90000000, 80000000, 70000000, 60000000))
_BOWLING = ((50, 40, 30, 20, 10), (100, 90, 80, 70, 60), (150, 140, 130, 120, 110), (200, 190, 180, 170, 150),
            (275, 250, 240, 230, 220))
#: name, the column, which games, how many lines, the game's own lines at each level
_TABLES = (
    ("High Scores", "score", ("regular", "tournament"), 5, [list(zip(_NAMES, s)) for s in _SCORES]),
    ("Bowling High Scores", "bowling_score", ("regular", "tournament"), 5, [list(zip(_NAMES, s)) for s in _BOWLING]),
    ("Bowling Loop Champion", "bowling_loops", ("regular", "tournament"), 1, [[("NAM", n)] for n in (5, 10, 25, 50, 100)]),
    ("The Dude Abides Challenge Champion", "score", ("wizard",), 1,
     [[("DUD", n * 1000000)] for n in (1, 5, 10, 50, 100)]),
    ("Bowling Challenge Champion", "bowling_score", ("bowling",), 1, [[("THE", s[0])] for s in _BOWLING]))


class Scores(machine_scores.Tables):
    names = machine_scores.names(3, "A-Z .", "Type 3 letters. A space in the middle and dots work too.", least=3)
    says = {"rename": "These are the player's own initials: every score of this player gets them, and their profile.",
            "remove": "The scores below it move up. Removing a line in High Scores also removes the bowling scores of that game.",
            "remove_one": "The next best score takes its place."}

    def __init__(self, machine, title, say=None):
        super().__init__()
        self.title = title
        words, journal = "%s %s-journal" % (DB, DB), DB + "-journal"
        for _try in range(4):
            self.was = score_files.fetch(machine, _FOLDER, words)
            if journal not in self.was:
                break
            time.sleep(1)
        else:
            machine.sh("%s && { %s; }" % (_FOLDER, _MEND), timeout=60)
            self.was = score_files.fetch(machine, _FOLDER, words)
            if journal in self.was:
                raise score_files.error("The game is saving its scores. Try again in a minute.")
        self.raw = self.was.get(DB)
        if not self.raw:
            raise score_files.error("This machine has no saved scores yet. Let the game start once, then try again.")
        try:
            with self._open() as db:
                self.board = self._read(db)
        except sqlite3.Error:
            raise score_files.error("This app can't read this machine's score database.") from None

    @contextlib.contextmanager
    def _open(self):
        """The database, in a file of its own on this computer; what was changed is in ``self.raw`` after."""
        with tempfile.TemporaryDirectory(prefix="pad-scores-") as d:
            path = os.path.join(d, DB)
            with open(path, "wb") as f:
                f.write(self.raw)
            db = sqlite3.connect(path)
            try:
                yield db
                db.commit()
            finally:
                db.close()
            with open(path, "rb") as f:
                self.raw = f.read()

    def _read(self, db):
        """``[(name, column, [(the game's number or None, initials, the profile's name, score)])]``"""
        have = {r[1] for r in db.execute("PRAGMA table_info(game_player)")}
        if not {"id", "player_id", "score", "finished", "created", "deleted", "mode"} <= have:
            raise score_files.error("This game version is too old for this. Update the machine's game first.")
        level = db.execute("SELECT value FROM setting WHERE id=?", (_LEVEL,)).fetchone()
        level = min(max(int(level[0]), 1), 5) if level and str(level[0]).isdigit() else 3
        out = []
        for name, column, modes, most, own in _TABLES:
            if column not in have:
                continue
            rows = db.execute(
                "SELECT g.id, p.initials, trim(ifnull(p.firstname,'')||' '||ifnull(p.lastname,'')), g.%s, g.created "
                "FROM game_player g JOIN player p ON p.id=g.player_id WHERE g.finished=1 AND g.deleted=0 "
                "AND g.%s IS NOT NULL AND g.mode IN (%s)" % (column, column, ",".join("?" * len(modes))), modes).fetchall()
            rows += [(None, who, "", score, "1998-05-14") for who, score in own[level - 1]]
            rows.sort(key=lambda r: r[4] or "")
            rows.sort(key=lambda r: r[3], reverse=True)
            out.append((name, column, [r[:4] for r in rows[:most]]))
        return out

    def tables(self):
        return [(name, [([who or ""], score, n is None, {"fixed": True} if n is None else {"full": full} if full else {})
                        for n, who, full, score in rows]) for name, _c, rows in self.board]

    def _game(self, table, line):
        _name, column, rows = self.board[table]
        if rows[line][0] is None:
            raise score_files.error("This is the game's own score. It can't be changed.")
        return rows[line][0], column

    def rename(self, table, line, initials):
        n, _column = self._game(table, line)
        if len(initials[0].strip()) < 3:
            raise score_files.error("The machine takes exactly 3 letters, with no space at either end.")
        with self._open() as db:
            player = db.execute("SELECT player_id FROM game_player WHERE id=?", (n,)).fetchone()[0]
            if db.execute("SELECT 1 FROM player WHERE upper(initials)=? AND id<>?", (initials[0], player)).fetchone():
                raise score_files.error("Another player on this machine has the initials %s. Pick others." % initials[0])
            # the line shows the name as well, where the profile has one
            db.execute("UPDATE player SET initials=?, firstname='', lastname='' WHERE id=?", (initials[0], player))

    def remove(self, table, line):
        n, column = self._game(table, line)
        with self._open() as db:
            # a bowling score goes alone, the game's own score stays in its table
            db.execute("UPDATE game_player SET %s WHERE id=?" % ("deleted=1" if column == "score" else column + "=NULL"), (n,))

    def write(self, machine):
        with self._open() as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise score_files.error("The changed scores did not check out. Nothing was changed.")
        score_files.write(machine, _FOLDER, {DB: self.raw}, self.was)
