"""hdvideo.py - the emulator's own bigger copies of a game's videos (PAD-2526).

A Spike 2 machine plays a clip only at its slot's own size, so a 1080p or 4K
copy never goes on a card. It lives in a store on this computer, named after
the ORIGINAL clip's content, and the emulator shows it in place of the
original: padvidhost.py decodes both in step, padglhost draws the bigger one
(padvidhd.h). The game itself never knows.

Shared by the app (core/hd_videos.py, which makes the copies), watch.sh and
padvidhost.py, so it imports nothing outside the standard library.

    python hdvideo.py                     the setting, for watch.sh:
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

# ---- padvidhd.h, the frames: keep in step (tests/test_pad2526_hd_videos.py)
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

_BLOCK = 1 << 16


def key(path):
    """The clip's name in the store: its length and a hash of its two ends and
    sixteen blocks between, about 1 MB read however long the clip is. The
    emulator asks for this while a clip is starting, so it cannot read a
    60 MB file whole; two encodes that differ at all differ in these."""
    size = os.path.getsize(path)
    h = hashlib.blake2b(b"padhd%d:%d:" % (REV, size), digest_size=16)
    with open(path, "rb") as f:
        if size <= 20 * _BLOCK:
            h.update(f.read())
        else:
            for i in range(18):
                f.seek((size - _BLOCK) * i // 17)
                h.update(f.read(_BLOCK))
    return h.hexdigest()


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
        f.write("# sharper videos in the Spike 2 emulator (hdvideo.py)\n"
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
