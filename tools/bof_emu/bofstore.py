#!/usr/bin/env python3
"""The kept copies of unpacked Barrels of Fun games (PAD-2409): /var/tmp/pad_bof/cache/<build>/.

One copy per .fun, shared by the emulator (prepare.sh) and the app's own Extract and Write
(plugins/bof/pipeline.py), so a second run on the same .fun skips the decrypt and the unpack.

The emulator RUNS its games out of these folders: it adds files (override.cfg, pfart.webp) and
opens up the modes.  So each copy carries a note, .pad_id, written before anything touches it:
which .fun it came from (its size and a hash of both its ends; gpg salts every file, so no two
have the same start) and every file, folder and link the archive gave, with size, date, mode and
owner.  A Write gets exactly those back and nothing else.  A copy with no note, or with one listed
file changed, is never used for a build; the build unpacks again instead.

No lock is needed: a copy is made under ``<build>.<pid>.partial`` and renamed when it is whole, and
a reader checks each file it has OPEN.  Whatever two runs do to each other, the worst case is a copy
that is not used.  Python's own library only; runs on Linux (WSL too) and on a Mac.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time

IDENT, DONE = ".pad_id", ".complete"
EDGE = 64 * 1024
BLOCK = 4 << 20
#: a game used this recently is never dropped by the cap (core/space_keeper.RECENT_SECS)
RECENT_SECS = 3600
CAP_GB = 40             # core/space_keeper.CACHE_CAP_BYTES
EXIT_NONE, EXIT_NO_ROOM = 1, 3


class NoRoom(Exception):
    pass


def root_dir():
    """bofpath.sh's BOF_ROOT."""
    return os.environ.get("BOF_ROOT") or "/var/tmp/pad_bof"


def cache_dir():
    return os.path.join(root_dir(), "cache")


