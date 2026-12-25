#!/usr/bin/env python3
"""The kept copy of an unpacked JJP game (PAD-2328): /var/tmp/jjp_<iso>/sda3.raw.

One copy per game, shared by the emulator (mount.sh), the modes and multi-boot
builders (mkjjpmulti.cached_root_raw) and the app's own Extract and Write
(plugins/jjp/pipeline.py), so a second build skips the unpack.

A build must never start from the wrong game, and the folder is named after the
ISO's file NAME only.  So the copy carries a sidecar, sda3.id: what the ISO's own
sda3 pieces were (names, sizes and a hash of both ends of each; the last ends in
gzip's CRC32 of the whole unpacked stream) and sda3.raw's own size and date.  A
copy that has no sidecar, or whose sidecar says anything else, is not used.

No lock is needed: sda3.raw is written under another name, flushed and renamed,
the sidecar is written after it and names the file's date, and a reader checks
the file it has OPEN.  Whatever two runs do to each other, the worst case is a
copy that is not used.

The pieces are read straight off the ISO, with no mount, so nothing here needs
root beyond the right to write the folder.  Python's own library only.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import time

CACHE_DIR = "/var/tmp"
PARTIMAG = "/home/partimag/img"
PIECE = "sda3.ext4-ptcl-img.gz."
RAW, IDENT = "sda3.raw", "sda3.id"
SECTOR = 2048
EDGE = 64 * 1024
BLOCK = 4 << 20
#: a game used this recently is never dropped (core/space_keeper.RECENT_SECS)
RECENT_SECS = 3600
CAP_GB = 40             # core/space_keeper.CACHE_CAP_BYTES


def iso_slug(path):
    """padpath.sh's jjp_slug: the basename without .iso, every other character a '_', trailing
    '_' dropped - the directory the rig restores an ISO into."""
    b = re.sub(r"\.[Ii][Ss][Oo]$", "", os.path.basename(path))
    return re.sub(r"[^A-Za-z0-9._-]", "_", b).rstrip("_")


def base_for(iso, cache_dir=None):
    return os.path.join(cache_dir or CACHE_DIR, "jjp_" + iso_slug(iso))


# ============================================================================ the ISO's pieces
def _rock_ridge_name(rec, name_len):
    """The NM entry of a directory record's system use area, or ''."""
    at, out = 33 + name_len + (1 - name_len % 2), b""
    while at + 4 <= len(rec):
        sig, n = rec[at:at + 2], rec[at + 2]
        if n < 4:
            break
        if sig == b"NM":
            out += rec[at + 5:at + n]
        at += n
    return out.decode("utf-8", "replace")


