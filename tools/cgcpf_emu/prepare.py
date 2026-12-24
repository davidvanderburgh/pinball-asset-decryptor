#!/usr/bin/env python3
"""prepare.py <image> [cache] - carve Pulp Fiction's root filesystem out of
CGC's card image, once, for run_game.sh.

CGC ships Pulp Fiction as a BeagleBone SD-card "installer": a small boot
partition, and an ext4 partition holding /emmc.img - the image the installer
writes to the board's eMMC.  The game runs from that eMMC image's second
partition (Ubuntu 12.10, the game in /home/ubuntu/pin).  So the rootfs is a
partition inside a file inside a partition; /emmc.img is fragmented, so this
reads it through its ext4 extent map (debugfs), and writes the rootfs as a
sparse <cache>/<build>/rootfs.img that run_game.sh mounts read-only.

An image that is itself the eMMC image (no /emmc.img) is taken as it is.
Only Pulp Fiction is taken: the WPC remakes and Cactus Canyon run CGC's
PinMAME-based program (another rig); anything without /home/ubuntu/pin/pin
exits 4.

The build is named after the image and keyed by its size and date
(PulpFiction102-1a2b3c4d), so a card written again under the same name is
carved again, and the same card starts at once the next time.  A build is
3.4 GB, so older builds of the same file name are dropped once the new one is
ready, except one a rig is running.

Prints `progress <pct>` lines while it carves and `build=<folder>` last.
Exit: 0 ok, 3 not enough disk space, 4 not Pulp Fiction, 5 could not read it.
Needs debugfs (e2fsprogs).
"""
import glob
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys

BS_CHUNK = 1 << 20


def refuse(code, why):
    sys.stderr.write("prepare.py: %s\n" % why)
    sys.exit(code)


def build_name(img):
    """The build's folder name: the image's name, and a key of its size and date."""
    st = os.stat(img)
    name = re.sub(r"(Installer)?\.img$", "", os.path.basename(img), flags=re.I)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name) or "card"
    return "%s-%s" % (name, hashlib.md5(b"%d-%d" % (st.st_size, int(st.st_mtime))).hexdigest()[:8])


def prune(cache, keep):
    """Drop the other builds of *keep*'s file name (one with no key is from before builds had one)."""
    base = keep.rsplit("-", 1)[0]
    running = set()
    for f in glob.glob(os.path.join(os.path.dirname(cache.rstrip("/")), "rig*", "build")):
        with open(f, encoding="utf-8") as fh:
            build = fh.read().strip()
        if os.path.exists(os.path.join(os.path.dirname(f), "game.pid")):
            running.add(os.path.basename(build))
    for n in sorted(os.listdir(cache)):
        old = n == base or re.fullmatch(re.escape(base) + r"-[0-9a-f]{8}", n)
        if old and n != keep and n not in running:
            shutil.rmtree(os.path.join(cache, n), ignore_errors=True)
            print("removed the older build %s" % n, flush=True)


def debugfs(img, offset, cmd):
    r = subprocess.run(["debugfs", "-R", cmd, "%s?offset=%d" % (img, offset)],
                       capture_output=True, text=True)
    return r.stdout


def partitions(read):
    mbr = read(0, 512)
    if mbr[510:512] != b"\x55\xaa":
        return []
    out = []
    for i in range(4):
        e = mbr[0x1BE + 16 * i:0x1CE + 16 * i]
        start, count = struct.unpack("<II", e[8:16])
        if count:
            out.append((i + 1, e[4], start * 512, count * 512))
    return out


def extents(img, offset, path):
    """[(logical_first, logical_last, physical_first)] in fs blocks, and
    the block size, for <path> in the ext fs at <offset> of <img>."""
    bs = 4096
    m = re.search(r"Block size:\s+(\d+)", debugfs(img, offset, "stats"))
    if m:
        bs = int(m.group(1))
    out = []
    rows = debugfs(img, offset, "dump_extents " + path).splitlines()
    depth = 0
    for line in rows:
        m = re.match(r"\s*(\d+)/\s*(\d+)\s", line)
        if m:
            depth = max(depth, int(m.group(2)))
    for line in rows:
        m = re.match(r"\s*(\d+)/\s*(\d+)\s+\d+/\s*\d+\s+(\d+)\s*-\s*(\d+)\s+(\d+)\s*-\s*(\d+)\s+\d+\s*(\S*)",
                     line)
        if m and int(m.group(1)) == depth and "Uninit" not in m.group(7):
            out.append((int(m.group(3)), int(m.group(4)), int(m.group(5))))
    return out, bs


