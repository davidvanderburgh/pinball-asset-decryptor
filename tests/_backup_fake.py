"""Small Clonezilla backups for the tests (PAD-2426): partclone v2 images,
ISO 9660 + Rock Ridge files, GPT and MBR disks, around one real 4 MB ext4
filesystem (``data/mini_ext4.img.gz``, made with mke2fs from made-up files)."""

import gzip
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
BIG = b"".join(b"%08d" % i for i in range(40000))
SECTOR = 2048


def mini_ext4():
    with open(os.path.join(HERE, "data", "mini_ext4.img.gz"), "rb") as f:
        return gzip.decompress(f.read())


def partclone(raw, bs=1024, bpc=7, csize=4, fs=b"EXTFS"):
    """*raw* as partclone v2 writes it: blocks of zeros left out."""
    total = len(raw) // bs
    blocks = [raw[i * bs:(i + 1) * bs] for i in range(total)]
    used = [i for i, b in enumerate(blocks) if b.strip(b"\0")]
    bitmap = bytearray((total + 7) // 8)
    for i in used:
        bitmap[i >> 3] |= 1 << (i & 7)
    head = (b"partclone-image".ljust(16, b"\0") + b"0.3.20".ljust(14, b"\0")
            + b"0002" + struct.pack("<H", 0xC0DE))
    head += fs.ljust(16, b"\0") + struct.pack(
        "<4QI", total * bs, total, len(used), len(used), bs)
    head += struct.pack("<IHHHHIBB", 18, 2, 64, 0x20, csize, bpc, 1, 1)
    out = [head + b"HCRC", bytes(bitmap), b"BCRC"]    # the bitmap's own is always there
    for n, i in enumerate(used, 1):
        out.append(blocks[i])
        if n % bpc == 0:
            out.append(b"C" * csize)
    return b"".join(out)


def partclone_v1(raw, bs=1024, fs=b"EXTFS"):
    """The 2018 format: a byte per block, a checksum after every one."""
    blocks = [raw[i:i + bs] for i in range(0, len(raw), bs)]
    used = [b for b in blocks if b.strip(b"\0")]
    head = (b"partclone-image" + fs.ljust(15, b"\0") + b"0001" + bytes(2)
            + struct.pack("<I3Q", bs, len(raw), len(blocks), len(used)))
    return (head.ljust(4160, b"\0")
            + bytes(1 if b.strip(b"\0") else 0 for b in blocks)
            + b"BiTmAgIc" + b"".join(b + b"CRC4" for b in used))


def _record(name, lba, size, flags, rr=None, ce=None):
    use = b""
    if rr is not None:
        use += b"NM" + bytes([5 + len(rr), 1, 0]) + rr
    if ce is not None:
        block, off, n = ce
        use += b"CE" + bytes([28, 1]) + b"".join(
            struct.pack("<I", v) + struct.pack(">I", v) for v in (block, off, n))
    pad = b"" if len(name) % 2 else b"\0"
    body = (b"\0" + struct.pack("<I", lba) + struct.pack(">I", lba)
            + struct.pack("<I", size) + struct.pack(">I", size) + bytes(7)
            + bytes([flags]) + b"\0\0" + bytes(4) + bytes([len(name)])
            + name + pad + use)
    if len(body) % 2 == 0:
        body += b"\0"
    return bytes([len(body) + 1]) + body


def iso(files, extent=None, long_names=False):
    """An ISO of ``{"/dir/name": bytes}``.  *extent* splits files into extents
    of that many bytes (a multiple of 2048); *long_names* puts half of each
    Rock Ridge name in a continuation area."""
    dirs = {""}
    for p in files:
        parts = p.strip("/").split("/")[:-1]
        for i in range(len(parts)):
            dirs.add("/".join(parts[:i + 1]))
    dirs = sorted(dirs)
    lba = {d: 20 + 4 * i for i, d in enumerate(dirs)}
    cont = 20 + 4 * len(dirs)
    image = {}
    conts = bytearray()
    pos = cont + 4
    kids = {d: [] for d in dirs}
    for d in dirs[1:]:
        kids[d.rpartition("/")[0]].append((d.rpartition("/")[2], lba[d], 4 * SECTOR, 2))
    for p, data in files.items():
        folder, _s, name = p.strip("/").rpartition("/")
        step = extent or max(len(data), 1)
        chunks = [data[i:i + step] for i in range(0, len(data), step)] or [b""]
        for i, c in enumerate(chunks):
            image[pos] = c
            kids[folder].append((name, pos, len(c), 0 if i == len(chunks) - 1 else 0x80))
            pos += len(c) // SECTOR + 2
    for d in dirs:
        out = _record(b"\0", lba[d], 4 * SECTOR, 2) + _record(b"\1", 20, 4 * SECTOR, 2)
        sect = len(out)
        for i, (name, at, size, flags) in enumerate(kids[d]):
            raw, ce = name.encode(), None
            if long_names:
                half = len(raw) // 2
                rest = b"NM" + bytes([5 + len(raw) - half, 1, 0]) + raw[half:]
                ce = (cont, len(conts), len(rest))
                conts += rest
                raw = raw[:half]
            r = _record(b"F%03d.;1" % i if not flags & 2 else b"D%03d" % i,
                        at, size, flags, raw, ce)
            if sect % SECTOR + len(r) > SECTOR:
                fill = SECTOR - sect % SECTOR
                out += bytes(fill)
                sect += fill
            out += r
            sect += len(r)
        image[lba[d]] = out.ljust(4 * SECTOR, b"\0")
    image[cont] = bytes(conts)
    pvd = bytearray(SECTOR)
    pvd[:6] = b"\x01CD001"
    root = _record(b"\0", 20, 4 * SECTOR, 2)
    pvd[156:156 + len(root)] = root
    image[16] = bytes(pvd)
    buf = bytearray(pos * SECTOR)
    for at, data in image.items():
        buf[at * SECTOR:at * SECTOR + len(data)] = data
    return bytes(buf)


def mbr(parts, sectors=None):
    """A disk of ``[(type, lba, bytes), ...]``."""
    end = max(lba * 512 + len(d) for _t, lba, d in parts)
    buf = bytearray(end)
    for i, (ptype, lba, data) in enumerate(parts):
        struct.pack_into("<B3xB3xII", buf, 446 + 16 * i, 0, ptype, lba, len(data) // 512)
        buf[lba * 512:lba * 512 + len(data)] = data
    buf[510:512] = b"\x55\xaa"
    return bytes(buf)


def gpt(parts):
    """A GPT disk of ``[(name, lba, bytes), ...]``."""
    end = max(lba * 512 + len(d) for _n, lba, d in parts)
    buf = bytearray(end)
    struct.pack_into("<B3xB3xII", buf, 446, 0, 0xEE, 1, end // 512)
    buf[510:512] = b"\x55\xaa"
    buf[512:520] = b"EFI PART"
    struct.pack_into("<QII", buf, 512 + 72, 2, 128, 128)
    for i, (name, lba, data) in enumerate(parts):
        e = 1024 + i * 128
        buf[e:e + 16] = b"\x11" * 16
        struct.pack_into("<QQ", buf, e + 32, lba, lba + len(data) // 512 - 1)
        n = name.encode("utf-16le")
        buf[e + 56:e + 56 + len(n)] = n
        buf[lba * 512:lba * 512 + len(data)] = data
    return bytes(buf)


def split(data, n):
    """*data* in *n* parts, as ``split`` names them."""
    step = len(data) // n + 1
    return [(".a" + "abcdefgh"[i], data[i * step:(i + 1) * step]) for i in range(n)]
