"""A Stern machine's high score tables over remote access: Stern's part of :mod:`...core.machine_scores` (PAD-2715
Spike 2, PAD-2798 Spike 3).

The tables are in the game's settings folder (:mod:`.score_store`), their names and factory lines in the game program.
The program is fetched once a build and what it says is kept on this computer by the program's SHA1."""
from ...core import machine_scores
from . import score_store
from .saved_settings import COPY, LIVE, Saved


def _error(text):
    from ...core.machine_care import CareError
    return CareError(text)


def _raw(machine, command, timeout, **kw):
    from ...core import machine_screen
    return machine_screen._bytes_of(machine, command, timeout, **kw)


def _cache(digest):
    from ...core import score_files
    return score_files.cache_path(digest)


def board(machine, title, say=None):
    """:func:`.score_store.program_board` of the game on *machine*."""
    from ...core import score_files
    return score_files.learn(machine, "/games/%s/game" % title, lambda data: score_store.program_board(data, title), say,
                             raw=_raw, cache=_cache)


#: the folder's own number; not stat, which Spike 3 doesn't have (PAD-2777)
WHERE = "ls -di /data/nv/@GAME@ 2>/dev/null"


class Scores(machine_scores.Tables):
    """The score tables of the game on *machine*, read now."""

    def __init__(self, machine, title, say=None):
        super().__init__()
        self.title = title
        self.saved = Saved(machine, title, "This machine has no saved scores yet. Let the game start once, then try again.")
        data = [self.saved.data[store] for store in (LIVE, COPY)]
        try:
            self.table = score_store.Table(*data)
        except score_store.StoreError as e:
            raise _error("This app can't read this machine's score tables (%s)." % e) from None
        said = board(machine, title, say)
        self.factory = {bytes.fromhex(k): v for k, v in score_store.factory(said, data[1]).items()}
        self.ladders = score_store.ladders(self.table.lines({bytes.fromhex(k): v[0] for k, v in said.items()}))

    def tables(self):
        out = []
        for name, lines in self.ladders:
            rows = []
            for players in lines:
                got = [self.table.line(i) for i in players]
                own = all(self.factory.get(self.table.keys[r.index]) == (r.initials, r.score) for r in got)
                rows.append(([r.initials for r in got], got[0].score, own))
            out.append((name, rows))
        return out

    def rename(self, table, line, initials):
        for i, text in zip(self.ladders[table][1][line], initials):
            self.table.rename(i, text)

    def remove(self, table, line):
        lines = self.ladders[table][1]
        own = [self.factory.get(self.table.keys[i]) for i in lines[-1]]
        if None in own:
            raise _error("This app doesn't know what the game puts in that place. Change its initials instead.")
        self.table.remove(lines, line, own)

    def write(self, machine):
        """Save the changed tables as the game would (:meth:`.saved_settings.Saved.write`).  The game must be held."""
        self.saved.write(machine, dict(zip((LIVE, COPY), self.table.files())),
                         "The scores did not read back from the machine as written. They are as they were.")
