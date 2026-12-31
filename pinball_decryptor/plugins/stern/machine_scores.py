"""A Spike 2 machine's high score tables over remote access (PAD-2715): Stern's part of :mod:`...core.machine_scores`.

The tables are in the game's settings folder (:mod:`.score_store`), their names and factory lines in the game program.
The program is fetched once a build and what it says is kept on this computer by the program's SHA1."""
import hashlib
import io
import json
import os
import re
import tarfile
import zlib

from . import score_store
from .machine_settings import newest_generation

_TITLE = re.compile(r"^[A-Za-z0-9_.-]+$")
_STORES = ("LKRAM", "NVM")
_UP = "/data/pad-scores-%s"             # where a changed store lands before it is copied in under the old one's owner
#: how many generations of a store the game keeps
_KEEP = 3
#: a program is at most this big (Rush: 182 MB)
_MOST = 512 << 20

# each store's new generation takes the old one's owner and mode (cp -p).  Its .crc32 comes last: until then the game
# passes over it.  The live table (LKRAM) is written after its copy, so a power cut leaves the scores as they were
_WRITE = r"""
set -e
cd /data/nv/@T@
put() {
  cp -p "$1/$2" "$1/$3"; cat "/data/pad-scores-$1" > "$1/$3"; sync
  cp -p "$1/$2.crc32" "$1/$3.crc32"; cat "/data/pad-scores-$1.crc32" > "$1/$3.crc32"
}
@PUT@
sync
sha1sum @FILES@
"""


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
        if not _TITLE.match(title or ""):
            raise _error("The machine doesn't say which game it runs.")
        self.title = title
        raw = _raw(machine, "cd /data/nv/%s && tar cf - LKRAM NVM" % title, 60)
        files = {}
        try:
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                for m in t.getmembers():
                    if m.isfile():
                        files[m.name] = t.extractfile(m).read()
        except tarfile.TarError:
            raise _error("This machine has no saved scores yet. Let the game start once, then try again.") from None
        self.gens, data = {}, []
        for store in _STORES:
            names = [n.split("/")[1] for n in files if n.startswith(store + "/")]
            good = [n for n in names if n.isdigit()
                    and files.get("%s/%s.crc32" % (store, n)) == score_store.crc_of(files["%s/%s" % (store, n)])]
            gen = newest_generation(good)
            if gen is None:
                raise _error("This machine has no saved scores yet. Let the game start once, then try again.")
            self.gens[store] = (gen, sorted(n for n in names if n.isdigit()))
            data.append(files["%s/%s" % (store, gen)])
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
        """Save the changed tables as the game would: a new generation of each store.  Nothing is left of it when it
        did not read back as written.  The game must be held."""
        from ...core import machine_care
        want, put, files = {}, [], []
        for store, data in zip(_STORES, self.table.files()):
            old, names = self.gens[store]
            new = "%0*d" % (len(old), int(max(names, key=int)) + 1)
            put.insert(0, "put %s %s %s" % (store, old, new))           # the live table last
            for tail, content in (("", data), (".crc32", score_store.crc_of(data))):
                with machine.sftp.open(_UP % store + tail, "wb") as f:
                    f.write(content)
                name = "%s/%s%s" % (store, new, tail)
                files.append(name)
                want[name] = hashlib.sha1(content).hexdigest()
        script = _WRITE.replace("@T@", self.title).replace("@PUT@", "\n".join(put)).replace("@FILES@", " ".join(files))
        ok = False
        try:
            got = dict(reversed(line.split(None, 1)) for line in machine_care._sh(machine, script, 60).splitlines()
                       if len(line.split(None, 1)) == 2)
            ok = got == want
        finally:
            gone = files if not ok else ["%s/%s%s" % (s, n, tail) for s in _STORES
                                         for n in sorted(self.gens[s][1], key=int)[:-(_KEEP - 1)] for tail in ("", ".crc32")]
            machine_care._sh(machine, "cd /data/nv/%s && rm -f %s; rm -f /data/pad-scores-*; sync"
                             % (self.title, " ".join(gone) or "/data/pad-scores-none"), 30)
        if not ok:
            raise _error("The scores did not read back from the machine as written. They are as they were.")
