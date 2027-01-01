"""A Stern machine's saved settings files over remote access: the newest good generation of each store, and a new one
written the way the game writes its own (PAD-2715's high scores, PAD-2777's house rules)."""
import hashlib
import io
import re
import tarfile

from .machine_settings import newest_generation
from .score_store import crc_of

LIVE, COPY = "LKRAM", "NVM"                # what the game plays from, and the copy a game update carries over
_TITLE = re.compile(r"^[A-Za-z0-9_.-]+$")
_UP = "/data/pad-scores-%s"             # where a changed store lands before it is copied in under the old one's owner
#: how many generations of a store the game keeps
_KEEP = 3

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


class Saved:
    """The stores of *title* on *machine*, read now.  *none* is said when there are none yet."""

    def __init__(self, machine, title, none):
        from ...core import machine_screen
        if not _TITLE.match(title or ""):
            raise _error("The machine doesn't say which game it runs.")
        self.title = title
        raw = machine_screen._bytes_of(machine, "cd /data/nv/%s && tar cf - %s %s" % (title, LIVE, COPY), 60)
        files = {}
        try:
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                for m in t.getmembers():
                    if m.isfile():
                        files[m.name] = t.extractfile(m).read()
        except tarfile.TarError:
            raise _error(none) from None
        self.gens, self.data = {}, {}
        for store in (LIVE, COPY):
            names = [n.split("/")[1] for n in files if n.startswith(store + "/")]
            good = [n for n in names if n.isdigit()
                    and files.get("%s/%s.crc32" % (store, n)) == crc_of(files["%s/%s" % (store, n)])]
            gen = newest_generation(good)
            if gen is None:
                raise _error(none)
            self.gens[store] = (gen, sorted(n for n in names if n.isdigit()))
            self.data[store] = files["%s/%s" % (store, gen)]

    def write(self, machine, new, failed):
        """Save *new* (``{store: bytes}``) as the game would: a new generation of each store.  Nothing is left of it when
        it did not read back as written, and *failed* is said.  The game must be held."""
        from ...core import machine_care
        want, put, files = {}, [], []
        for store in sorted(new, key=lambda s: s == LIVE):              # the live table last
            data = new[store]
            old, names = self.gens[store]
            gen = "%0*d" % (len(old), int(max(names, key=int)) + 1)
            put.append("put %s %s %s" % (store, old, gen))
            for tail, content in (("", data), (".crc32", crc_of(data))):
                with machine.sftp.open(_UP % store + tail, "wb") as f:
                    f.write(content)
                name = "%s/%s%s" % (store, gen, tail)
                files.append(name)
                want[name] = hashlib.sha1(content).hexdigest()
        script = _WRITE.replace("@T@", self.title).replace("@PUT@", "\n".join(put)).replace("@FILES@", " ".join(files))
        ok = False
        try:
            got = dict(reversed(line.split(None, 1)) for line in machine_care._sh(machine, script, 60).splitlines()
                       if len(line.split(None, 1)) == 2)
            ok = got == want
        finally:
            gone = files if not ok else ["%s/%s%s" % (s, n, tail) for s in new
                                         for n in sorted(self.gens[s][1], key=int)[:-(_KEEP - 1)] for tail in ("", ".crc32")]
            machine_care._sh(machine, "cd /data/nv/%s && rm -f %s; rm -f /data/pad-scores-*; sync"
                             % (self.title, " ".join(gone) or "/data/pad-scores-none"), 30)
        if not ok:
            raise _error(failed)
