"""s1pic.py <work dir> <out.png> - what a Spike 1 game's display shows now, for a
save state's picture (PAD-2723). Plain python for the dot matrix (a rig need not
have PIL); the 2012 home models' two segment displays are drawn by s1alpha, which
wants PIL. No display yet, or a blank one: no file, and exit 1."""
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import s1alpha  # noqa: E402
import s1dmd  # noqa: E402

DOT = 2             # pixels to a dot, with no gap: the tile it is shown in is about this wide


def last_frame(cap, size):
    n = os.path.getsize(cap) // size
    # a frame may be half written: the one before it is whole
    with open(cap, "rb") as f:
        for i in (n - 1, n - 2):
            if i >= 0:
                f.seek(i * size)
                b = f.read(size)
                if len(b) == size:
                    return b
    return None


def dots_png(frame):
    w, h = s1dmd.WIDTH * DOT, s1dmd.HEIGHT * DOT
    raw = bytearray()
    for row in s1dmd.decode_frame(frame):
        line = bytearray(b"\0")
        for v in row:
            c = v * 17
            line += bytes((c, int(c * 0.55), 0)) * DOT
        raw += bytes(line) * DOT

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def main(argv):
    work, out = argv
    cap = os.path.join(work, "spi0.cap")
    try:                                # start.sh writes which display this title has
        with open(os.path.join(work, "s1display"), encoding="utf-8") as f:
            alpha = "alphanumeric" in f.read()
    except OSError:
        alpha = False
    frame = last_frame(cap, s1alpha.FRAME_BYTES if alpha else s1dmd.FRAME_BYTES)
    if not frame or not any(frame):
        return 1
    if alpha:
        s1alpha.render_image(s1alpha.decode_frame(frame), scale=4, gap=1).save(out, "PNG")
    else:
        with open(out, "wb") as f:
            f.write(dots_png(frame))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
