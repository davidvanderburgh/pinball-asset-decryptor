#!/usr/bin/env python3
"""livesound.py <staged bank> <offset> <skip> <played> <file> : a sound into the bank a RUNNING game plays from.

livesound.sh calls this, as root. The file is written in place, which the game's shared map of it sees.
That alone is not heard: the game keeps the blocks it has played lately in its own memory and plays those
again, so every kept block that still holds the old bytes gets the new ones too (/proc/PID/mem).

<file> is the sound's whole body, for <offset> in the bank. The game reads <played> bytes of it from <skip> on
(the record's own start), BLOCK at a time, and those are the blocks it keeps. A block is found by its content
and has to match whole: packed silence repeats, but not at a block's length. The sound's last block is shorter,
so it also has to start an allocation of the size the game makes for one.

Exit 0 written; 3 no running game has this bank open; 4 a write failed; 5 the bank was written but the
game's memory could not be (it may play the old sound until it restarts)."""
import os
import sys

BLOCK = 44800
#: The word before a kept block: malloc's size of it (the low three bits are flags).
CHUNK_SIZE = BLOCK + 8
#: A mapping larger than this is an address-space reservation, not a heap.
REGION_MAX = 1 << 30
CHUNK = 64 << 20
#: Looks at the game's memory. The second catches a block the game was copying during the first.
PASSES = 3


def games(path):
    """The processes that have *path* itself (this inode) mapped. Not the copies of itself the game
    forks for a moment: they play nothing."""
    st = os.stat(path)
    out = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open("/proc/%s/maps" % pid) as f:
                for line in f:
                    if "image.bin" not in line:
                        continue
                    dev, ino = line.split()[3:5]
                    major, minor = (int(x, 16) for x in dev.split(":"))
                    if int(ino) == st.st_ino and os.makedev(major, minor) == st.st_dev:
                        out.append(int(pid))
                        break
        except (OSError, ValueError):
            continue
    return [p for p in out if parent(p) not in out]


def parent(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return int(f.read().rpartition(")")[2].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def blocks(body, skip, played):
    return [body[at:min(at + BLOCK, skip + played)] for at in range(skip, skip + played, BLOCK)]


def regions(pid):
    """The writable memory of *pid* that belongs to no file."""
    with open("/proc/%d/maps" % pid) as f:
        for line in f:
            w = line.split()
            a, b = (int(x, 16) for x in w[0].split("-"))
            if "r" in w[1] and "w" in w[1] and b - a <= REGION_MAX and (
                    len(w) < 6 or w[5].startswith("[heap")):
                yield a, b


def swap(mem, spans, pairs, np):
    """Write each pair's new bytes over every whole copy of its old ones in *spans* of *mem*.
    ``(copies written, bytes looked at)``."""
    probes = {}
    for n, (old, _new) in enumerate(pairs):
        mid = len(old) // 2 & ~7
        for i in range(8):                         # one of the 8 lies on an 8-byte address
            if mid + i + 8 <= len(old):
                probes.setdefault(old[mid + i:mid + i + 8], []).append((n, mid + i))
    keys = np.array(sorted(int.from_bytes(k, "little") for k in probes), np.uint64)
    low = np.zeros(1 << 16, bool)
    low[(keys & np.uint64(0xffff)).astype(np.int64)] = True
    done = seen = 0
    for a, b in spans:
        for at in range(a, b, CHUNK):
            try:
                d = os.pread(mem, min(CHUNK, b - at), at)
            except OSError:
                continue
            seen += len(d)
            q = np.frombuffer(d, "<u8", len(d) // 8)
            hits = np.flatnonzero(low[np.frombuffer(d, "<u2", len(q) * 4)[::4]])
            hits = hits[np.isin(q[hits], keys)]
            for h in hits.tolist():
                h *= 8
                for n, y in probes[d[h:h + 8]]:
                    old, new = pairs[n]
                    start = at + h - y
                    # read again, not from the chunk: it may straddle two, or have moved on
                    if start - 4 < a or start + len(old) > b or os.pread(mem, len(old), start) != old:
                        continue
                    if len(old) < BLOCK and (
                            int.from_bytes(os.pread(mem, 4, start - 4), "little") & ~7 != CHUNK_SIZE):
                        continue
                    os.pwrite(mem, new, start)
                    done += 1
                    break
    return done, seen


def main(argv):
    path, src = argv[0], argv[4]
    off, skip, played = (int(x) for x in argv[1:4])
    with open(src, "rb") as f:
        data = f.read()
    pids = games(path)
    if not pids:
        print("[live] no running game has %s open" % path, file=sys.stderr)
        return 3
    try:
        f = os.open(path, os.O_RDWR)
        if not data or skip + played > len(data) or off + len(data) > os.fstat(f).st_size:
            print("[live] %d bytes at %d do not fit the bank" % (len(data), off), file=sys.stderr)
            return 4
        before = os.pread(f, len(data), off)
        if os.pwrite(f, data, off) != len(data):
            raise OSError("short write")
    except OSError as e:
        print("[live] could not write %s: %s" % (path, e), file=sys.stderr)
        return 4
    pairs = [(o, n) for o, n in zip(blocks(before, skip, played), blocks(data, skip, played))
             if o != n]
    done = seen = 0
    try:
        import numpy as np
        if len({o for o, _n in pairs}) != len({p for p in pairs}):
            raise ValueError("two blocks of the old sound are the same")
        for pid in pids if pairs else ():
            mem = os.open("/proc/%d/mem" % pid, os.O_RDWR)
            for _n in range(PASSES):
                n, seen = swap(mem, list(regions(pid)), pairs, np)
                done += n
                if not n:
                    break
            os.close(mem)
    except (ImportError, OSError, ValueError) as e:
        print("[live] the bank is written, the game's memory is not: %s" % e, file=sys.stderr)
        return 5
    print("[live] %d bytes at %d handed to the running game (%d of %d block(s) were in its memory, "
          "%d MB looked at)" % (len(data), off, done, len(pairs), seen >> 20))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
