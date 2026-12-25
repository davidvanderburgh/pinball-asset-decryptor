#!/usr/bin/env python3
"""PAD-2408: mks3multi.py proven on small, real Spike 3 cards.

    sudo python3 tools/spike3_emu/s3multi_selftest.py [--work DIR] [--only NAME] [--keep]

The cards are made here (LUKS2 over ext4 in the partitions of a Stern card, with a throwaway key), so
nothing of Stern's is needed: build, the compact layout, the check and what it must catch, an update
that brings another release's system, and that update killed after each of its steps and run again.
Needs root, cryptsetup and e2fsprogs. The tests run it (tests/test_pad2408_s3multi.py).
"""
import argparse
import concurrent.futures
import contextlib
import io
import json
import os
import random
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "spike2_emu"), os.path.join(HERE, "..", "..")]

import mks3multi as mk                                                # noqa: E402

SEG = 16 << 20                                  # the encryption header in front of each filesystem
MB = 1 << 20
#: partition -> (first sector, size of its filesystem)
P2, P3, P4 = 131073, 131073 + (SEG + 24 * MB) // 512, 131073 + (2 * SEG + 28 * MB) // 512
P5 = P4 + 1
P6 = P5 + 1 + (SEG + 4 * MB) // 512
FS = {2: 24 * MB, 3: 4 * MB, 5: 4 * MB, 6: 600 * MB}
AT = {2: P2, 3: P3, 5: P5 + 0, 6: P6}
TOTAL = (P6 + (SEG + FS[6]) // 512) * 512 + 4096


def run(cmd, **kw):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    if r.returncode:
        raise SystemExit("%s: %s" % (" ".join(cmd), r.stdout.decode("utf-8", "replace")))
    return r.stdout


def games_tree(d, seed, version, common):
    """A stand-in for a game's /games: a program, links, a hard link, a file with a hole, an attribute."""
    rng = random.Random("%s %s" % (seed, version))
    prog = os.path.join(d, seed)
    os.makedirs(os.path.join(prog, "scenes"))
    os.makedirs(os.path.join(d, "spk", "index"))
    os.makedirs(os.path.join(d, "conagent"))
    files = {seed + "/game": b"\x7fELF" + rng.randbytes(MB), seed + "/image.bin": rng.randbytes(5 * MB),
             seed + "/common.bin": common, "spk/index/" + seed: version.encode(), "conagent/run": b"#!/bin/sh\n",
             seed + "/empty": b""}
    files.update((seed + "/scenes/%d" % i, rng.randbytes(rng.randrange(60000))) for i in range(40))
    files[seed + "/scenes/1"] = common[:9000]    # hard linked below, the same bytes in every release
    for p, b in files.items():
        with open(os.path.join(d, p), "wb") as f:
            f.write(b)
    with open(os.path.join(prog, "holes"), "wb") as f:
        f.write(b"head")
        f.seek(9 * MB)
        f.write(b"tail")
    os.link(os.path.join(prog, "scenes/1"), os.path.join(prog, "scenes/one"))
    os.symlink(seed + "/game", os.path.join(d, "game"))
    os.symlink("nowhere/at all", os.path.join(prog, "dangling"))
    os.chmod(os.path.join(prog, "game"), 0o755)
    os.chown(os.path.join(prog, "image.bin"), 1000, 1001)
    with contextlib.suppress(OSError):
        os.setxattr(os.path.join(prog, "game"), "user.pad", b"kept")
    t = 1_600_000_000 + rng.randrange(10 ** 7)   # each release stamps every file anew
    for root, dirs, fs in os.walk(d, topdown=False):
        for n in dirs + fs:
            os.utime(os.path.join(root, n), (t, t), follow_symlinks=False)


def make_card(work, name, seed, version, key):
    """A card image like a release: signed boot partition, rootfs, two empty partitions, /games."""
    path = os.path.join(work, name)
    rng = random.Random("sys %s %s" % (seed, version))
    with open(path, "wb") as f:
        f.truncate(TOTAL)
        mbr = bytearray(rng.randbytes(440) + rng.randbytes(4) + bytes(68))
        end = TOTAL // 512
        for i, (typ, lba, n) in enumerate(((0x0C, 1, 131072), (0x83, P2, P3 - P2), (0x83, P3, P4 - P3),
                                           (0x0F, P4 - 0, end - P4))):
            mbr[446 + i * 16 + 4] = typ
            struct.pack_into("<II", mbr, 446 + i * 16 + 8, lba, n)
        mbr[510:] = b"\x55\xaa"
        f.write(mbr)
        f.write(rng.randbytes(3 * MB))           # the boot partition's files, a hole after them
        f.seek(P4 * 512)
        ebr = bytearray(512)
        ebr[446 + 4], ebr[462 + 4] = 0x83, 0x0F
        struct.pack_into("<II", ebr, 446 + 8, 1, (SEG + FS[5]) // 512)
        struct.pack_into("<II", ebr, 462 + 8, P6 - 1 - P4, (SEG + FS[6]) // 512 + 1)
        ebr[510:] = b"\x55\xaa"
        f.write(ebr)
        f.seek((P6 - 1) * 512)
        ebr = bytearray(512)
        ebr[446 + 4] = 0x83
        struct.pack_into("<II", ebr, 446 + 8, 1, (SEG + FS[6]) // 512)
        ebr[510:] = b"\x55\xaa"
        f.write(ebr)
    for part, size in FS.items():
        tree = os.path.join(work, "tree-%s-p%d" % (name, part))
        os.makedirs(tree)
        if part == 2:
            os.makedirs(os.path.join(tree, "usr"))
            for i in range(12):
                with open(os.path.join(tree, "usr", "lib%d" % i), "wb") as f:
                    f.write(rng.randbytes(700000))
        elif part == 6:
            games_tree(tree, seed, version, COMMON)
        loop = mk._free_loop(["-o", str(AT[part] * 512 if part != 5 else (P4 + 1) * 512),
                              "--sizelimit", str(SEG + size), path], path)
        dm = "s3self_%d_%d_%s" % (os.getpid(), part, os.path.basename(loop))
        try:
            run(["cryptsetup", "luksFormat", "-q", "--type", "luks2", "--cipher", "aes-xts-plain64", "--key-size",
                 "256", "--sector-size", "512", "--pbkdf", "pbkdf2", "--pbkdf-force-iterations", "1000", "--hash",
                 "sha256", "--key-file", key, loop])
            run(["cryptsetup", "open", "--key-file", key, loop, dm])
            try:
                run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, "/dev/mapper/" + dm])
            finally:
                run(["cryptsetup", "close", dm])
        finally:
            run(["losetup", "-d", loop])
        if part != 6:
            shutil.rmtree(tree)
    return path


COMMON = random.Random("common").randbytes(3 * MB)


class Bench:
    def __init__(self, work, make=True):
        self.work = work
        self.outside = open("/proc/self/ns/mnt", "rb")    # before the tool makes its mounts its own
        self.key = os.path.join(work, "key.bin")
        self.keyfile = os.path.join(work, "padkeys.json")
        self.sel = os.path.join(work, "sel")
        names = [("a1", "alpha_le-0_82_0.Release.raw", "alpha", "0.82"), ("a2", "alpha_le-0_88_0.Release.raw", "alpha", "0.88"),
                 ("b", "bravo_pro-1_00_0.Release.raw", "bravo", "1.00"), ("c", "charlie_le-1_10_0.Release.raw", "charlie", "1.10"),
                 ("d", "delta_le-1_20_0.Release.raw", "delta", "1.20")]
        for k, n, _s, _v in names:
            setattr(self, k, os.path.join(work, n))
        self.trees = {os.path.join(work, n): os.path.join(work, "tree-%s-p6" % n) for _k, n, _s, _v in names}
        if not make:
            return
        with open(self.key, "wb") as f:
            f.write(os.urandom(32))
        with open(self.keyfile, "w", encoding="utf-8") as f:
            json.dump({"otp_keyfile": self.key}, f)
        os.makedirs(self.sel)
        for n in ("s3select", "padselect.sh", "font.ttf"):
            with open(os.path.join(self.sel, n), "w", encoding="utf-8") as f:
                f.write("stand-in " + n)
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda x: make_card(work, x[1], x[2], x[3], self.key), names))

    # ---- the tool, as the app runs it
    def tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = mk.main(list(argv))
        return rc, out.getvalue()

    def images(self, paths):
        return ["--primary", paths[0]] + [x for p in paths[1:] for x in ("--extra", p)]

    def ok(self, *argv):
        rc, out = self.tool(*argv)
        assert rc == 0, out
        return out

    def build(self, name, paths, *more):
        out = os.path.join(self.work, name)
        self.ok("build", *self.images(paths), "--out", out, "--selector-dir", self.sel, "--keyfile", self.keyfile,
                "--force", *more)
        return out

    def update_args(self, card, paths):
        return ["update", "--card", card, *self.images(paths), "--selector-dir", self.sel, "--keyfile", self.keyfile]

    def verify(self, card):
        return self.tool("verify", "--card", card, "--keyfile", self.keyfile)

    @contextlib.contextmanager
    def mounted(self, card, rw=False):
        tmp = tempfile.mkdtemp(prefix="s3self_", dir="/var/tmp")
        try:
            with mk.games_mounted(mk.Card(card, self.keyfile), card, rw, os.path.join(tmp, "m")) as m:
                yield m
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def part(self, card, n):
        """The bytes of partition *n* that are worth keeping, and only those."""
        at, end = {3: (P3, P4), 5: (P4, P6 - 1)}[n]
        with open(card, "rb") as f:
            f.seek(at * 512)
            return f.read((end - at) * 512)

    def holds(self, card, paths, compact=False):
        """*card* holds *paths* and nothing else, byte for byte, on image 0's system, on a sound filesystem."""
        rc, out = self.verify(card)
        assert rc == 0, out
        assert out.count("all as they were written") == len(paths) and out.count("system p") == 2, out
        with self.mounted(card) as m:
            pad = os.path.join(m, "pad")
            assert sorted(n for n in os.listdir(pad) if n.startswith(("img", ".pad", "update"))) \
                == ["img%d" % i for i in range(len(paths))], os.listdir(pad)
            for i, p in enumerate(paths):
                src, dst = self.trees[p], os.path.join(pad, "img%d" % i)
                want, got = mk.dir_manifest(src), mk.dir_manifest(dst)
                if compact:
                    want, got = mk._untimed(want), mk._untimed(got)
                assert want == got, (i, sorted(set(want.items()) ^ set(got.items()))[:4])
                assert mk.hash_tree(src) == mk.hash_tree(dst), i
                for rel in want:
                    s, d = (os.lstat(os.path.join(x, rel)) for x in (src, dst))
                    assert (s.st_mode, s.st_uid, s.st_gid) == (d.st_mode, d.st_uid, d.st_gid), rel
                prog = next(n for n in os.listdir(dst) if os.path.isfile(os.path.join(dst, n, "game")))
                assert os.getxattr(os.path.join(dst, prog, "game"), "user.pad") == b"kept"
            b = mk._load_json(os.path.join(pad, "build.json"))
            assert not b.get("updating") and all(r["stamp"] and r["files"] for r in b["images"]), b
        ks = mk._key_source(self.keyfile, paths[0])
        with open(paths[0], "rb") as f, open(card, "rb") as g:
            assert f.read(446) == g.read(446), "boot code"
            for pieces in mk.system_pieces(paths[0], mk.used_pieces(paths[0], ks)).values():
                for o, n in pieces:
                    f.seek(o)
                    g.seek(o)
                    assert f.read(n) == g.read(n), "system at %d" % o
        self.fsck(card)

    def fsck(self, card):
        from pinball_decryptor.core import dmcrypt
        c = mk.Card(card, self.keyfile)
        loop = mk._free_loop(["-r", "-o", str(c.part_offset), "--sizelimit", str(c.part_bytes), card], card)
        name = "s3self_fsck_%d_%s" % (os.getpid(), os.path.basename(loop))
        try:
            dmcrypt.open_crypt(name, loop, c.segment_offset // 512, (c.part_bytes - c.segment_offset) // 512, c.key,
                               readonly=True)
            try:
                run(["e2fsck", "-fn", "/dev/mapper/" + name])
            finally:
                dmcrypt.close_crypt(name)
        finally:
            run(["losetup", "-d", loop])

    def copy(self, card, name):
        out = os.path.join(self.work, name)
        run(["cp", "--sparse=always", card, out])
        return out

    # ---- the tests
    def test_build(self):
        card = self.build("m-build.raw", [self.a1, self.b, self.c])
        self.holds(card, [self.a1, self.b, self.c])
        assert os.stat(card).st_blocks * 512 < 0.5 * TOTAL, "the free blocks are holes"
        assert os.path.getsize(card) == TOTAL

    def test_compact(self):
        card = self.build("m-compact.raw", [self.a1, self.b, self.a2], "--layout", "store")
        self.holds(card, [self.a1, self.b, self.a2], compact=True)
        with self.mounted(card) as m:
            a, b = (os.stat(os.path.join(m, "pad", d, "common.bin")) for d in ("img0/alpha", "img1/bravo"))
            assert a.st_ino == b.st_ino
        self.ok(*self.update_args(card, [self.a2, self.d, self.b]))
        self.holds(card, [self.a2, self.d, self.b], compact=True)

    def test_check_catches(self):
        """A byte that changed anywhere it matters fails the check; the free blocks do not count."""
        card = self.build("m-check.raw", [self.a1, self.b])
        with self.mounted(card) as m:
            at = {n: mk._first_block(os.path.join(m, "pad", n)) for n in ("img0/alpha/image.bin", "img1/bravo/scenes/7")}
        c = mk.Card(card, self.keyfile)
        spots = [(c.part_offset + c.segment_offset + v + 5, k.split("/")[0] + " contents", 1) for k, v in at.items()]
        spots.append((c.part_offset + c.segment_offset + at["img0/alpha/image.bin"] + MB, "img0 contents", 65536))
        spots.append((512 + 2 * MB, "system p1", 1))
        areas = mk.system_pieces(card, mk.used_pieces(card, mk._key_source(self.keyfile, card)))
        spots.append((areas["p2"][-1][0] + 1000, "system p2", 1))
        for off, what, n in spots:
            with open(card, "r+b") as f:
                f.seek(off)
                was = f.read(n)
                f.seek(off)
                f.write(bytes(n) if n > 1 else bytes([was[0] ^ 1]))
            rc, out = self.verify(card)
            assert rc == 1 and what in out.splitlines()[-1], (what, out)
            with open(card, "r+b") as f:
                f.seek(off)
                f.write(was)
        assert self.verify(card)[0] == 0
        with self.mounted(card, True) as m:
            os.unlink(os.path.join(m, "pad", mk.HASHES))
        rc, out = self.verify(card)
        assert rc == 0 and "contents: not checked" in out, out

    def test_check_record(self):
        """PAD-2458: a card copied to a Windows drive (played here) is checked against the record of what was
        written: it catches what the full check does, and is never believed about a card that changed."""
        mk.AS_WINDOWS = True
        more = ("--workdir", os.path.join(self.work, "wd-record"))
        quick, full = "all as it was written", "all as they were written"
        card = self.build("m-record.raw", [self.a1, self.b], *more)
        rec = card + mk.CHECK_SUFFIX
        assert os.listdir(more[1]) == [], "nothing is left where the card was put together"
        with open(rec, encoding="utf-8") as f:
            text = f.read()
        rc, out = self.verify(card)
        assert rc == 0 and quick in out and full not in out and "system p" not in out, out
        with self.mounted(card) as m:
            at = {n: mk._first_block(os.path.join(m, "pad", n)) for n in ("img0/alpha/image.bin", "img1/bravo/scenes/7")}
        c, st = mk.Card(card, self.keyfile), os.stat(card)
        areas = mk.system_pieces(card, mk.used_pieces(card, mk._key_source(self.keyfile, card)))
        spots = [(c.part_offset + c.segment_offset + v + 5, k.split("/")[0] + " contents") for k, v in at.items()]
        spots += [(512 + 2 * MB, "system p1"), (512 + 9 * MB, "system p1"), (areas["p2"][-1][0] + 1000, "system p2")]
        for off, what in spots:                  # one byte, the file's time put back: the disk's own fault
            with open(card, "r+b") as f:
                f.seek(off)
                was = f.read(1)
                f.seek(off)
                f.write(bytes([was[0] ^ 1]))
            os.utime(card, ns=(st.st_atime_ns, st.st_mtime_ns))
            rc, out = self.verify(card)
            assert rc == 1 and "DIFFER from what was written" in out, (what, out)
            assert "contents, " in out.splitlines()[-1] and what in out.splitlines()[-1], (what, out)
            with open(card, "r+b") as f:
                f.seek(off)
                f.write(was)
            os.utime(card, ns=(st.st_atime_ns, st.st_mtime_ns))
        assert quick in self.verify(card)[1]
        # another time, another size on record, another build, rubbish: every file is read, as ever
        doc = json.loads(text)
        for bad in (dict(doc, mtime_ns=1), dict(doc, size=1), dict(doc, build_id="x"), dict(doc, format=99),
                    dict(doc, pieces=[[1]]), dict(doc, pieces=[]), [], None):
            with open(rec, "w", encoding="utf-8") as f:
                f.write("{" if bad is None else json.dumps(bad))
            rc, out = self.verify(card)
            assert rc == 0 and quick not in out and out.count(full) == 2 and out.count("system p") == 2, out
        with open(rec, "w", encoding="utf-8") as f:
            f.write(text)
        # a menu written into the card ends the record; an update by copy makes a new one
        self.ok("inject", "--card", card, "--selector-dir", self.sel, "--keyfile", self.keyfile)
        assert not os.path.exists(rec)
        self.holds(card, [self.a1, self.b])
        self.ok(*self.update_args(card, [self.a2, self.b, self.c]), *more)
        assert os.listdir(more[1]) == []
        rc, out = self.verify(card)
        assert rc == 0 and quick in out and full not in out, out
        os.unlink(rec)
        self.holds(card, [self.a2, self.b, self.c])
        # a finished card that is not what was meant to be on it never leaves the Linux side
        real = mk.copy_tree
        mk.copy_tree = lambda *a: dict(real(*a), game="-> elsewhere")
        try:
            rc, out = self.tool("build", *self.images([self.a1, self.b]), "--out", card + ".2", "--selector-dir",
                                self.sel, "--keyfile", self.keyfile, *more)
        finally:
            mk.copy_tree = real
        assert rc and not os.path.exists(card + ".2") and os.listdir(more[1]) == [], out
        # no room to put the sources beside the card: read where they are
        real, mk.staging = mk.staging, lambda *a: {}
        try:
            card = self.build("m-record-direct.raw", [self.a1, self.b], *more)
        finally:
            mk.staging = real
        assert quick in self.verify(card)[1]
        os.unlink(card + mk.CHECK_SUFFIX)
        self.holds(card, [self.a1, self.b])

    def test_update(self):
        """Only what changed is written; the machine's own partitions are not touched."""
        card = self.build("m-update.raw", [self.a1, self.b])
        with open(card, "r+b") as f:             # what a machine wrote into its own partitions
            f.seek(P3 * 512 + SEG + 2 * MB)
            f.write(b"this machine's own" * 40)
        own = self.part(card, 3), self.part(card, 5)
        out = self.ok(*self.update_args(card, [self.a1, self.b]))
        assert "update-size 0" in out and "update-system no" in out, out
        self.holds(card, [self.a1, self.b])
        out = self.ok(*self.update_args(card, [self.a2, self.b, self.c]))
        assert "update-system yes" in out and "image 1: bravo_pro-1_00_0 kept" in out, out
        self.holds(card, [self.a2, self.b, self.c])
        assert own == (self.part(card, 3), self.part(card, 5))
        # a card from before the record: the update works, and what it writes is on record
        with self.mounted(card, True) as m:
            os.unlink(os.path.join(m, "pad", mk.HASHES))
        out = self.ok(*self.update_args(card, [self.a2, self.d, self.c]))
        rc, out = self.verify(card)
        assert rc == 0 and "contents 1 img1" in out and "img0: not on record" in out, out

    def test_beside(self):
        """A rig that starts while a card is open (`unshare -m`) does not hold the card."""
        card = self.build("m-beside.raw", [self.a1, self.b])
        with self.mounted(card, True):
            rig = subprocess.Popen(["nsenter", "--mount=/proc/%d/fd/%d" % (os.getpid(), self.outside.fileno()),
                                    "unshare", "-m", "sleep", "60"])
            time.sleep(1)
        try:
            assert rig.poll() is None
            assert not [n for _dm, n in mk._dm_names() if "_%d_" % os.getpid() in n]
            self.ok(*self.update_args(card, [self.a2, self.b]))
        finally:
            rig.kill()
            rig.wait()
        self.holds(card, [self.a2, self.b])

    def test_extract(self):
        card = self.build("m-extract.raw", [self.a1, self.b], "--layout", "store")
        out = os.path.join(self.work, "back")
        self.ok("extract", "--card", card, "--out-dir", out, "--keyfile", self.keyfile)
        with self.mounted(os.path.join(out, os.path.basename(self.b))) as m:
            assert mk.hash_tree(m) == mk.hash_tree(self.trees[self.b])

    def test_old_leftovers(self):
        """A card an older PAD left half way (trees under their put-aside names, no journal)."""
        card = self.build("m-old.raw", [self.a1, self.b, self.c])
        with self.mounted(card, True) as m:
            pad = os.path.join(m, "pad")
            for i in range(3):
                os.rename(os.path.join(pad, "img%d" % i), os.path.join(pad, ".pad_update_img%d" % i))
            os.rename(os.path.join(pad, ".pad_update_img1"), os.path.join(pad, "img0"))
        out = self.ok(*self.update_args(card, [self.b, self.a1, self.c]))
        assert "carries on" in out
        self.holds(card, [self.b, self.a1, self.c])

    def test_media(self, name, n, *tests):
        """A media folder for *n* images whose TEST CARD entry has a picture per name of *tests*."""
        d = os.path.join(self.work, name)
        os.makedirs(d)
        for i, t in enumerate(tests):
            w = 32 + i
            chunks = [(b"IHDR", struct.pack(">IIBBBBB", w, 8, 8, 2, 0, 0, 0)),
                      (b"IDAT", zlib.compress((b"\0" + os.urandom(3 * w)) * 8)), (b"IEND", b"")]
            with open(os.path.join(d, t), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n" + b"".join(
                    struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b)) for k, b in chunks))
        with open(os.path.join(d, "media.json"), "w", encoding="utf-8") as f:
            json.dump({"images": [{} for _ in range(n)], "volume": 0,
                       "tests": [{"file": t, "label": t[:-4], "kind": "image"} for t in tests]}, f)
        return d

    def has_entry(self, card, media, *tests):
        """The menu's TEST CARD entry lists *tests* and the card has exactly their files; none: no entry."""
        with self.mounted(card) as m:
            pad = os.path.join(m, "pad")
            with open(os.path.join(pad, "images.conf"), encoding="utf-8") as f:
                text = f.read()
            assert bool(mk.parse_conf(text)["test_entry"]) == bool(tests), text
            assert mk.conf_test_files(text) == list(tests), text
            d = os.path.join(pad, mk.TEST_ENTRY_SUBDIR)
            assert sorted(os.listdir(d) if os.path.isdir(d) else []) == sorted(tests)
            for t in tests:
                with open(os.path.join(d, t), "rb") as f, open(os.path.join(media, t), "rb") as g:
                    assert f.read() == g.read(), t

    def cut_at(self, name, argv):
        """The tool run with *argv*, killed at its step *name*."""
        pid = os.fork()
        if not pid:
            mk.STEP = lambda s: os.kill(os.getpid(), signal.SIGKILL) if s == name else None
            with contextlib.redirect_stdout(io.StringIO()):
                os._exit(mk.main(argv))
        assert os.WIFSIGNALED(os.waitpid(pid, 0)[1]), "no step %s" % name

    def test_test_entry(self):
        """PAD-2380: the TEST CARD entry and its files ride through an update, also one cut short."""
        one, two = self.test_media("tests-1", 2, "a.png", "b.png"), self.test_media("tests-2", 3, "c.png")
        base = self.build("m-entry.raw", [self.a1, self.b], "--media-dir", one, "--test-entry")
        self.holds(base, [self.a1, self.b])
        self.has_entry(base, one, "a.png", "b.png")
        new = [self.b, self.a2, self.d]                  # one renamed, one synced, one new, another system
        card = self.copy(base, "m-entry-kept.raw")
        self.ok(*self.update_args(card, new))            # neither flag: the card keeps what it has
        self.holds(card, new)
        self.has_entry(card, one, "a.png", "b.png")
        self.ok(*self.update_args(card, new), "--media-dir", two, "--test-entry")
        self.has_entry(card, two, "c.png")
        self.ok(*self.update_args(card, new), "--no-test-entry")
        self.holds(card, new)
        self.has_entry(card, None)
        for step in ("moved", "menu"):
            card = self.copy(base, "m-entry-%s.raw" % step)
            self.cut_at(step, self.update_args(card, new))
            self.ok(*self.update_args(card, new))        # carries on, the entry with it
            self.holds(card, new)
            self.has_entry(card, one, "a.png", "b.png")
            card = self.copy(base, "m-entry-new-%s.raw" % step)
            argv = self.update_args(card, new) + ["--media-dir", two, "--test-entry"]
            self.cut_at(step, argv)
            self.ok(*argv)
            self.holds(card, new)
            self.has_entry(card, two, "c.png")

    #: killed after every step: another image 0, one renamed, one synced, one replaced, one removed
    OLD, NEW = ("a1", "b", "c", "d"), ("b", "a2", "d")

    def test_killed(self):
        old, new = ([getattr(self, x) for x in xs] for xs in (self.OLD, self.NEW))
        base = self.build("m-kill.raw", old)
        steps = []
        mk.STEP = steps.append
        try:
            self.ok(*self.update_args(self.copy(base, "m-kill-whole.raw"), new))
        finally:
            mk.STEP = None
        self.holds(os.path.join(self.work, "m-kill-whole.raw"), new)
        assert len(steps) > 12, steps

        def one(job):
            n, how = job
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "--work", self.work, "--kill", str(n),
                                "--how", how], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return n, how, r.returncode, r.stdout.decode("utf-8", "replace")
        jobs = [(n, "kill") for n in range(len(steps))] + [(n, "power") for n in range(1, len(steps), 2)] \
            + [(n, "stop") for n in range(0, len(steps), 5)]
        with concurrent.futures.ThreadPoolExecutor(min(8, max(2, (os.cpu_count() or 4) - 2))) as pool:
            bad = [(steps[n], how, out[-1500:]) for n, how, rc, out in pool.map(one, jobs) if rc]
        assert not bad, "\n".join("after %s (%s): %s" % x for x in bad)
        print("   %d stops: %s" % (len(jobs), ", ".join(steps)))

    def kill_one(self, n, how):
        """One update stopped after step *n*, then run again; the card must be whole."""
        new = [getattr(self, x) for x in self.NEW]
        card = self.copy(os.path.join(self.work, "m-kill.raw"), "m-kill-%s-%d.raw" % (how, n))
        snap = card + ".snap"
        pid = os.fork()
        if not pid:
            seen = [0]

            def step(_name):
                seen[0] += 1
                if seen[0] != n + 1:
                    return
                if how == "power":               # the disk as it is this moment, nothing put away
                    run(["cp", "--sparse=always", card, snap])
                os.kill(os.getpid(), signal.SIGTERM if how == "stop" else signal.SIGKILL)
            mk.STEP = step
            with contextlib.redirect_stdout(io.StringIO()):
                os._exit(mk.main(self.update_args(card, new)))
        st = os.waitpid(pid, 0)[1]
        assert (os.WIFSIGNALED(st) if how != "stop" else os.WEXITSTATUS(st) == 130), st
        if how == "power":
            mk.release_leftovers(card)
            os.replace(snap, card)
        dry = self.ok(*self.update_args(card, new), "--dry-run")
        size = next(ln.split()[1] for ln in dry.splitlines() if ln.startswith("update-size"))
        real = self.ok(*self.update_args(card, new), *(["--expect-bytes", size] if how == "stop" else []))
        assert "update-size" in real
        left = [n for _dm, n in mk._dm_names()]
        assert not [n for n in left if "_%d_" % pid in n], left
        self.holds(card, new)
        os.unlink(card)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--work")
    ap.add_argument("--only")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--kill", type=int)
    ap.add_argument("--how", default="kill")
    ap.add_argument("--part")
    a = ap.parse_args()
    if os.geteuid():
        sys.exit("needs root (loop devices and encrypted volumes)")
    if a.kill is not None:
        Bench(a.work, make=False).kill_one(a.kill, a.how)
        return 0
    if a.part:
        t = time.time()
        getattr(Bench(a.work, make=False), "test_" + a.part)()
        print("ok %s (%.0f s)" % (a.part, time.time() - t), flush=True)
        return 0
    work = tempfile.mkdtemp(prefix="s3self_", dir=a.work or "/var/tmp")
    try:
        t = time.time()
        Bench(work)
        print("cards made in %.0f s" % (time.time() - t), flush=True)
        names = [n for n in ("killed", "build", "compact", "check_catches", "check_record", "update", "beside", "extract", "old_leftovers",
                             "test_entry")
                 if not a.only or n in a.only.split(",")]
        # each in a process of its own, side by side
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(subprocess.run, [sys.executable, os.path.abspath(__file__), "--work", work,
                                                 "--part", n], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    for n in names]
            bad = 0
            for n, j in zip(names, jobs):
                r = j.result()
                print(r.stdout.decode("utf-8", "replace").rstrip(), flush=True)
                bad += r.returncode != 0
        if bad:
            print("SELFTEST FAILED")
            return 1
        print("SELFTEST OK")
    finally:
        if not a.keep:
            shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
