"""A Spike 2 machine's high score tables over remote access (PAD-2715): Stern's part of :mod:`...core.machine_scores`.

The tables are in the game's settings folder (:mod:`.score_store`), their names and factory lines in the game program.
The program is fetched once a build and what it says is kept on this computer by the program's SHA1."""
import hashlib
import json
import os
import re
import zlib

from . import score_store
from .saved_settings import COPY, LIVE, Saved

#: a program is at most this big (Rush: 182 MB)
_MOST = 512 << 20


def _error(text):
    from ...core.machine_care import CareError
    return CareError(text)


def _raw(machine, command, timeout, **kw):
    from ...core import machine_screen
    return machine_screen._bytes_of(machine, command, timeout, **kw)


def _cache(digest):
    from ...core import machine_backups
    return os.path.join(os.path.dirname(machine_backups.root()), "machine_scores", digest + ".json")


def board(machine, title, say=None):
    """:func:`.score_store.program_board` of the game on *machine*."""
    from ...core import machine_care
    from ...core.atomic_file import write_json_atomic
    digest = machine_care._sh(machine, "sha1sum /games/%s/game" % title, 120).split(" ")[0].strip()
    if not re.match(r"^[0-9a-f]{40}$", digest):
        raise _error("The game program was not found on the machine.")
    path = _cache(digest)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    if say:
        say("Learning this game's score tables (once for each game version)")
    try:
        program = zlib.decompressobj(31).decompress(_raw(machine, "gzip -c /games/%s/game" % title, 300, most=_MOST), _MOST)
    except zlib.error:
        program = b""
    if hashlib.sha1(program).hexdigest() != digest:
        raise _error("The game program did not arrive whole. Try again.")
    try:
        got = score_store.program_board(program, title)
    except ValueError:
        raise _error("This app doesn't know this game version's score tables.") from None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_json_atomic(path, got)
    return got


class Scores:
    """The score tables of the game on *machine*, read now."""

    def __init__(self, machine, title, say=None):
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
        """``[(name, [([initials of each player], score, the game's own line?)])]``"""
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
