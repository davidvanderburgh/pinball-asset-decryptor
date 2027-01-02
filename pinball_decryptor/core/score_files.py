"""A machine's score files over remote access: read as they are, and put back changed or not at all (PAD-2798).

What the makers' ``machine_scores`` modules share.  The game must be held while :func:`write` runs: it plays from
memory and would save over the change.
"""
import hashlib
import io
import json
import os
import re
import shlex
import tarfile
import zlib

#: a machine's score files are at most this big together
MOST = 64 << 20
#: a game program is at most this big (Rush: 182 MB)
MOST_PROGRAM = 512 << 20
_UP = "/var/lib/pad/scores-new"                  # where a changed file lands before it is moved over the old one
_OLD = "/var/lib/pad/scores-old"                 # the files as they were, until the changed ones have read back

# only what exists is packed: a tar that misses a name says so and packs the rest, but not every tar does
_FETCH = ('set --; for f in %s; do [ -f "$f" ] && set -- "$@" "$f"; done; [ $# = 0 ] || tar chf - "$@" 2>/dev/null')

# $1 the file, $2 the SHA1 it had when it was read ("-": it was not there), $3 its number.  A link is followed: what is
# replaced is the file itself.  cp -p then cat: the new file has the old one's owner and mode
_WRITE = r"""
set -e
@CD@
U=@UP@; O=@OLD@
rm -rf "$O"; mkdir -p "$O"
was() {
  if [ "$2" = - ]; then [ ! -e "$1" ] || { echo CHANGED; exit 0; }; return 0; fi
  [ -f "$1" ] || { echo CHANGED; exit 0; }
  s=$(sha1sum < "$1"); [ "${s%% *}" = "$2" ] || { echo CHANGED; exit 0; }
  cp -p "$1" "$O/$3"
}
put() {
  r=$1; [ ! -e "$1" ] || r=$(readlink -f "$1")
  cp -p "$2" "$r.padtmp"; cat "$U-$3" > "$r.padtmp"; sync; mv -f "$r.padtmp" "$r"
}
@WAS@
: > "$O/ready"
@PUT@
sync
@SUMS@
echo DONE
"""

_BACK = r"""
@CD@ || exit 1
O=@OLD@
[ -f "$O/ready" ] || exit 0
back() {
  r=$1; [ ! -e "$1" ] || r=$(readlink -f "$1")
  rm -f "$r.padtmp"
  if [ -f "$O/$2" ]; then cp -p "$O/$2" "$r.padtmp" && mv -f "$r.padtmp" "$r"; else rm -f "$1"; fi
}
@BACK@
sync
"""


def error(text):
    from .machine_care import CareError
    return CareError(text)


def _sha(data):
    return hashlib.sha1(data).hexdigest()


def fetch(machine, cd, words, timeout=60, most=MOST):
    """``{name: bytes}`` of the files that *words* (shell words, patterns too) name in the folder *cd* (shell) goes to."""
    from .machine_screen import _bytes_of
    raw = _bytes_of(machine, "%s && { %s; }" % (cd, _FETCH % words), timeout, most=most)
    if not raw:
        return {}
    got = {}
    try:
        if raw[-1024:].strip(b"\0") or len(raw) < 1024:     # a tar ends in zeros
            raise tarfile.TarError
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            for m in t.getmembers():
                if m.isfile():
                    got[m.name] = t.extractfile(m).read()
    except (tarfile.TarError, EOFError):
        raise error("The scores did not arrive whole. Try again.") from None
    return got