class Nested:
    """A file inside an ext fs inside an image, read through its extents."""

    def __init__(self, img, fs_offset, path):
        self.f = open(img, "rb")
        self.base = fs_offset
        self.ext, self.bs = extents(img, fs_offset, path)
        if not self.ext:
            refuse(5, "no extents for %s" % path)

    def read(self, off, n):
        out = bytearray()
        while n > 0:
            lb = off // self.bs
            within = off % self.bs
            e = next((x for x in self.ext if x[0] <= lb <= x[1]), None)
            if e is None:                       # a hole: zeros to the next extent
                nxt = min((x[0] for x in self.ext if x[0] > lb), default=lb + 1)
                take = min(n, (nxt - lb) * self.bs - within)
                out += bytes(take)
            else:
                take = min(n, (e[1] - lb + 1) * self.bs - within)
                self.f.seek(self.base + (e[2] + lb - e[0]) * self.bs + within)
                out += self.f.read(take)
            off += take
            n -= take
        return bytes(out)


class Plain:
    def __init__(self, img):
        self.f = open(img, "rb")

    def read(self, off, n):
        self.f.seek(off)
        return self.f.read(n)


def find_emmc(img):
    """The eMMC image, as something with read(off, n)."""
    plain = Plain(img)
    for _, ptype, off, _ in partitions(plain.read):
        if ptype == 0x83 and "Inode:" in debugfs(img, off, "stat /emmc.img"):
            return Nested(img, off, "/emmc.img"), "installer partition at %d" % off
    return plain, "the image itself"


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    img = os.path.abspath(argv[0])
    here = os.path.dirname(os.path.abspath(__file__))
    cache = argv[1] if len(argv) > 1 else subprocess.run(
        ["bash", "-c", '. "%s/cgcpfpath.sh"; echo "$CGCPF_CACHE"' % here],
        capture_output=True, text=True).stdout.strip()
    if not os.path.isfile(img):
        refuse(2, "no such image: %s" % img)
    name = build_name(img)
    out_dir = os.path.join(cache, name)
    out = os.path.join(out_dir, "rootfs.img")
    if os.path.exists(os.path.join(out_dir, ".ready")):
        os.utime(os.path.join(out_dir, ".ready"))
        print("build=" + out_dir)
        return
    os.makedirs(cache, exist_ok=True)
    emmc, where = find_emmc(img)
    parts = [p for p in partitions(emmc.read) if p[1] == 0x83]
    if not parts:
        refuse(4, "no Linux partition in the card image (%s)" % where)
    os.makedirs(out_dir, exist_ok=True)
    # the rootfs: the Linux partition with the game in it (p2 on Pulp Fiction)
    for num, _, off, size in parts:
        sys.stderr.write("prepare.py: carving partition %d (%d MB) from %s\n"
                         % (num, size >> 20, where))
        # what the card's own size says it can take, and a little over
        need, free = size + (256 << 20), shutil.disk_usage(cache).free
        if free < need:
            refuse(3, "need about %d MB free in %s, have %d MB" % (need >> 20, cache, free >> 20))
        with open(out + ".tmp", "wb") as o:
            done, said = 0, -1
            while done < size:
                n = min(BS_CHUNK, size - done)
                chunk = emmc.read(off + done, n)
                if chunk.count(0) == len(chunk):
                    o.seek(n, 1)                      # keep it sparse
                else:
                    o.write(chunk)
                done += n
                if done * 100 // size > said:
                    said = done * 100 // size
                    print("progress %d" % said, flush=True)
            o.truncate(size)
        if "Inode:" in debugfs(out + ".tmp", 0, "stat /home/ubuntu/pin/pin"):
            os.replace(out + ".tmp", out)
            break
        os.remove(out + ".tmp")
    else:
        shutil.rmtree(out_dir, ignore_errors=True)
        refuse(4, "no /home/ubuntu/pin/pin: not Pulp Fiction "
                  "(the WPC remakes and Cactus Canyon are another rig)")
    with open(os.path.join(out_dir, ".pad_source"), "w") as f:
        f.write(img + "\n")
    with open(os.path.join(out_dir, ".ready"), "w") as f:
        f.write("")
    prune(cache, name)
    print("build=" + out_dir)


if __name__ == "__main__":
    main(sys.argv[1:])
