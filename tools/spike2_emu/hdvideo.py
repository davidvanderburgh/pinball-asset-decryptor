"""hdvideo.py - the emulator's own bigger copies of a game's videos (PAD-2526).

A Stern machine plays a clip only at its slot's own size, so a 1080p or 4K
copy never goes on a card. It lives in a store on this computer, named after
the ORIGINAL clip's content, and the emulator shows it in place of the
original: the rig's video host (Spike 2's padvidhost.py, Spike 3's
s3vidhost.py) decodes both in step, padglhost draws the bigger one
(padvidhd.h). The game itself never knows.

Shared by the app (core/hd_videos.py, which makes the copies), watch.sh,
s3run.sh and both video hosts, so it imports nothing outside the standard
library.

    python hdvideo.py                     the setting, for a rig's launcher:
                                          "<size> <scale> <store>", or "0"
        --fb 1360x768                     the game's own screen size
        --conf PATH                       another settings file
"""
import hashlib
import os
import sys

#: the sizes a user can pick -> how wide the game's screen is drawn
SIZES = {1080: 1920, 2160: 3840}
CONF_NAME = "hdvideo.conf"
#: bumped when a store made by older code must not be used
REV = 1

# ---- padvidhd.h, the frames: keep in step (tests/test_pad2526_hd_videos.py).
# SLOTS and what follows from it are Spike 2's; layout(16) is Spike 3's.
MAGIC = 0x44485650
VERSION = 1
CHANNELS = 8
SLOTS = 4
MAX_W, MAX_H = 3840, 2176
SLOT_BYTES = MAX_W * MAX_H * 3 // 2
HDR = 4096
TOTAL = HDR + CHANNELS * SLOTS * SLOT_BYTES
OFF_NAT = 16                                  # u32 nat[CHANNELS][SLOTS]
OFF_HD = OFF_NAT + CHANNELS * SLOTS * 4       # u32 hd[CHANNELS][SLOTS]
OFF_W = OFF_HD + CHANNELS * SLOTS * 4
OFF_H = OFF_W + CHANNELS * SLOTS * 4


class layout:
    """Where things are in the shared frames of a rig whose ring has *slots*
    slots a channel (padvid.h's PADVID_SLOTS, set by the rig's build)."""

    def __init__(self, slots):
        n = CHANNELS * slots * 4
        self.slots = slots
        self.nat, self.hd, self.w, self.h = (OFF_NAT + i * n for i in range(4))
        self.total = HDR + CHANNELS * slots * SLOT_BYTES

    def cell(self, table, c, slot):
        return table + (c * self.slots + slot) * 4

    def frame(self, c, slot):
        return HDR + (c * self.slots + slot) * SLOT_BYTES


_BLOCK = 1 << 16