def base_for(fun):
    """The folder this .fun unpacks into: its name (every byte that is not a letter, digit, '_' or
    '-' a '_'), size and date."""
    st = os.stat(fun)
    name = os.path.basename(fun)
    if name.endswith(".fun") and name != ".fun":
        name = name[:-4]
    safe = re.sub(rb"[^A-Za-z0-9_-]", b"_", os.fsencode(name)).decode("ascii")
    return os.path.join(cache_dir(), "%s-%d-%d" % (safe, st.st_size, st.st_mtime_ns // 10 ** 9))


def identity(fun):
    """What this .fun is, from two short reads.  Not its date: a copied file is the same game."""
    size = os.path.getsize(fun)
    h = hashlib.sha256()
    with open(fun, "rb") as f:
        for at in (0, max(0, size - EDGE)):
            f.seek(at)
            h.update(f.read(EDGE))
    return {"size": size, "sha256": h.hexdigest()}


# ============================================================================ what the archive gave
def scan(top):
    """[path, kind, size, mtime_ns, mode, uid, gid, link target] of everything under *top*, a folder
    before what is in it.  ValueError for what this does not copy faithfully (a device, a hard link)."""
    out = []

    def walk(rel):
        for e in sorted(os.scandir(os.path.join(top, rel)), key=lambda e: e.name):
            p = os.path.join(rel, e.name)
            if p in (IDENT, DONE):
                continue
            st = e.stat(follow_symlinks=False)
            m = st.st_mode
            kind = ("d" if stat.S_ISDIR(m) else "l" if stat.S_ISLNK(m) else
                    "f" if stat.S_ISREG(m) and st.st_nlink == 1 else None)
            if kind is None:
                raise ValueError("not a plain file: " + p)
            out.append([p, kind, st.st_size if kind == "f" else 0, st.st_mtime_ns, stat.S_IMODE(m),
                        st.st_uid, st.st_gid, os.readlink(e.path) if kind == "l" else ""])
            if kind == "d":
                walk(p)
    walk("")
    return out


def _unchanged(st, entry):
    return stat.S_ISREG(st.st_mode) and [st.st_size, st.st_mtime_ns] == entry[2:4]


def whole(base, tree):
    """Everything the archive gave is still in *base* as it was (its contents, not its modes: the
    emulator opens those up)."""
    try:
        for e in tree:
            p = os.path.join(base, e[0])
            st = os.lstat(p)
            if not (stat.S_ISDIR(st.st_mode) if e[1] == "d" else
                    stat.S_ISLNK(st.st_mode) and os.readlink(p) == e[7] if e[1] == "l" else
                    _unchanged(st, e)):
                return False
        return bool(tree)
    except OSError:
        return False


def _dress(path, e):
    """Owner, mode and date as the archive had them."""
    try:
        os.lchown(path, e[5], e[6])
    except OSError:                 # not root: tar did not set the owner then either
        pass
    if e[1] != "l":
        os.chmod(path, e[4])
    os.utime(path, ns=(e[3], e[3]), follow_symlinks=False)


def copy_tree(src, dst, tree, plain=False, sync=False, progress=None):
    """*tree* of *src* into *dst*.  *plain*: into a folder that may be there already, over what it
    holds and with today's dates, as ``cp -r`` would (a Windows folder takes no owners)."""
    total, done = sum(e[2] for e in tree) or 1, 0
    os.makedirs(dst, exist_ok=plain)
    for e in tree:
        to = os.path.join(dst, e[0])
        if e[1] == "d":
            os.makedirs(to, mode=e[4] | 0o700, exist_ok=plain)
            continue
        if e[1] == "l":
            if plain and os.path.lexists(to):
                os.unlink(to)
            os.symlink(e[7], to)
        else:
            with open(os.path.join(src, e[0]), "rb") as f, \
                    os.fdopen(os.open(to, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, e[4] | 0o200), "wb") as out:
                while _unchanged(os.fstat(f.fileno()), e):
                    buf = f.read(BLOCK)
                    if not buf:
                        break
                    out.write(buf)
                    done += len(buf)
                    if progress:
                        progress(min(100, done * 100 // total))
                out.flush()
                if not _unchanged(os.fstat(f.fileno()), e) or os.fstat(out.fileno()).st_size != e[2]:
                    raise OSError("changed while it was copied: " + e[0])
                if sync:
                    os.fsync(out.fileno())
        if not plain:
            _dress(to, e)
    if not plain:
        for e in reversed(tree):    # a folder's date last: filling it moves it
            if e[1] == "d":
                _dress(os.path.join(dst, e[0]), e)


# ============================================================================ the kept copies
def _note(base):
    """(the .fun, its files) of a finished copy, or None."""
    try:
        if not os.path.isfile(os.path.join(base, DONE)):
            return None
        with open(os.path.join(base, IDENT)) as f:
            n = json.load(f)
        return n["fun"], n["tree"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _builds():
    return [d for d in glob.glob(os.path.join(glob.escape(cache_dir()), "*"))
            if os.path.isdir(d) and not d.endswith(".partial")]


def find(fun):
    """(folder, files) of the kept copy that is this .fun's game, unchanged; else None.  Any folder
    will do: the .fun may have been copied or renamed since."""
    ident, own = identity(fun), base_for(fun)
    for d in sorted(_builds(), key=lambda d: d != own):
        n = _note(d)
        if n and n[0] == ident and whole(d, n[1]):
            return d, n[1]
    return None


def state(fun):
    """'same', 'other' (its folder is another game's, or changed since), 'unknown' (no note), 'none'."""
    if find(fun):
        return "same"
    base = base_for(fun)
    if not os.path.isfile(os.path.join(base, DONE)):
        return "none"
    return "other" if _note(base) else "unknown"


def folder(fun):
    """Where the emulator runs this .fun from: its own folder when that is there, else a kept copy of
    the same game, else its own folder to be."""
    own = base_for(fun)
    if os.path.isfile(os.path.join(own, DONE)):
        return own
    hit = find(fun)
    return hit[0] if hit else own


def touch(base):
    """The copy was used now: the oldest goes first (core/space_keeper.py)."""
    try:
        os.utime(os.path.join(base, DONE))
    except OSError:
        pass


def _write_note(fun, base, tree):
    tmp = os.path.join(base, IDENT + ".new")
    with open(tmp, "w") as f:
        json.dump({"fun": identity(fun), "tree": tree}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(base, IDENT))


def stamp(fun, base):
    """Say what the tree just unpacked in *base* is.  Only for an unpack known whole and untouched."""
    try:
        tree = scan(base)
        for e in tree:
            if e[1] == "f":         # the note must never outlive its data
                with open(os.path.join(base, e[0]), "rb") as f:
                    os.fsync(f.fileno())
        _write_note(fun, base, tree)
        return bool(tree)
    except (OSError, ValueError):
        return False


def _alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            if f.read().rsplit(")", 1)[-1].split()[0] == "Z":       # killed, not yet reaped
                return False
    except (OSError, IndexError):
        pass
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False


def live():
    """The build folders a rig is running, or was told to run a moment ago."""
    out = []
    for p in glob.glob(os.path.join(glob.escape(root_dir()), "rig*", "binary")):
        try:
            with open(p) as f:
                path = f.read().strip()
            pid = 0
            try:
                with open(os.path.join(os.path.dirname(p), "game.pid")) as f:
                    pid = int(f.read().split()[0])
            except (OSError, ValueError, IndexError):
                pass
            if (pid > 0 and _alive(pid)) or time.time() - os.stat(p).st_mtime < 120:
                out.append(path)
        except OSError:
            pass
    return out


def _is_live(base, running):
    return any(p.startswith(base + "/") for p in running)


def _room(parent, room=None):
    """Free bytes in *parent*, or *room* when the caller knows of a tighter limit."""
    free = shutil.disk_usage(parent).free
    return free if room is None else min(free, room)


def take(fun, dst, plain=False, progress=None, spare=0, room=None):
    """The kept game copied to *dst*: True, or False when there is none to use.  When a second copy
    would leave less than *spare* bytes free, the kept one itself becomes *dst*: the run needs the
    room more than the next one needs the copy."""
    hit = find(fun)
    if hit is None:
        return False
    base, tree = hit
    touch(base)
    if not plain:
        parent = os.path.dirname(dst) or "."
        if (_room(parent, room) - sum(e[2] for e in tree) < spare and not _is_live(base, live())
                and os.stat(parent).st_dev == os.stat(base).st_dev and not os.path.lexists(dst)):
            os.rename(base, dst)
            try:
                _strip(dst, tree)
            except BaseException:
                shutil.rmtree(dst, ignore_errors=True)
                raise
            return True
    try:
        copy_tree(base, dst, tree, plain=plain, progress=progress)
    except BaseException:
        if not plain:
            shutil.rmtree(dst, ignore_errors=True)
        raise
    touch(base)
    return True


def _strip(base, tree):
    """A kept copy back to exactly what the archive gave."""
    ours = {e[0] for e in tree}
    for d, dirs, files in os.walk(base, topdown=False):
        for n in files + dirs:
            p = os.path.join(d, n)
            if os.path.relpath(p, base) not in ours:
                (shutil.rmtree if os.path.isdir(p) and not os.path.islink(p) else os.unlink)(p)
    for e in reversed(tree):
        _dress(os.path.join(base, e[0]), e)


def _open_up(base):
    """What prepare.sh does to a build: the game runs as another account."""
    for d, _dirs, files in os.walk(base):
        os.chmod(d, stat.S_IMODE(os.stat(d).st_mode) | 0o555)
        for n in files:
            p = os.path.join(d, n)
            if os.path.islink(p):
                continue
            m = stat.S_IMODE(os.stat(p).st_mode)
            os.chmod(p, 0o755 if n.endswith(".x86_64") else m | (0o555 if m & 0o111 else 0o444))


def keep(fun, src, move=False, spare=0, room=None, progress=None):
    """A fresh, whole, untouched unpack *src* kept (*move*: *src* itself, no copy).  NoRoom when the
    disk would be left with less than *spare* bytes; False when it cannot be kept."""
    if find(fun):
        return True
    tree = scan(src)
    if not tree:
        return False
    base, cache = base_for(fun), cache_dir()
    if os.path.isdir(base) and _is_live(base, live()):
        return False
    os.makedirs(cache, exist_ok=True)
    drop_dead_parts()
    move = move and os.stat(src).st_dev == os.stat(cache).st_dev
    if _room(cache, room) - (0 if move else sum(e[2] for e in tree)) < spare:
        raise NoRoom()
    part = "%s.%d.partial" % (base, os.getpid())
    old = "%s.old.%d.partial" % (base, os.getpid())
    try:
        if move:
            os.rename(src, part)
            if not stamp(fun, part):
                return False
        else:
            copy_tree(src, part, tree, sync=True, progress=progress)
            _write_note(fun, part, tree)
        _open_up(part)
        with open(os.path.join(part, DONE), "w"):
            pass
        if os.path.lexists(base):   # another game's, one with no note, or a changed one
            os.rename(base, old)
        os.rename(part, base)
        return True
    finally:
        for p in (part, old):
            shutil.rmtree(p, ignore_errors=True)


# ============================================================================ room
def drop_dead_parts():
    """Half-made copies whose run is gone (``<build>.<pid>.partial``; no number: an older app's)."""
    for d in glob.glob(os.path.join(glob.escape(cache_dir()), "*.partial")):
        m = re.search(r"\.(\d+)\.partial$", d)
        if not (m and _alive(int(m.group(1)))):
            shutil.rmtree(d, ignore_errors=True)


def _by_age(keep_base=None):
    """[(last used, bytes, folder)], the oldest first, without those in use."""
    out, running = [], live()
    for d in _builds():
        size = 0
        for top, _dirs, files in os.walk(d):
            for n in files:
                try:
                    size += os.lstat(os.path.join(top, n)).st_blocks * 512
                except OSError:
                    pass
        done = os.path.join(d, DONE)
        try:
            last = os.stat(done if os.path.exists(done) else d).st_mtime
        except OSError:
            continue
        out.append((last, size, d, d == keep_base or _is_live(d, running)))
    return sorted(out)


def trim(cap, keep_base=None, now=None):
    """Drop the least recently used games over *cap* bytes: for a computer with no space keeper
    (core/space_keeper.py does this for the app's WSL).  -> the folders removed."""
    now, games, gone = now or time.time(), _by_age(keep_base), []
    total = sum(g[1] for g in games)
    for last, size, d, held in games:
        if total <= cap:
            break
        if held or now - last < RECENT_SECS:
            continue
        shutil.rmtree(d, ignore_errors=True)
        total -= size
        gone.append(d)
    return gone


def trim_here(keep_base=None):
    """:func:`trim` to the app's own cap, on a computer that is not Windows' WSL (there the app
    counts every maker's emulator games together, and does it itself)."""
    try:
        if os.path.exists("/proc/version"):
            with open("/proc/version") as f:
                if "microsoft" in f.read().lower():
                    return []
        cap = float(os.environ.get("PAD_EMU_CACHE_CAP_GB") or CAP_GB)
        return trim(int(cap * 1024 ** 3), keep_base) if cap > 0 else []
    except (OSError, ValueError):
        return []


def make_room(need, builds=0, keep_base=None):
    """For the emulator's own unpack: drop the oldest idle games until *need* bytes are free (and,
    with *builds*, until only that many less one are left).  True when there is room."""
    os.makedirs(cache_dir(), exist_ok=True)
    drop_dead_parts()
    games = _by_age(keep_base)
    left = len(games)
    if shutil.disk_usage(cache_dir()).free + sum(g[1] for g in games if not g[3]) < need:
        return False                # no use throwing them away
    for _last, _size, d, held in games:
        if shutil.disk_usage(cache_dir()).free >= need and not (builds and left >= builds):
            break
        if not held:
            shutil.rmtree(d, ignore_errors=True)
            left -= 1
    return shutil.disk_usage(cache_dir()).free >= need


# ============================================================================ the command line
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, text in (("folder", "where the emulator runs this .fun from"),
                      ("state", "same, other, unknown or none"),
                      ("stamp", "note what the fresh unpack --dir is"),
                      ("take", "copy the kept game to --dir (exit 1: none to use)"),
                      ("keep", "keep the fresh unpack --dir (exit 3: no room for it)")):
        s = sub.add_parser(cmd, help=text)
        s.add_argument("--fun", required=True)
        if cmd in ("stamp", "take", "keep"):
            s.add_argument("--dir", required=True)
        if cmd in ("take", "keep"):
            s.add_argument("--spare", type=int, default=0)
            s.add_argument("--room", type=int)
        if cmd == "take":
            s.add_argument("--plain", action="store_true", help="into a folder that is there, as cp -r does")
        if cmd == "keep":
            s.add_argument("--move", action="store_true", help="--dir itself, no copy")
    sub.add_parser("sweep", help="remove the half-made copies of runs that are gone")
    s = sub.add_parser("trim", help="drop the least recently used games over the cap")
    s.add_argument("--fun", help="never drop this one's")
    s = sub.add_parser("room", help="free --need bytes (exit 3: it cannot)")
    s.add_argument("--need", type=int, required=True)
    s.add_argument("--builds", type=int, default=0)
    a = ap.parse_args(argv)
    if a.cmd == "folder":
        print(folder(a.fun))
        return 0
    if a.cmd == "state":
        print(state(a.fun))
        return 0
    if a.cmd == "stamp":
        return 0 if stamp(a.fun, a.dir) else EXIT_NONE
    if a.cmd == "sweep":
        drop_dead_parts()
        return 0
    if a.cmd == "trim":
        for d in trim_here(a.fun and base_for(a.fun)):
            print("dropped " + d)
        return 0
    if a.cmd == "room":
        return 0 if make_room(a.need, a.builds) else EXIT_NO_ROOM
    last = [-1]

    def progress(pct):
        if pct != last[0]:
            last[0] = pct
            print("Completed: %d%%" % pct, flush=True)
    try:
        if a.cmd == "keep":
            ok = keep(a.fun, a.dir, a.move, a.spare, a.room, progress)
        else:
            ok = take(a.fun, a.dir, a.plain, progress, a.spare, a.room)
    except NoRoom:
        return EXIT_NO_ROOM
    except (OSError, ValueError) as exc:
        print("bofstore: %s" % exc, file=sys.stderr)
        return EXIT_NONE
    return 0 if ok else EXIT_NONE


if __name__ == "__main__":
    sys.exit(main())
