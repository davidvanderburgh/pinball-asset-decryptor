"""s3frames.py - the video frames on screen when a Spike 3 game was saved.

    s3frames.py save|load SAVE_DIR SLOT_DIR     (s3save.sh / s3restore.sh)

The renderer's journal (glstate.bin) holds a video texture as the place of its
last frame in the video ring (padvid.shm), not as pixels, and every run has a
new, empty ring. A load showed those textures green until the clip's next
frame: half a second, or 5 s when a clip had just ended. ``save`` copies the
frames the journal names out of the ring, ``load`` puts them back before the
journal is replayed.
"""
import os
import struct
import sys

MAGIC = 0x314C4A50                      # padglhost.c jgl_serialize, "PJL1"
TEXDIRECT, VIDSHM = 46, 1                # padgl.h
RING = 8192                             # padvid.h: the frames start here
MAX_FRAME = 2048 * 1152 * 3 // 2
SLOTS, CHANNELS = 16, 8                 # s3vidhost.py's P_SLOTS, CH
RING_CHAN, FRAME_BYTES = 13 * 4 + 512, 8            # its P_CHAN_SZ, P_FB
FEED_CHAN, BUSY = 32 * 4 + 4096 + 256 * 24, 20 * 4  # its CHAN_SZ, SLOT_BUSY


def named(journal):
    """The frames *journal* names: a sorted list of (offset in the ring, bytes)."""
    out, at = set(), 16
    if len(journal) < 16 or struct.unpack_from("<I", journal)[0] != MAGIC:
        return []
    while at + 8 <= len(journal):
        op, size = struct.unpack_from("<2I", journal, at)
        if op == TEXDIRECT and 24 <= size <= len(journal) - at - 8:
            _w, _h, _fmt, src, off, n = struct.unpack_from("<6I", journal, at + 8)
            if src == VIDSHM and 0 < n <= MAX_FRAME:
                out.add((off, n))
        at += 8 + (size + 7 & ~7)
    return sorted(out)


def held(slot):
    """The frames the game was handed and still holds, listed as in named()."""
    with open(os.path.join(slot, "s3vid.feed"), "rb") as f:
        feed = f.read(16 + CHANNELS * FEED_CHAN)
    with open(os.path.join(slot, "padvid.shm"), "rb") as f:
        ring = f.read(RING)
    out = []
    for c in range(CHANNELS):
        n = struct.unpack_from("<I", ring, 12 + c * RING_CHAN + FRAME_BYTES * 4)[0]
        busy = feed[16 + c * FEED_CHAN + BUSY:][:SLOTS]
        if 0 < n <= MAX_FRAME:
            out += [((c * SLOTS + k) * MAX_FRAME, n) for k, b in enumerate(busy) if b]
    return out


def save(folder, slot):
    with open(os.path.join(folder, "glstate.bin"), "rb") as f:
        want = sorted(set(named(f.read()) + held(slot)))
    with open(os.path.join(slot, "padvid.shm"), "rb") as ring, \
            open(os.path.join(folder, "frames.bin"), "wb") as out:
        for off, n in want:
            ring.seek(RING + off)
            data = ring.read(n)
            if len(data) == n:
                out.write(struct.pack("<2I", off, n) + data)
    return len(want)


def load(folder, slot):
    count, path = 0, os.path.join(slot, "padvid.shm")
    room = os.path.getsize(path)
    with open(os.path.join(folder, "frames.bin"), "rb") as f, open(path, "r+b") as ring:
        while True:
            head = f.read(8)
            if len(head) < 8:
                return count
            off, n = struct.unpack("<2I", head)
            data = f.read(n)
            if len(data) != n or RING + off + n > room:
                return count
            ring.seek(RING + off)
            ring.write(data)
            count += 1


if __name__ == "__main__":
    try:
        print("[s3frames] %s: %d video frames" % (
            sys.argv[1], {"save": save, "load": load}[sys.argv[1]](*sys.argv[2:4])))
    except OSError as e:
        print("[s3frames] no video frames: %s" % e)