def key_of(f, size):
    """The name in the store of the open clip *f*, *size* bytes long: its
    length and a hash of its two ends and sixteen blocks between, about 1 MB
    read however long the clip is. The emulator asks for this while a clip is
    starting, so it cannot read a 60 MB file whole; two encodes that differ at
    all differ in these."""
    h = hashlib.blake2b(b"padhd%d:%d:" % (REV, size), digest_size=16)
    if size <= 20 * _BLOCK:
        f.seek(0)
        h.update(f.read(size))
    else:
        for i in range(18):
            f.seek((size - _BLOCK) * i // 17)
            h.update(f.read(_BLOCK))
    return h.hexdigest()


def key(path):
    with open(path, "rb") as f:
        return key_of(f, os.path.getsize(path))


def _mp4_boxes(buf, start, end):
    """Yield (type, body_start, body_end) for boxes in buf[start:end]."""
    off = start
    while off + 8 <= end:
        size = int.from_bytes(buf[off:off + 4], "big")
        typ = buf[off + 4:off + 8]
        body = off + 8
        if size == 1:
            if off + 16 > end:
                return
            size = int.from_bytes(buf[off + 8:off + 16], "big")
            body = off + 16
        elif size == 0:
            size = end - off
        if size < 8 or off + size > end:
            return
        yield typ, body, off + size
        off += size


def _mp4_child(buf, start, end, want):
    for typ, b, e in _mp4_boxes(buf, start, end):
        if typ == want:
            return b, e
    return None


def mp4_info(f, most=(MAX_W, MAX_H)):
    """(width, height, nframes, fps_num, fps_den) or None, from the moov box
    of the open clip *f*.

    Only the shapes Stern actually ships are accepted: one video trak with an
    avc1/hvc1-family sample entry, an mdhd timescale, and an stts table. Any
    surprise returns None and the caller falls back to ffprobe."""
    # Walk top-level boxes reading only headers, so a 60 MB mdat costs
    # one seek. moov is usually tens of KB; read it whole.
    moov = None
    while True:
        hdr = f.read(8)
        if len(hdr) < 8:
            break
        size = int.from_bytes(hdr[:4], "big")
        typ = hdr[4:8]
        skip = size - 8
        if size == 1:
            ext = f.read(8)
            if len(ext) < 8:
                break
            size = int.from_bytes(ext, "big")
            skip = size - 16
        elif size == 0:
            if typ == b"moov":
                moov = f.read()
            break
        if skip < 0:
            break
        if typ == b"moov":
            moov = f.read(skip)
            break
        f.seek(skip, 1)
    if not moov:
        return None
    n = len(moov)
    for typ, tb, te in _mp4_boxes(moov, 0, n):
        if typ != b"trak":
            continue
        mdia = _mp4_child(moov, tb, te, b"mdia")
        if not mdia:
            continue
        hdlr = _mp4_child(moov, mdia[0], mdia[1], b"hdlr")
        if not hdlr or moov[hdlr[0] + 8:hdlr[0] + 12] != b"vide":
            continue
        mdhd = _mp4_child(moov, mdia[0], mdia[1], b"mdhd")
        minf = _mp4_child(moov, mdia[0], mdia[1], b"minf")
        if not mdhd or not minf:
            return None
        ver = moov[mdhd[0]]
        timescale = int.from_bytes(
            moov[mdhd[0] + (20 if ver == 1 else 12):
                 mdhd[0] + (24 if ver == 1 else 16)], "big")
        stbl = _mp4_child(moov, minf[0], minf[1], b"stbl")
        if not stbl:
            return None
        stsd = _mp4_child(moov, stbl[0], stbl[1], b"stsd")
        stts = _mp4_child(moov, stbl[0], stbl[1], b"stts")
        if not stsd or not stts:
            return None
        # stsd: version/flags(4) entry_count(4), then the sample entry:
        # size(4) format(4) reserved(6) data_ref_index(2) pre_defined(16)
        # width(2) height(2) ...
        se = stsd[0] + 8
        if se + 36 > stsd[1]:
            return None
        w = int.from_bytes(moov[se + 32:se + 34], "big")
        h = int.from_bytes(moov[se + 34:se + 36], "big")
        # stts: version/flags(4) entry_count(4), then (count, delta) pairs.
        cnt = int.from_bytes(moov[stts[0] + 4:stts[0] + 8], "big")
        if stts[0] + 8 + cnt * 8 > stts[1]:
            return None
        nframes = 0
        deltas = {}
        for i in range(cnt):
            p = stts[0] + 8 + i * 8
            sc = int.from_bytes(moov[p:p + 4], "big")
            sd = int.from_bytes(moov[p + 4:p + 8], "big")
            nframes += sc
            deltas[sd] = deltas.get(sd, 0) + sc
        if not nframes or not timescale or not deltas:
            return None
        # The rate the guest paces on is the DOMINANT sample delta; a
        # last-sample runt (common in encoders) must not change it.
        delta = max(deltas, key=deltas.get)
        if not delta:
            return None
        if not w or not h or w > most[0] or h > most[1]:
            return None
        return w, h, nframes, timescale, delta
    return None


def name(k, size):
    """The file a clip's *size* copy is stored under. Two letters of folder,
    so thousands of clips do not sit in one."""
    return os.path.join(k[:2], "%s-%d.mp4" % (k, size))


def scale_for(size, fb_w):
    """How much bigger the game's screen is drawn; 1.0 = as the game draws it."""
    want = SIZES.get(size)
    return want / float(fb_w) if want and fb_w and want > fb_w else 1.0


def target(w, h, size, fb_w):
    """A clip's size in the store: the same share of the bigger screen it had
    of the game's own, whole pairs of pixels, never past what a slot holds."""
    s = min(scale_for(size, fb_w), MAX_W / float(w), MAX_H / float(h))
    return int(round(w * s / 2.0)) * 2, int(round(h * s / 2.0)) * 2


def load(path):
    """{"size": 0|1080|2160, "store": folder} from the settings file."""
    out = {"size": 0, "store": ""}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                k, eq, v = line.strip().partition("=")
                if k == "size" and eq:
                    out["size"] = int(v)
                elif k == "store" and eq:
                    out["store"] = v
    except (OSError, ValueError):
        return {"size": 0, "store": ""}
    if out["size"] not in SIZES or not out["store"]:
        out["size"] = 0
    return out


def save(path, size, store):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("# sharper videos in the emulator (hdvideo.py)\n"
                "size=%d\nstore=%s\n" % (size if size in SIZES else 0, store))
    os.replace(tmp, path)


def here(path):
    """A folder the Windows app wrote down, as this side of WSL sees it."""
    if os.name != "nt" and path[1:2] == ":" and path[2:3] in ("\\", "/"):
        return "/mnt/%s/%s" % (path[0].lower(), path[3:].replace("\\", "/"))
    return path


def main(argv):
    fb_w, conf = 1360, os.path.join(os.path.expanduser("~"), ".pad-rig", CONF_NAME)
    it = iter(argv)
    for a in it:
        if a == "--fb":
            fb_w = int(next(it).lower().split("x")[0])
        elif a == "--conf":
            conf = next(it)
    s = load(conf)
    if not s["size"]:
        print("0")
        return 0
    print("%d %.6f %s" % (s["size"], scale_for(s["size"], fb_w), here(s["store"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