def write(machine, cd, changes, was, like=None):
    """Put *changes* (``{name: bytes, or None to delete it}``) in the folder *cd* (shell) goes to: all of them, or none.

    *was* is what :func:`fetch` gave; a file that differs from it by now is not written over.  *like* (``{name:
    name}``) says which file a new one takes its owner from."""
    from . import machine_care, maker_machines
    changes = {n: d for n, d in changes.items() if d != was.get(n)}
    if not changes:
        return
    names = sorted(changes)
    q = {n: shlex.quote(n) for n in names}
    wases, puts, sums, backs, want = [], [], [], [], []
    for i, n in enumerate(names):
        wases.append("was %s %s %d" % (q[n], _sha(was[n]) if n in was else "-", i))
        backs.append("back %s %d" % (q[n], i))
    for i, n in enumerate(names):                           # what is new first, what goes last
        if changes[n] is not None:
            puts.append("put %s %s %d" % (q[n], q[n] if n in was else shlex.quote((like or {})[n]), i))
            sums.append('s=$(sha1sum < %s); echo "%d ${s%%%% *}"' % (q[n], i))
            want.append("%d %s" % (i, _sha(changes[n])))
    for n in names:
        if changes[n] is None:
            puts.append("rm -f %s" % q[n])
            sums.append("[ ! -e %s ]" % q[n])

    def script(text, **parts):
        text = text.replace("@CD@", cd).replace("@UP@", _UP).replace("@OLD@", _OLD)
        for key, lines in parts.items():
            text = text.replace("@%s@" % key, "\n".join(lines))
        return text
    ro = maker_machines.READ_ONLY.get(machine_care.kind(machine))
    machine_care._sh(machine, "mkdir -p /var/lib/pad", 20)
    for i, n in enumerate(names):
        if changes[n] is not None:
            with machine.sftp.open("%s-%d" % (_UP, i), "wb") as f:
                f.write(changes[n])
    ok = changed = False
    try:
        if ro:
            machine.remount(ro, True)
        said = machine_care._sh(machine, script(_WRITE, WAS=wases, PUT=puts, SUMS=sums), 120).split("\n")
        said = [line.strip() for line in said if line.strip()]
        changed = said[-1:] == ["CHANGED"]
        ok = said == want + ["DONE"]
    finally:
        try:
            if not ok and not changed:
                machine_care._sh(machine, script(_BACK, BACK=backs), 60)
            machine_care._sh(machine, "rm -rf %s-* %s; sync" % (_UP, _OLD), 30)
        finally:
            if ro:
                try:
                    machine.remount(ro, False)
                except Exception:                           # noqa: BLE001 - its next start-up mounts it read-only
                    pass
    if changed:
        raise error("The machine's scores have changed since they were read here. Nothing was changed: read them again.")
    if not ok:
        raise error("The scores did not read back from the machine as written. They are as they were.")


# ------------------------------------------------------------------ what is learned from a game once
def cache_path(name):
    """Where this computer keeps what it learned from a game (*name*: a SHA1, or a maker's own words)."""
    from . import machine_backups
    return os.path.join(os.path.dirname(machine_backups.root()), "machine_scores", re.sub(r"[^\w.-]+", "_", name) + ".json")


def recall(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def remember(path, value):
    from .atomic_file import write_json_atomic
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_json_atomic(path, value)


def learn(machine, program, teach, say=None, raw=None, cache=None):
    """``teach(the program's bytes)``, its answer kept on this computer by the program's SHA1: *program* (its path, as
    shell) is fetched once for each game version.  *teach* raises ValueError when it can't read it."""
    from . import machine_care
    from .machine_screen import _bytes_of
    digest = machine_care._sh(machine, "sha1sum " + program, 120).split(" ")[0].strip()
    if not re.match(r"^[0-9a-f]{40}$", digest):
        raise error("The game program was not found on the machine.")
    path = (cache or cache_path)(digest)
    got = recall(path)
    if got is not None:
        return got
    if say:
        say("Learning this game's score tables (once for each game version)")
    try:
        data = zlib.decompressobj(31).decompress(
            (raw or _bytes_of)(machine, "gzip -c " + program, 300, most=MOST_PROGRAM), MOST_PROGRAM)
    except zlib.error:
        data = b""
    if _sha(data) != digest:
        raise error("The game program did not arrive whole. Try again.")
    try:
        got = teach(data)
    except ValueError:
        raise error("This app doesn't know this game version's score tables.") from None
    remember(path, got)
    return got


def last_line(score, above):
    """The game's own *score* for the last place of a table, never better than the ones *above* it (best first)."""
    if not above:
        return score
    up = above[0] < above[-1]                               # a table of times: less is better
    return max(score, above[-1]) if up else min(score, above[-1])