def _entries(f, lba, size, joliet):
    """[(name, first byte, size, is a directory)] of one ISO 9660 directory."""
    f.seek(lba * SECTOR)
    data, out, at = f.read(size), [], 0
    while at < len(data):
        n = data[at]
        if n < 34:                                      # the rest of this sector is empty
            at = (at // SECTOR + 1) * SECTOR
            continue
        rec = data[at:at + n]
        at += n
        nl = rec[32]
        raw = rec[33:33 + nl]
        if raw in (b"\x00", b"\x01"):
            continue
        name = raw.decode("utf-16-be", "replace") if joliet else (
            _rock_ridge_name(rec, nl) or raw.decode("latin-1"))
        out.append((name.split(";")[0], struct.unpack_from("<I", rec, 2)[0] * SECTOR,
                    struct.unpack_from("<I", rec, 10)[0], bool(rec[25] & 2)))
    return out


def pieces(iso):
    """[(name, first byte, size)] of the ISO's sda3 pieces, in order; [] when it has none."""
    with open(iso, "rb") as f:
        trees = []
        for i in range(16, 64):
            f.seek(i * SECTOR)
            vd = f.read(SECTOR)
            if len(vd) < SECTOR or vd[1:6] != b"CD001" or vd[0] == 255:
                break
            joliet = vd[0] == 2 and vd[88:91] in (b"%/@", b"%/C", b"%/E")
            if vd[0] == 1 or joliet:
                trees.append((not joliet, struct.unpack_from("<I", vd, 158)[0],
                              struct.unpack_from("<I", vd, 166)[0]))
        for plain, lba, size in sorted(trees):          # the long-name tree first
            for part in PARTIMAG.strip("/").split("/"):
                hit = [e for e in _entries(f, lba, size, not plain) if e[3] and e[0] == part]
                if not hit:
                    break
                lba, size = hit[0][1] // SECTOR, hit[0][2]
            else:
                got = [e[:3] for e in _entries(f, lba, size, not plain)
                       if not e[3] and e[0].startswith(PIECE)]
                if got:
                    return sorted(got)
    return []


def identity(iso):
    """What the ISO's game partition is, from a few reads; None when it cannot be told."""
    try:
        got = pieces(iso)
        if not got:
            return None
        h = hashlib.sha256()
        with open(iso, "rb") as f:
            for _name, at, size in got:
                for pos in (at, at + max(0, size - EDGE)):
                    f.seek(pos)
                    h.update(f.read(min(EDGE, size)))
        return {"pieces": [[n, s] for n, _a, s in got], "sha256": h.hexdigest()}
    except (OSError, struct.error, IndexError):
        return None


# ============================================================================ the kept copy
def _side(base):
    try:
        with open(os.path.join(base, IDENT)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def touch(base):
    """The copy was used now: the oldest goes first (core/space_keeper.py)."""
    try:
        with open(os.path.join(base, ".used"), "a"):
            pass
        os.utime(os.path.join(base, ".used"))
    except OSError:
        pass


def open_kept(iso, base, ident=None):
    """The kept sda3.raw open for reading when it is this ISO's game, else None."""
    side = _side(base)
    ident = ident or identity(iso)
    if not side or not ident or side.get("game") != ident:
        return None
    try:
        f = open(os.path.join(base, RAW), "rb")
    except OSError:
        return None
    st = os.fstat(f.fileno())
    if [st.st_size, st.st_mtime_ns] != side.get("raw"):
        f.close()
        return None
    return f


def state(iso, base):
    """'same', 'other' (a copy of another game, or changed since), 'unknown' (no sidecar, or an
    ISO that cannot be read this way), 'none'."""
    if not os.path.isfile(os.path.join(base, RAW)):
        return "none"
    ident = identity(iso)
    if _side(base) is None or ident is None:
        return "unknown"
    f = open_kept(iso, base, ident)
    if f is None:
        return "other"
    f.close()
    return "same"


def forget(base):
    try:
        os.unlink(os.path.join(base, IDENT))
    except OSError:
        pass


def stamp(iso, base):
    """Say what the sda3.raw just restored in *base* is.  Only for a restore known whole."""
    ident = identity(iso)
    if ident is None:
        forget(base)
        return False
    with open(os.path.join(base, RAW), "r+b" if os.name == "nt" else "rb") as f:
        os.fsync(f.fileno())                            # the sidecar must never outlive its data
        st = os.fstat(f.fileno())
    tmp = os.path.join(base, "%s.%d" % (IDENT, os.getpid()))
    with open(tmp, "w") as f:
        json.dump({"game": ident, "raw": [st.st_size, st.st_mtime_ns]}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(base, IDENT))
    return True


def copy_sparse(src, dst, progress=None):
    """The open file *src* to the new file *dst*, only its written parts (the holes stay)."""
    fd = src.fileno()
    size = os.fstat(fd).st_size
    total = os.fstat(fd).st_blocks * 512 or 1
    done = at = 0
    with open(dst, "wb") as out:
        while at < size:
            try:
                at = os.lseek(fd, at, os.SEEK_DATA)
            except OSError:                             # nothing but hole to the end
                break
            end = os.lseek(fd, at, os.SEEK_HOLE)
            os.lseek(fd, at, os.SEEK_SET)
            out.seek(at)
            while at < end:
                buf = os.read(fd, min(BLOCK, end - at))
                if not buf:
                    raise OSError("the copy ended early")
                out.write(buf)
                at += len(buf)
                done += len(buf)
                if progress:
                    progress(min(100, done * 100 // total))
        out.truncate(size)


def _room(parent, room=None):
    """Free bytes in *parent*, or *room* when the caller knows of a tighter limit."""
    free = shutil.disk_usage(parent).free
    return free if room is None else min(free, room)


def _in_use(path):
    """A loop mount or an open file on *path* (this process's own aside)."""
    for p in glob.glob("/sys/block/loop*/loop/backing_file"):
        try:
            with open(p) as f:
                if f.read().strip() == path:
                    return True
        except OSError:
            pass
    me = "/proc/%d/" % os.getpid()
    for p in glob.glob("/proc/[0-9]*/fd/*"):
        try:
            if not p.startswith(me) and os.readlink(p) == path:
                return True
        except OSError:
            pass
    return False


def take(iso, dst, base, progress=None, spare=0, room=None):
    """The kept game copied to *dst*: True, or False when there is none to use.  When a second copy
    would leave less than *spare* bytes free, the kept one itself becomes *dst*: the run needs the
    room more than the next one needs the copy."""
    f = open_kept(iso, base)
    if f is None:
        return False
    with f:
        touch(base)
        raw = os.path.realpath(os.path.join(base, RAW))
        size = os.fstat(f.fileno()).st_blocks * 512
        if _room(os.path.dirname(dst) or ".", room) - size < spare and not _in_use(raw):
            forget(base)
            os.replace(raw, dst)
            os.chmod(dst, 0o644)
            return True
        try:
            copy_sparse(f, dst, progress)
        except BaseException:
            if os.path.exists(dst):
                os.unlink(dst)
            raise
    touch(base)
    return True


def kept_path(iso, base):
    """Where the kept game is, for a run that only reads it (PAD-2453); None when there is none."""
    f = open_kept(iso, base)
    if f is None:
        return None
    f.close()
    touch(base)
    return os.path.realpath(os.path.join(base, RAW))


def _drop_dead_parts(raw):
    """What a killed mount.sh left half restored beside *raw* (``.part.<its pid>``)."""
    for p in glob.glob(glob.escape(raw) + ".part.*"):
        pid = p.rsplit(".", 1)[-1]
        if pid.isdigit() and not os.path.isdir("/proc/" + pid):
            os.unlink(p)


def _same_disk(src, parent):
    return os.stat(src).st_dev == os.stat(parent).st_dev


def keep(iso, src, base, spare=0, room=None, progress=None, move=False):
    """A fresh, whole restore *src* copied in as the kept game.  False when the disk would be left
    with less than *spare* bytes (*room*: what is free, when the caller knows better than df).
    A copy of another game under this name is replaced, so what it takes counts as room.
    *move*: *src* itself becomes the kept game, which takes no room and no second copy (PAD-2453).
    It is still at *src* whenever this answers False."""
    if identity(iso) is None:
        return False
    parent = os.path.dirname(base) or "."
    raw = os.path.realpath(os.path.join(base, RAW))
    _drop_dead_parts(raw)
    move = move and _same_disk(src, parent)
    left = _room(parent, room) - (0 if move else os.stat(src).st_blocks * 512)
    if left < spare:
        if (state(iso, base) not in ("other", "unknown") or _in_use(raw)
                or left + os.stat(raw).st_blocks * 512 < spare):
            return False
        forget(base)
        os.unlink(raw)
    os.makedirs(base, exist_ok=True)
    touch(base)
    if move:
        return _move_in(iso, src, base)
    # beside the folder under the working copies' own name: what a killed run leaves is then
    # cleaned up like every other leftover (core/wsl_disk.py's jjp_raw_*)
    part = os.path.join(parent, "jjp_raw_%s.part.%d" % (os.path.basename(base), os.getpid()))
    try:
        with open(src, "rb") as f:
            copy_sparse(f, part, progress)
        forget(base)
        os.replace(part, os.path.join(base, RAW))
    finally:
        if os.path.exists(part):
            os.unlink(part)
    return stamp(iso, base)


def _move_in(iso, src, base):
    kept, done = os.path.join(base, RAW), False
    forget(base)
    os.replace(src, kept)
    try:
        done = stamp(iso, base)
    finally:
        if not done:
            forget(base)
            os.replace(kept, src)
    return done


# ============================================================================ the cap
def trim(cap, cache_dir=None, keep_base=None, now=None):
    """Drop the least recently used games over *cap* bytes: for a computer with no space keeper
    (core/space_keeper.py does this for the app's WSL).  -> the folders removed."""
    root, now = cache_dir or CACHE_DIR, now or time.time()
    mounted = open("/proc/mounts").read() if os.path.exists("/proc/mounts") else ""
    games = []
    for n in os.listdir(root):
        d = os.path.join(root, n)
        if not n.startswith("jjp_") or not os.path.isfile(os.path.join(d, RAW)):
            continue
        size = sum(os.lstat(os.path.join(d, x)).st_blocks * 512 for x in os.listdir(d)
                   if os.path.isfile(os.path.join(d, x)))
        last = max(os.stat(p).st_mtime for p in (d, os.path.join(d, ".used")) if os.path.exists(p))
        games.append((last, size, d))
    total, gone = sum(g[1] for g in games), []
    for last, size, d in sorted(games):
        if total <= cap:
            break
        if d == keep_base or now - last < RECENT_SECS or " %s/" % d in mounted:
            continue
        shutil.rmtree(d, ignore_errors=True)
        total -= size
        gone.append(d)
    return gone


def trim_here(cache_dir=None, keep_base=None):
    """:func:`trim` to the app's own cap, on a computer that is not Windows' WSL (there the app
    counts every maker's emulator games together, and does it itself)."""
    try:
        with open("/proc/version") as f:
            if "microsoft" in f.read().lower():
                return []
        cap = float(os.environ.get("PAD_EMU_CACHE_CAP_GB") or CAP_GB)
        return trim(int(cap * 1024 ** 3), cache_dir, keep_base) if cap > 0 else []
    except (OSError, ValueError):
        return []


# ============================================================================ the command line
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd, text in (("state", "same, other, unknown or none"), ("stamp", "mark the copy as this ISO's game"),
                      ("take", "copy the kept game to --file (exit 1: none to use)"),
                      ("keep", "keep the fresh restore --file (exit 1: no room for it)"),
                      ("path", "where the kept game is, as 'Kept: <path>' (exit 1: none to use)"),
                      ("drop", "stop using the kept game")):
        s = sub.add_parser(cmd, help=text)
        s.add_argument("--iso", required=True)
        s.add_argument("--cache-dir")
        s.add_argument("--base", help="the game's folder, when it is not the ISO's own name")
        if cmd in ("take", "keep"):
            s.add_argument("--file", required=True)
            s.add_argument("--spare", type=int, default=0)
            s.add_argument("--room", type=int)
        if cmd == "keep":
            s.add_argument("--move", action="store_true",
                           help="--file itself becomes the kept game, when it is on the same disk")
    s = sub.add_parser("trim", help="drop the least recently used games over --cap bytes")
    s.add_argument("--cap", type=int, required=True)
    s.add_argument("--cache-dir")
    s.add_argument("--iso", help="never drop this one's")
    a = ap.parse_args(argv)
    if a.cmd == "trim":
        for d in trim(a.cap, a.cache_dir, a.iso and base_for(a.iso, a.cache_dir)):
            print("dropped " + d)
        return 0
    base = a.base or base_for(a.iso, a.cache_dir)
    if a.cmd == "state":
        print(state(a.iso, base))
        return 0
    if a.cmd == "stamp":
        return 0 if stamp(a.iso, base) else 1
    if a.cmd == "drop":
        forget(base)
        return 0
    if a.cmd == "path":
        kept = kept_path(a.iso, base)
        if kept:
            print("Kept: " + kept)
        return 0 if kept else 1
    last = [-1]

    def progress(pct):
        if pct != last[0]:
            last[0] = pct
            print("Completed: %d%%" % pct, flush=True)
    if a.cmd == "keep":
        return 0 if keep(a.iso, a.file, base, a.spare, a.room, progress, a.move) else 1
    return 0 if take(a.iso, a.file, base, progress, a.spare, a.room) else 1


if __name__ == "__main__":
    sys.exit(main())
