#!/usr/bin/env python3
"""s3store.py - the Spike 3 card store: a decrypted, de-duplicated copy of only
what a Stern Spike 3 SD card actually holds (PAD-1090).

    s3store.py build  CARD.raw [--key K] [--store DIR]   # root: put a card in
    s3store.py path   CARD.raw [--store DIR]             # its tree, if it is in
    s3store.py status [--store DIR] [--json]             # what the store holds
    s3store.py remove CARD-ID [--store DIR]              # take a card out (+ gc)
    s3store.py gc     [--store DIR]                      # drop unreferenced objects
    s3store.py list   [--store DIR]                      # trees by last use (PAD-2082)

WHY NOT A COPY OF THE CARD. A Spike 3 image is 62 GB (a 64 GB SD card) and every
data partition on it is LUKS2/AES-XTS. Of those 62 GB a card USES about 4: on
pokemon_le 0.82.0 the rootfs holds 0.27 GB of a 0.58 GB partition, the games
partition 3.1 of 35 GB, connectivity 0.6 of 26 GB, data nothing at all. The
Spike 2 rig copies the whole card into the card cache (cardmount.sh) because
reading the original over 9p is slow; for Spike 3 that would be 62 GB a card of
mostly encrypted zeros, and the ciphertext cannot be compressed or shared.

WHAT IT KEEPS INSTEAD. The app's own reader opens each LUKS partition on the
original image with the card's own OTP keyfile, and every regular file goes into
a content-addressed object store, several processor cores at it at once
(s3read.py, PAD-2663):

    <store>/objects/ab/<sha256>-<mode>-<uid>-<gid>   one copy of each file
    <store>/cards/<card-id>/<role>/...               the card's tree: hardlinks
    <store>/cards/<card-id>/manifest.json            what it took, written last

The key carries the mode and owner because a hardlink shares them; two files
with the same bytes and different permissions are two objects. Directories,
symlinks and device nodes are recreated in the tree (they cost an inode, not
data). So:

  * only USED data is ever written - never a free block, never ciphertext;
  * a file two cards share is stored ONCE: the rootfs of two cards on the same
    OS build, the assets two versions of one title carry unchanged, the LE and
    the Pro of the same game. `status` says what that saved;
  * the original image is only ever read, and the store holds plaintext, so it is as private as the keyfile: it sits
    on David's own Linux disk, never in the repo and never on the card.

A run never writes the store either: s3run.sh lays a per-slot overlay over the
tree, so the game's NVRAM/settings land in the slot and the next run of the same
card starts from the card's own state again.

THE KEY. Never in this repo. Resolved, first that works: --key (a 32-byte file
or 64 hex chars); $PAD_SPIKE3_OTP_KEY (likewise); the `otp_keyfile` of the
padkeys.json the extractor uses ($PAD_SPIKE3_KEYFILE, <image>.padkeys.json, or
padkeys.json beside the image - spike3_keys.Spike3KeySource's order). It goes to
cryptsetup on stdin and is never written anywhere. A Windows path in a keyfile
(C:/...) is read as /mnt/c/....

Builds take a lock on the store, so two at once queue rather than race (the
same one-card-at-a-time rule the Spike 2 cache copies follow).

PAD_S3_STORE_MODE=kernel has the kernel do the decrypting instead (losetup -r,
cryptsetup open --readonly, mount -o ro,noload), where it has dm-crypt. It is
slower, and is here to check the app's own reader against.
"""
import argparse
import contextlib
import errno
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                  # run as python3 -I, it is not
    sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "spike2_emu"))
import parts as _parts  # noqa: E402  (the one MBR/EBR prober)
import s3read  # noqa: E402

SECTOR = 512
LUKS_MAGIC = b"LUKS\xba\xbe"
#: role of a partition by its index on the card - spike3.py's _ROLE_BY_INDEX
ROLE_BY_INDEX = {2: "rootfs", 3: "data", 5: "connectivity", 6: "games"}
STORE_FORMAT = 1
CHUNK = 4 << 20
ZERO = bytes(CHUNK)
#: bump when the way a tree is laid out changes, so an old tree is rebuilt
TREE_REV = 1
#: `build`'s exit code when a worker was killed (s3launch.sh says why in plain words)
EXIT_NO_MEMORY = 5


# --------------------------------------------------------------------------
# where things are
# --------------------------------------------------------------------------
def default_store():
    """The shared card store's disk (PAD-651) when it is mounted, else the
    distro's own home - the same choice padpath.sh makes for the card cache."""
    env = os.environ.get("PAD_SPIKE3_STORE")
    if env:
        return env
    if os.path.isdir("/mnt/wsl/cards/cardcache") and os.path.ismount("/mnt/wsl/cards"):
        return "/mnt/wsl/cards/spike3"
    # a store already made under the user's home (cardcache, as the Spike 2
    # card cache) stays where it is; a new one goes with the rest of the
    # Spike 3 rig, which runs as root ($PAD_S3_HOME, /var/lib/pad-s3)
    home = os.environ.get("PAD_HOME") or os.environ.get("HOME") or "/root"
    legacy = os.path.join(home, "cardcache", "spike3")
    if os.path.isdir(os.path.join(legacy, "cards")):
        return legacy
    return os.path.join(os.environ.get("PAD_S3_HOME") or "/var/lib/pad-s3", "store")


def win_to_wsl(p):
    """``C:/x`` or ``C:\\x`` -> ``/mnt/c/x``; anything else unchanged."""
    if isinstance(p, str) and len(p) > 2 and p[1] == ":" and p[0].isalpha():
        return "/mnt/%s/%s" % (p[0].lower(), p[2:].replace("\\", "/").lstrip("/"))
    return p


# --------------------------------------------------------------------------
# the card: partitions and identity
# --------------------------------------------------------------------------
def card_partitions(img):
    """[(index, role, start_lba, sectors, is_luks)] for every Linux partition."""
    rows = _parts.table(img) + [(i, t, s, c) for i, t, s, c, _e in _parts.logical(img)]
    out = []
    with open(img, "rb") as f:
        for idx, ptype, start, count in rows:
            if ptype not in _parts.LINUX_TYPES:
                continue
            f.seek(start * SECTOR)
            luks = f.read(6) == LUKS_MAGIC
            out.append((idx, ROLE_BY_INDEX.get(idx, "p%d" % idx), start, count, luks))
    return out


def luks_uuid(img, start_lba):
    """The LUKS2 header's uuid (40 bytes at 0xA8), stripped."""
    with open(img, "rb") as f:
        f.seek(start_lba * SECTOR + 0xA8)
        return f.read(40).rstrip(b"\0").decode("ascii", "replace")


def luks_data_offset(img, start_lba):
    """Byte offset of the LUKS2 data segment within its partition (the
    header's JSON ``segments.0.offset``), 16 MiB when it cannot be read."""
    with open(img, "rb") as f:
        f.seek(start_lba * SECTOR)
        hdr = f.read(4096)
        try:
            hsize = struct.unpack_from(">Q", hdr, 8)[0]
            f.seek(start_lba * SECTOR + 4096)
            js = f.read(max(0, min(hsize, 4 << 20) - 4096)).split(b"\0", 1)[0]
            return int(json.loads(js)["segments"]["0"]["offset"])
        except Exception:
            return 16 << 20


#: the record the app's Write leaves beside a card it built (engine.py
#: BUILD_MANIFEST_SUFFIX)
BUILD_RECORD = ".pad-build.json"


def build_id(img):
    """The ``build_id`` of the app's build record beside *img*, or ``""``."""
    try:
        with open(img + BUILD_RECORD, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return ""
    return str(doc.get("build_id") or "") if isinstance(doc, dict) else ""


def card_id(img, plist=None):
    """``<title-version>-<10 hex>``: the file's stem (what the library names a
    card by) plus a fingerprint of the card itself, so a rename keeps nothing
    stale and two different cards never share an id.

    The LUKS header uuids are NOT enough on their own: Stern writes every card
    from one master image, so pokemon_le 0.82.0 and fallout_le 0.81.0 carry the
    same uuids and the same partition table (measured, PAD-1090). What differs
    is the ciphertext of each filesystem's first 64 KiB (superblock + group
    descriptors: counts, times, the fs uuid), so that goes in too - 256 KiB read
    off the original for a whole card."""
    plist = plist if plist is not None else card_partitions(img)
    h = hashlib.sha1()
    h.update(str(os.path.getsize(img)).encode())
    with open(img, "rb") as f:
        for idx, _r, start, count, luks in plist:
            h.update(("%d:%d:%d:" % (idx, start, count)).encode())
            if luks:
                h.update(luks_uuid(img, start).encode())
                f.seek(start * SECTOR + luks_data_offset(img, start))
                h.update(f.read(64 << 10))
    # PAD-1186: a card the app's Spike 3 Write built changes files in place,
    # past those first 64 KiB, so a rebuild under the same name would read
    # as the card already stored. Every Write leaves a fresh build id in the
    # record beside the card; a stock card has none, and keeps its id.
    bid = build_id(img)
    if bid:
        h.update(("build:%s" % bid).encode())
    stem = os.path.basename(img).split(".", 1)[0]
    return "%s-%s" % (stem, h.hexdigest()[:10])


# --------------------------------------------------------------------------
# the key
# --------------------------------------------------------------------------
def _key_bytes(v):
    if v is None:
        return None
    if isinstance(v, str) and not os.path.exists(v):
        v = win_to_wsl(v)                 # C:/... named in a keyfile, read in WSL
    if isinstance(v, str) and os.path.exists(v):
        with open(v, "rb") as f:
            b = f.read()
    else:
        try:
            b = bytes.fromhex(str(v).strip().replace(" ", ""))
        except ValueError:
            raise SystemExit("s3store: the key is neither a file nor 64 hex characters")
    if len(b) != 32:
        raise SystemExit("s3store: the key must be 32 bytes, got %d" % len(b))
    return b


def resolve_key(img, given=None):
    """(key bytes, where it came from) - see the module doc for the order."""
    if given:
        return _key_bytes(given), "--key"
    env = os.environ.get("PAD_SPIKE3_OTP_KEY")
    if env:
        return _key_bytes(env), "$PAD_SPIKE3_OTP_KEY"
    cands = []
    env = os.environ.get("PAD_SPIKE3_KEYFILE")
    if env:
        cands.append(win_to_wsl(env))
    d = os.path.dirname(os.path.abspath(img))
    cands += [os.path.abspath(img) + ".padkeys.json", os.path.join(d, "padkeys.json")]
    for c in cands:
        if not os.path.exists(c):
            continue
        try:
            with open(c, "rb") as f:
                doc = json.loads(f.read().decode("utf-8"))
        except ValueError as e:
            raise SystemExit("s3store: %s is not a readable padkeys.json (%s)" % (c, e))
        v = doc.get("otp_keyfile") if isinstance(doc, dict) else None
        if not v:
            continue
        if isinstance(v, str) and not os.path.isabs(win_to_wsl(v)) and \
                os.path.exists(os.path.join(os.path.dirname(c), v)):
            v = os.path.join(os.path.dirname(c), v)
        return _key_bytes(v), c
    return None, None


# --------------------------------------------------------------------------
# opening one partition with the kernel (PAD_S3_STORE_MODE=kernel; root)
# --------------------------------------------------------------------------
def _run(cmd, **kw):
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, **kw)


class OpenPartition:
    """losetup -r -> cryptsetup open --readonly -> mount -o ro,noload, undone in
    reverse on exit whatever happened in between."""

    def __init__(self, img, start, count, key, name, mnt, luks=True):
        self.img, self.start, self.count = img, start, count
        self.key, self.name, self.mnt, self.luks = key, name, mnt, luks
        self.loop = self.mapped = None
        self.mounted = False

    def __enter__(self):
        r = _run(["losetup", "-r", "-f", "--show", "-o", str(self.start * SECTOR),
                  "--sizelimit", str(self.count * SECTOR), self.img])
        self.loop = r.stdout.decode().strip()
        dev = self.loop
        if self.luks:
            # stale mapping from a killed build: clear it before reusing the name
            if os.path.exists("/dev/mapper/" + self.name):
                subprocess.run(["cryptsetup", "close", self.name],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                _run(["cryptsetup", "open", "--readonly", "--type", "luks2",
                      "--key-file", "-", self.loop, self.name], input=self.key)
            except subprocess.CalledProcessError as e:
                raise SystemExit("s3store: the key did not open p@%d (%s)" % (
                    self.start, e.stderr.decode(errors="replace").strip()))
            self.mapped = "/dev/mapper/" + self.name
            dev = self.mapped
        # a bigger read-ahead: the original is on a Windows drive over 9p, where
        # each request costs a round trip; 8 MiB ahead roughly doubles a walk
        for d in (self.loop, dev):
            subprocess.run(["blockdev", "--setra", "16384", d],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.makedirs(self.mnt, exist_ok=True)
        _run(["mount", "-t", "ext4", "-o", "ro,noload", dev, self.mnt])
        self.mounted = True
        return self

    def __exit__(self, *exc):
        if self.mounted:
            subprocess.run(["umount", self.mnt])
        if self.mapped:
            subprocess.run(["cryptsetup", "close", self.name])
        if self.loop:
            subprocess.run(["losetup", "-d", self.loop])
        try:
            os.rmdir(self.mnt)
        except OSError:
            pass
        return False


# --------------------------------------------------------------------------
# opening one partition WITHOUT the kernel (no dm-crypt, no loop, no mount)
# --------------------------------------------------------------------------
# The app already reads a Spike 3 card in user space for the Extract tab - the
# LUKS2 keyslot, AES-XTS and ext4, from the user's own OTP key - so the store
# uses exactly that code, on every PC: a stock WSL kernel has dm-crypt only as a
# module it may not be able to load, and a Mac's container has none.
def _app_stern():
    """The app's own spike3.py (pinball_decryptor/plugins/stern) + ext4 reader,
    loaded as a bare package so none of the app's other imports come along;
    spike3.py finds luks_otp.py (tools/stern-spike-3/tools) beside the app."""
    import importlib.util
    import types
    if "pad_s3_stern" not in sys.modules:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        pkg = types.ModuleType("pad_s3_stern")
        pkg.__path__ = [os.path.join(root, "pinball_decryptor", "plugins", "stern")]
        sys.modules["pad_s3_stern"] = pkg
        # spike3.py's ``from . import ext4``: the reader itself lives in
        # core/ (PAD-2426), which this bare package has no way up to.
        spec = importlib.util.spec_from_file_location(
            "pad_s3_stern.ext4",
            os.path.join(root, "pinball_decryptor", "core", "ext4_reader.py"))
        ext4 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ext4)
        sys.modules["pad_s3_stern.ext4"] = pkg.ext4 = ext4
    return importlib.import_module("pad_s3_stern.spike3")


def open_partition(f, start, count, key, luks=True):
    """A partition's ext4 through the app's reader, *f* the image: the user's
    OTP key unlocks the LUKS keyslot, nothing touches the kernel."""
    sp = _app_stern()
    if not luks:
        return sp._ext4.Ext4Reader(f, start * SECTOR, count * SECTOR)
    try:
        return sp.open_partition_ext4(f, {"start_lba": start, "sectors": count}, sp_keys_source(key))
    except sp.Spike3KeyError as e:
        raise SystemExit("s3store: the key did not open p@%d (%s)" % (start, e))


def sp_keys_source(key):
    """The app's Spike3KeySource for one OTP key (spike3_keys.py)."""
    import importlib
    _app_stern()
    return importlib.import_module("pad_s3_stern.spike3_keys").Spike3KeySource(otp_keyfile=key)


def _rdev(inode):
    """A device node's number, out of i_block (old or new ext4 encoding)."""
    old, new = struct.unpack_from("<II", bytes(inode["i_block"][:8]))
    if old:
        return os.makedev((old >> 8) & 0xFF, old & 0xFF)
    return os.makedev((new & 0xFFF00) >> 8, (new & 0xFF) | ((new >> 12) & 0xFFF00))


# The meter's total is the bytes of the files the copy reads, holes included,
# NOT the blocks in use: Fallout's rootfs has 240 MB of blocks and 636 MB of
# files (PAD-1238).
def file_bytes(src):
    """The bytes copy_tree() will read out of *src* (a mounted tree)."""
    total = 0
    for root, dirs, files in os.walk(src):
        if root == src and "lost+found" in dirs:
            dirs.remove("lost+found")
        for n in files:
            try:
                st = os.lstat(os.path.join(root, n))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total


def link_tree(fs, entries, dst, objs, key_of):
    """copy_tree() for a partition read in user space, once its files are in
    the store: the same tree, with the same owners, modes and times. *entries*
    is its ``iter_tree()``; ``key_of(ino)`` names a file's object."""
    files = nbytes = 0
    os.makedirs(dst, exist_ok=True)
    dirs = [(dst, fs.read_inode(2))]
    for rel, kind, ino, inode in entries:
        d = os.path.join(dst, rel)
        uid, gid, times = inode["uid"], inode["gid"], (inode["atime"], inode["mtime"])
        if kind == "dir":
            os.mkdir(d)
            dirs.append((d, inode))
        elif kind == "file":
            _link(objs.take(key_of(ino), inode["size"], times), d)
            files += 1
            nbytes += inode["size"]
        elif kind == "symlink":
            os.symlink(fs.read_symlink(inode), d)
            os.lchown(d, uid, gid)
            os.utime(d, times, follow_symlinks=False)
        else:                                       # char/block device, fifo, socket
            try:
                os.mknod(d, inode["mode"], _rdev(inode))
                os.chown(d, uid, gid)
            except OSError:
                pass
    for d, inode in reversed(dirs):
        os.chown(d, inode["uid"], inode["gid"])
        os.chmod(d, stat.S_IMODE(inode["mode"]))
        os.utime(d, (inode["atime"], inode["mtime"]))
    return files, nbytes


# --------------------------------------------------------------------------
# the object store
# --------------------------------------------------------------------------
class Meter:
    """How far a build is through the bytes it has to read (PAD-1238). The
    games partition is ~10 GB read at ~9 MB/s off a Windows drive, and the
    per-500-files lines came minutes apart, so the Emulate tab sat at 2%.
    Every *every* seconds it prints one line the tab follows:

        [s3store] progress <pct> <done MB> <total MB> <seconds left|->
    """

    def __init__(self, total, every=2.0, out=None, clock=time.monotonic):
        self.total = max(0, int(total))
        self.done = 0
        self.every = every
        self.out = out or (lambda s: print(s, flush=True))
        self.clock = clock
        self.t0 = clock()
        self.last = None

    def add(self, n):
        self.done += n
        now = self.clock()
        if self.last is None or now - self.last >= self.every:
            self.last = now
            self.out(self.line(now))

    def line(self, now=None):
        now = self.clock() if now is None else now
        total = max(self.total, self.done, 1)
        pct = min(100, self.done * 100 // total)
        el = now - self.t0
        # the rate settles after a few seconds and the first MB is not it
        eta = ("%d" % ((total - self.done) * el / self.done)
               if el >= 5 and self.done >= (8 << 20) else "-")
        return "[s3store] progress %d %d %d %s" % (
            pct, self.done // 1000000, total // 1000000, eta)


class Objects:
    def __init__(self, store, meter=None):
        self.dir = os.path.join(store, "objects")
        self.tmp = os.path.join(store, "objects", "tmp")
        os.makedirs(self.tmp, exist_ok=True)
        self.new_files = self.new_bytes = self.shared_files = self.shared_bytes = 0
        self.fresh = set()              # the objects s3read.py made for this card, not linked yet
        self.meter = meter

    def clear_tmp(self):
        """Half-written files, of this build or of one that was killed (the caller holds the store's lock)."""
        for n in os.listdir(self.tmp):
            os.unlink(os.path.join(self.tmp, n))

    def take(self, key, size, times):
        """The path of an object that is in, counted for the name about to be linked to it. A new one has the
        dates of the first name it gets, whichever worker made it."""
        p = os.path.join(self.dir, key[:2], key)
        if key in self.fresh:
            self.fresh.discard(key)
            os.utime(p, times)
            self.new_files += 1
            self.new_bytes += size
        else:
            self.shared_files += 1
            self.shared_bytes += size
        return p

    def _tick(self, n):
        if self.meter is not None:
            self.meter.add(n)

    def put(self, src, st):
        """Copy *src* in (sparse-aware, one read pass, hashed as it goes) unless
        an identical object exists; return the object's path."""
        h = hashlib.sha256()
        fd, tmp = tempfile.mkstemp(dir=self.tmp)
        try:
            with open(src, "rb", buffering=0) as fi, os.fdopen(fd, "wb") as fo:
                fd = None
                while True:
                    b = fi.read(CHUNK)
                    if not b:
                        break
                    self._tick(len(b))
                    h.update(b)
                    if b == ZERO[:len(b)]:
                        fo.seek(len(b), os.SEEK_CUR)   # keep holes holes
                    else:
                        fo.write(b)
                fo.truncate()
            key = "%s-%o-%d-%d" % (h.hexdigest(), stat.S_IMODE(st.st_mode),
                                   st.st_uid, st.st_gid)
            dst = os.path.join(self.dir, key[:2], key)
            if os.path.exists(dst):
                self.shared_files += 1
                self.shared_bytes += st.st_size
                os.unlink(tmp)
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                os.chown(tmp, st.st_uid, st.st_gid)
                os.chmod(tmp, stat.S_IMODE(st.st_mode))
                os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
                os.rename(tmp, dst)
                self.new_files += 1
                self.new_bytes += st.st_size
            tmp = None
            return dst
        finally:
            if fd is not None:
                os.close(fd)
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)



def _link(obj, dst):
    try:
        os.link(obj, dst)
    except OSError as e:
        if e.errno != errno.EMLINK:        # 65000 links: give this one its own copy
            raise
        st = os.stat(obj)
        shutil.copyfile(obj, dst)
        os.chown(dst, st.st_uid, st.st_gid)
        os.chmod(dst, stat.S_IMODE(st.st_mode))
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))


def copy_tree(src, dst, objs, progress=None):
    """Recreate *src* (a mounted, read-only filesystem) at *dst*: regular files
    as hardlinks into *objs*, everything else as itself. Directory times are set
    after their contents, the way tar does it. Returns (files, bytes)."""
    files = nbytes = 0
    dirs = []
    os.makedirs(dst, exist_ok=True)
    stack = [("", os.lstat(src))]
    while stack:
        rel, st = stack.pop()
        s = os.path.join(src, rel) if rel else src
        d = os.path.join(dst, rel) if rel else dst
        if rel:
            os.mkdir(d)
        dirs.append((d, st))
        with os.scandir(s) as it:
            ents = sorted(it, key=lambda e: e.name)
        for e in ents:
            if not rel and e.name == "lost+found":
                continue
            r = os.path.join(rel, e.name) if rel else e.name
            est = e.stat(follow_symlinks=False)
            m = est.st_mode
            dp = os.path.join(dst, r)
            if stat.S_ISDIR(m):
                stack.append((r, est))
            elif stat.S_ISREG(m):
                _link(objs.put(e.path, est), dp)
                files += 1
                nbytes += est.st_size
                if progress and files % 500 == 0:
                    progress(files, nbytes)
            elif stat.S_ISLNK(m):
                os.symlink(os.readlink(e.path), dp)
                os.lchown(dp, est.st_uid, est.st_gid)
                os.utime(dp, ns=(est.st_atime_ns, est.st_mtime_ns), follow_symlinks=False)
            else:                                   # char/block device, fifo, socket
                try:
                    os.mknod(dp, m, est.st_rdev)
                    os.chown(dp, est.st_uid, est.st_gid)
                except OSError:
                    pass
    for d, st in reversed(dirs):
        os.chown(d, st.st_uid, st.st_gid)
        os.chmod(d, stat.S_IMODE(st.st_mode))
        os.utime(d, ns=(st.st_atime_ns, st.st_mtime_ns))
    return files, nbytes


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def _lock(store):
    import fcntl                      # Linux only; the store lives in WSL
    os.makedirs(store, exist_ok=True)
    fd = os.open(os.path.join(store, ".build.lock"), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("[s3store] another build holds the store; waiting for it", flush=True)
        fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


# ONE READ OFF THE DRIVE AT A TIME (PAD-2207). A build reads most of a 16-64 GB card image, and off D: that is
# through 9p from one spinning disk: next to a Spike 2 card copy both crawled at 2-3 MB/s (against ~150 alone).
# So a build of a card on a Windows drive takes the machine's one copy lock first - the lock cardstage.sh,
# precache.sh and a boot's copier take (tools/spike2_emu/copylock.sh; the same path rules, a test pins both).
# ORDER: copy lock, THEN the store's build lock. A card copy evicting a Spike 3 card runs `s3store.py remove`
# (the build lock) while it holds the copy lock, so the other order could deadlock.
def copy_lock_path():
    if os.environ.get("PAD_COPY_LOCK"):
        return os.environ["PAD_COPY_LOCK"]
    if os.path.isdir("/mnt/wsl") and os.access("/mnt/wsl", os.W_OK):
        return "/mnt/wsl/pad-cardstage-copy.lock"
    return "/tmp/pad-cardstage-copy.lock"


def reads_through_9p(img):
    """True when *img* sits on a Windows drive (/mnt/<x>/...), not /mnt/wsl or a Linux disk."""
    p = os.path.realpath(img) if os.name == "posix" else img    # the store lives in WSL; tests on Windows
    return p.startswith("/mnt/") and not p.startswith("/mnt/wsl/")


def _lock_held(path):
    """Some open fd of this process is the lock file: a parent holds the lock for us (cardstage's fd 9)."""
    try:
        want = os.stat(path)
        fds = os.listdir("/proc/self/fd")
    except OSError:
        return False
    for fd in fds:
        try:
            if os.path.samestat(os.fstat(int(fd)), want):
                return True
        except (OSError, ValueError):
            continue
    return False


def _here():
    return os.environ.get("WSL_DISTRO_NAME") or os.uname().nodename


def copy_lock_holder(path=None):
    """What "<lock>.who/holder" says holds the lock, or "holder unknown"."""
    note = os.path.join((path or copy_lock_path()) + ".who", "holder")
    try:
        with open(note) as f:
            line = f.readline().strip()
    except OSError:
        return "holder unknown"
    m = re.search(r"\(pid (\d+), distro ([^)]*)\)", line)
    if not line or (m and m.group(2) == _here() and not os.path.isdir("/proc/" + m.group(1))):
        return "holder unknown"
    return line


def _copy_lock_note(path, what, clear=False):
    d = path + ".who"
    note = os.path.join(d, "holder")
    mine = "(pid %d, " % os.getpid()
    try:
        if clear:
            with open(note) as f:
                if mine in f.readline():
                    os.unlink(note)
            return
        old = os.umask(0)
        try:
            os.makedirs(d, exist_ok=True)
        finally:
            os.umask(old)
        who = os.environ.get("PAD_LABEL") or os.environ.get("PAD_TICKET") or "a Spike 3 store build"
        tmp = os.path.join(d, "holder.tmp.%d" % os.getpid())
        with open(tmp, "w") as f:
            f.write("%s copying %s since %s %sdistro %s)\n" % (
                who, what, time.strftime("%H:%M:%S"), mine, _here()))
        os.replace(tmp, note)
    except OSError:
        pass


def _copy_lock(img, what):
    """Take the machine copy lock for reading *img*: an fd to give to _copy_unlock, or None (not needed, held by a
    parent already, or not to be had)."""
    if not reads_through_9p(img):
        return None
    import fcntl
    path = copy_lock_path()
    if not os.path.exists(path):
        old = os.umask(0)
        try:
            open(path, "a").close()
        except OSError:
            pass
        finally:
            os.umask(old)
    if _lock_held(path):
        return None
    try:
        fd = os.open(path, os.O_RDONLY)         # read-only, as copylock.sh opens it (PAD-484)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        t0 = time.time()
        print("[s3store] waiting for the machine's copy lock (one read off the drive at a time): %s"
              % copy_lock_holder(path), flush=True)
        fcntl.flock(fd, fcntl.LOCK_EX)
        print("[s3store] got the copy lock after %.0f s" % (time.time() - t0), flush=True)
    _copy_lock_note(path, what)
    return fd


def _copy_unlock(fd):
    if fd is None:
        return None
    _copy_lock_note(copy_lock_path(), None, clear=True)
    try:
        os.close(fd)
    except OSError:
        pass
    return None


def card_dir(store, cid):
    return os.path.join(store, "cards", cid)


def built(store, cid):
    """The card's manifest when its tree is complete and current, else None."""
    mf = os.path.join(card_dir(store, cid), "manifest.json")
    try:
        with open(mf) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    if doc.get("tree_rev") != TREE_REV or doc.get("partial_roles"):
        return None
    return doc


def _report(pct, text, step=None, count=None):
    """A row on David's dashboard when the caller asked for one ($PAD_TICKET)."""
    t = os.environ.get("PAD_PROGRESS_URL")
    if not t:
        return
    body = {"text": text}
    if pct is not None:
        body["pct"] = pct
    if step:
        body["step"] = step
    if count:
        body["done"], body["total"] = count
    try:
        import urllib.request
        req = urllib.request.Request(t, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass


@contextlib.contextmanager
def _end_on_signal():
    """A build told to stop (the Emulate tab's Stop, a closed terminal) ends as one that failed does: workers gone,
    locks let go, no half file left."""
    def end(sig, _frame):
        raise SystemExit(128 + sig)
    try:
        old = {s: signal.signal(s, end) for s in {signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM)}
               if signal.getsignal(s) != signal.SIG_IGN}        # nohup stays nohup
    except ValueError:                              # not the main thread
        old = {}
    try:
        yield
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _read_with_app(img, parts, key, dst, start):
    """The partitions *parts* (card_partitions rows) into the store and as trees under *dst*:
    ``{role: (files, bytes, new files, new bytes, bytes in use on the card)}``. ``start(total bytes)`` gives the
    :class:`Objects` to fill, once every partition is open and the whole job's size known (PAD-1238)."""
    source = s3read.Source(img)
    try:
        windows, plan, opened = source.win is not None, s3read.Plan(), []
        f = s3read.Blocks(source)
        for idx, role, lba, count, luks in parts:
            fs = open_partition(f, lba, count, key, luks)
            entries = list(fs.iter_tree())
            opened.append((role, fs, entries, plan.add(fs, entries)))
        objs = start(plan.total)
        print("[s3store] reading the card %s" % ("with Windows" if windows else "through Linux"), flush=True)
        # the workers open the card themselves, and must not inherit this one
        source.close()
        source.win = None
        try:
            keys, objs.fresh = plan.run(img, objs.dir, objs.meter.add, windows)
        except s3read.WorkerDied as e:
            print("s3store: %s: this PC may be out of memory" % e, file=sys.stderr, flush=True)
            raise SystemExit(EXIT_NO_MEMORY)
        out = {}
        for role, fs, entries, part in opened:
            nf, nb = objs.new_files, objs.new_bytes
            files, nbytes = link_tree(fs, entries, os.path.join(dst, role), objs, lambda ino: keys[part, ino])
            out[role] = (files, nbytes, objs.new_files - nf, objs.new_bytes - nb, None)
        return out
    finally:
        source.close()


def _read_with_kernel(img, parts, key, dst, start):
    """_read_with_app(), the kernel decrypting (PAD_S3_STORE_MODE=kernel)."""
    out = {}
    with contextlib.ExitStack() as stack:
        opened = []
        for idx, role, lba, count, luks in parts:
            name = "pad_s3_%d_%d" % (os.getpid(), idx)
            opened.append((role, stack.enter_context(
                OpenPartition(img, lba, count, key, name, "/run/pad-s3store/%s" % name, luks=luks))))
        objs = start(sum(file_bytes(op.mnt) for _r, op in opened))
        for role, op in opened:
            nf, nb = objs.new_files, objs.new_bytes
            files, nbytes = copy_tree(op.mnt, os.path.join(dst, role), objs)
            sv = os.statvfs(op.mnt)
            out[role] = (files, nbytes, objs.new_files - nf, objs.new_bytes - nb,
                         (sv.f_blocks - sv.f_bfree) * sv.f_frsize)
    return out


def cmd_build(a):
    with _end_on_signal():
        return _build(a)


def _build(a):
    if os.geteuid() != 0:
        raise SystemExit("s3store build needs root (the card's files keep their owners): "
                         "wsl -u root -e python3 s3store.py build ...")
    img = os.path.abspath(win_to_wsl(a.card))
    plist = card_partitions(img)
    if not any(p[4] for p in plist):
        raise SystemExit("s3store: %s has no LUKS partition - not a Spike 3 card" % img)
    cid = card_id(img, plist)
    store = a.store
    cfd = None
    if a.force or not built(store, cid):
        # PAD-2207: before the build lock (see copy_lock_path); a card already built reads nothing and waits for none
        cfd = _copy_lock(img, os.path.basename(img))
    lockfd = _lock(store)
    try:
        doc = built(store, cid)
        if doc and not a.force:
            print("[s3store] %s is already in the store" % cid)
            print("tree: %s" % card_dir(store, cid))
            return 0
        key, where = resolve_key(img, a.key)
        if key is None:
            raise SystemExit(
                "s3store: no Spike 3 OTP keyfile for %s. Give --key, set "
                "$PAD_SPIKE3_OTP_KEY, or put \"otp_keyfile\" in the padkeys.json "
                "the extractor uses." % os.path.basename(img))
        print("[s3store] %s: key from %s" % (cid, where), flush=True)
        final = card_dir(store, cid)
        part = final + ".partial"
        if os.path.exists(part):
            shutil.rmtree(part)
        os.makedirs(part)
        t0 = time.time()
        objs = Objects(store)
        objs.clear_tmp()

        def start(total):
            objs.meter = meter = Meter(total)
            # PAD-2186: in a Mac's container the store shares the engine's disk with nothing to evict for it
            box_make_room(store, cid, meter.total)
            print(meter.line(), flush=True)
            return objs
        parts = [p for p in plist if not a.roles or p[1] in a.roles]
        read = _read_with_kernel if os.environ.get("PAD_S3_STORE_MODE") == "kernel" else _read_with_app
        try:
            got = read(img, parts, key, part, start)
        except BaseException:
            objs.clear_tmp()                    # what a killed worker was writing
            raise
        objs.meter.total = objs.meter.done      # the last line says 100
        print(objs.meter.line(), flush=True)
        roles = {}
        for idx, role, _lba, count, luks in parts:
            files, nbytes, new_files, new_bytes, used = got[role]
            roles[role] = {
                "index": idx, "luks": luks, "files": files, "bytes": nbytes,
                "partition_bytes": count * SECTOR, "fs_used_bytes": used,
                "new_files": new_files, "new_bytes": new_bytes}
            print("[s3store] p%d %-12s %6d files %8.1f MB  new %8.1f MB" % (
                idx, role, files, nbytes / 1e6, new_bytes / 1e6), flush=True)
            _report(None, "%s %s: %d files, %.2f GB, %.2f GB new" % (
                cid, role, files, nbytes / 1e9, new_bytes / 1e9))
        cfd = _copy_unlock(cfd)                 # every partition read and closed: the drive is free
        doc = {"format": STORE_FORMAT, "tree_rev": TREE_REV, "card_id": cid,
               "image": img, "image_bytes": os.path.getsize(img),
               "image_mtime": int(os.path.getmtime(img)),
               "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "seconds": round(time.time() - t0, 1), "roles": roles,
               "partial_roles": bool(a.roles)}
        with open(os.path.join(part, "manifest.json"), "w") as f:
            json.dump(doc, f, indent=2, sort_keys=True)
        if os.path.exists(final):
            shutil.rmtree(final)
        os.rename(part, final)
        tot = sum(r["bytes"] for r in roles.values())
        new = sum(r["new_bytes"] for r in roles.values())
        print("[s3store] %s in the store: %.2f GB of files, %.2f GB new on disk, "
              "image %.1f GB, %.0f s" % (cid, tot / 1e9, new / 1e9,
                                         doc["image_bytes"] / 1e9, doc["seconds"]))
        print("tree: %s" % final)
        touch_used(final)
    finally:
        os.close(lockfd)
        _copy_unlock(cfd)
    # PAD-2088: only once the lock is let go - evicting a Spike 3 card runs `s3store.py remove`, which takes the
    # same lock, so fitting while holding it stalled every such build for fit_store's whole 30 min timeout
    fit_store(store, cid)
    box_make_room(store, cid, 0)
    return 0


def fit_store(store, keep):
    """PAD-2082: a new tree can push the card store past its cap. The store's cap covers the library, the cache and
    these trees together, and cardmount.sh owns it: ask it to evict the least recently booted (never this tree).
    Best effort: a failure here leaves the store a little over, and the next boot or fill tries again."""
    if os.path.realpath(store) != "/mnt/wsl/cards/spike3":
        return
    cm = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "spike2_emu", "cardmount.sh")
    if not os.path.exists(cm):
        return
    try:
        import subprocess
        subprocess.run(["bash", cm, "--cache-fit", "--keep", "s3:" + keep], timeout=1800)
    except Exception as e:                      # noqa: BLE001 - never fail a finished build over this
        print("[s3store] could not fit the card store to its cap: %s" % e)


#: room kept free on the container engine's disk beyond what a decrypt writes (PAD-2186): the slots' overlays, the
#: emulator image's own layers and a save state or two live on the same disk
BOX_SPARE_BYTES = 8 * 10**9


def _free_bytes(path):
    sv = os.statvfs(path)
    return sv.f_bavail * sv.f_frsize


def box_make_room(store, keep, need):
    """PAD-2186: on a Mac the store lives on the container engine's own disk (Colima's or Docker Desktop's VM),
    which cardmount.sh does not manage. Before a decrypt writes *need* bytes, and after it, the least recently
    run cards come out until *need* plus BOX_SPARE_BYTES is free; never *keep* and never a card a game has
    mounted. Run with the build lock held. Says so plainly when even that is not enough."""
    if os.environ.get("PAD_S3_BOX") != "1":
        return
    want = need + BOX_SPARE_BYTES
    if _free_bytes(store) >= want:
        return
    cd = os.path.join(store, "cards")
    busy = trees_in_use(store)
    olds = []
    for cid in os.listdir(cd) if os.path.isdir(cd) else ():
        tree = os.path.join(cd, cid)
        if cid in (keep, keep + ".partial") or cid in busy or not os.path.isdir(tree):
            continue
        olds.append((0 if cid.endswith(".partial") else last_used(tree), cid, tree))
    for _last, cid, tree in sorted(olds):
        shutil.rmtree(tree, ignore_errors=True)
        _gc_objects(store)
        print("[s3store] made room on the emulator's disk: removed %s (decrypted again if it is run again)"
              % cid, flush=True)
        if _free_bytes(store) >= want:
            return
    if need:
        raise SystemExit(
            "s3store: the emulator's disk is too full to decrypt this card: %.1f GB free, %.1f GB needed. "
            "Free some space in Docker, or give its machine a bigger disk." % (
                _free_bytes(store) / 1e9, want / 1e9))


def cmd_path(a):
    img = os.path.abspath(win_to_wsl(a.card))
    if os.path.isdir(img):
        # PAD-1722: a stored card's own folder (<store>/cards/<id>), for a card whose .raw has left the library
        # (Pokemon LE 0.87): it is its own tree when it is complete and current.
        if built(os.path.dirname(os.path.dirname(img)), os.path.basename(img)):
            touch_used(img)
            print(img)
            return 0
        print("s3store: %s is not a complete stored card" % img, file=sys.stderr)
        return 1
    cid = card_id(img)
    if built(a.store, cid):
        touch_used(card_dir(a.store, cid))
        print(card_dir(a.store, cid))
        return 0
    print("s3store: %s is not in the store (s3store.py build)" % cid, file=sys.stderr)
    return 1


def _du_objects(store):
    n = b = 0
    od = os.path.join(store, "objects")
    for root, dirs, files in os.walk(od):
        if os.path.basename(root) == "tmp":
            continue
        for fn in files:
            st = os.lstat(os.path.join(root, fn))
            n += 1
            b += st.st_blocks * 512
    return n, b


def cmd_status(a):
    cards = []
    cd = os.path.join(a.store, "cards")
    for cid in sorted(os.listdir(cd)) if os.path.isdir(cd) else []:
        doc = built(a.store, cid)
        if doc:
            cards.append(doc)
    n, disk = _du_objects(a.store)
    logical = sum(r["bytes"] for c in cards for r in c["roles"].values())
    images = sum(c["image_bytes"] for c in cards)
    out = {"store": a.store, "cards": [
        {"card_id": c["card_id"], "image_bytes": c["image_bytes"],
         "file_bytes": sum(r["bytes"] for r in c["roles"].values()),
         "new_bytes": sum(r["new_bytes"] for r in c["roles"].values())} for c in cards],
        "objects": n, "disk_bytes": disk, "file_bytes": logical, "image_bytes": images}
    if a.json:
        print(json.dumps(out, indent=2))
        return 0
    print("store: %s" % a.store)
    for c in out["cards"]:
        print("  %-60s files %6.2f GB  added %6.2f GB  (image %5.1f GB)" % (
            c["card_id"], c["file_bytes"] / 1e9, c["new_bytes"] / 1e9, c["image_bytes"] / 1e9))
    print("%d cards: %.1f GB of images -> %.2f GB of files -> %.2f GB on disk (%d objects)" % (
        len(cards), images / 1e9, logical / 1e9, disk / 1e9, n))
    return 0


def cmd_gc(a):
    removed, freed = _gc_objects(a.store)
    print("[s3store] gc: %d objects, %.2f GB freed" % (removed, freed / 1e9))
    return 0


def _gc_objects(store):
    """Unlink the objects no tree links any more: (count, bytes freed)."""
    removed = freed = 0
    od = os.path.join(store, "objects")
    for root, dirs, files in os.walk(od):
        for fn in files:
            p = os.path.join(root, fn)
            st = os.lstat(p)
            if os.path.basename(root) == "tmp" or st.st_nlink <= 1:
                freed += st.st_blocks * 512
                os.unlink(p)
                removed += 1
    return removed, freed


def cmd_remove(a):
    lockfd = _lock(a.store)
    try:
        d = card_dir(a.store, a.card_id)
        if not os.path.isdir(d):
            raise SystemExit("s3store: no card %s in the store" % a.card_id)
        if a.card_id in trees_in_use(a.store):
            raise SystemExit("s3store: %s is in use by a running game - not removing" % a.card_id)
        shutil.rmtree(d)
        print("[s3store] removed %s" % a.card_id)
        return cmd_gc(a)
    finally:
        os.close(lockfd)


# --------------------------------------------------------------------------
# THE STORE'S CAP (PAD-2082). David's card store holds the Spike 2 library, the Spike 2 cache and these trees under
# ONE size cap (cardmount.sh cache_limit_gb), least recently used out first. cardmount.sh does the evicting; this
# says, for each tree, when it was last used, what it costs, whether its card image can build it again, and whether
# a run has it mounted now.
# --------------------------------------------------------------------------
USED_STAMP = ".last_used"


def touch_used(tree):
    """Stamp a tree as used now: `path` is what every launch asks first."""
    try:
        with open(os.path.join(tree, USED_STAMP), "a"):
            pass
        os.utime(os.path.join(tree, USED_STAMP))
    except OSError:
        pass


def last_used(tree, doc=None):
    """The tree's last use: its stamp, else when it was built (a tree never
    launched since this existed goes before one that was)."""
    try:
        return int(os.stat(os.path.join(tree, USED_STAMP)).st_mtime)
    except OSError:
        pass
    try:
        return int(os.stat(os.path.join(tree, "manifest.json")).st_mtime)
    except OSError:
        return 0


#: a folder a path says is scratch (cardmount.sh src_is_scratch: the same list)
_SCRATCH = ("/tmp/", "/var/tmp/", "/Temp/", "/temp/", "/pytest-of-", "/pad_cardstage")


def is_scratch(path):
    p = "/" + path.replace("\\", "/").lstrip("/")
    return any(s in p for s in _SCRATCH) or bool(re.search(r"/PAD-\d+/|/pad\d+/", p))


def _drive_present(path):
    if path.startswith("/mnt/wsl/"):
        return False
    if re.match(r"^/mnt/[a-zA-Z]/", path):
        root = path[:6]
        try:
            return bool(os.listdir(root))
        except OSError:
            return False
    return not path.startswith("/mnt/")


def source_state(doc):
    """cardmount.sh cache_source_state for a tree: ok (its image is there as it
    was built from: it can be built again), changed (the image was rebuilt
    since), gone (deleted from a scratch folder), lost (deleted from a folder
    of somebody's own: the tree may be the last copy, never evicted),
    unreachable (its drive is not attached)."""
    img = doc.get("image") or ""
    try:
        st = os.stat(img)
    except OSError:
        st = None
    if st is not None:
        same = st.st_size == doc.get("image_bytes") and int(st.st_mtime) == doc.get("image_mtime")
        return "ok" if same else "changed"
    if os.path.isdir(os.path.dirname(img)) or _drive_present(img):
        return "gone" if is_scratch(img) else "lost"
    return "unreachable"


def trees_in_use(store):
    """Card ids a run has mounted now: s3run.sh lays its overlays on the tree,
    so the tree's path is in some process's mountinfo (every slot's mount
    namespace has a process in /proc)."""
    want = os.path.join(os.path.realpath(store), "cards") + "/"
    seen, out = set(), set()
    for pid in (os.listdir("/proc") if os.path.isdir("/proc") else ()):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/mountinfo" % pid, "rb") as f:
                data = f.read()
        except OSError:
            continue
        h = hash(data)
        if h in seen:
            continue
        seen.add(h)
        text = data.decode("utf-8", "replace")
        i = text.find(want)
        while i >= 0:
            j = i + len(want)
            k = j
            while k < len(text) and text[k] not in "/,: \n":
                k += 1
            if k > j:
                out.add(text[j:k])
            i = text.find(want, k)
    return out


def tree_kb(tree):
    """What removing the tree frees at most: its files' blocks whose object is
    linked by nothing else (a file two trees share costs neither alone)."""
    kb = 0
    for root, dirs, files in os.walk(tree):
        for fn in files:
            try:
                st = os.lstat(os.path.join(root, fn))
            except OSError:
                continue
            # a tree file is an object's hardlink: 2 links = this tree's alone
            if stat.S_ISREG(st.st_mode) and st.st_nlink <= 2:
                kb += getattr(st, "st_blocks", (st.st_size + 511) // 512) // 2
    return kb


def cmd_list(a):
    """One line a tree, tab-separated, least recently used first:
        tree <TAB> card_id <TAB> last_used_epoch <TAB> kb <TAB> state <TAB> use <TAB> image
    use: mounted | building | - .  A tree half built (.partial) is `building`."""
    cd = os.path.join(a.store, "cards")
    rows = []
    busy = trees_in_use(a.store)
    for cid in sorted(os.listdir(cd)) if os.path.isdir(cd) else []:
        tree = os.path.join(cd, cid)
        if cid.endswith(".partial") or not os.path.isdir(tree):
            continue
        doc = built(a.store, cid)
        if doc is None:
            try:
                with open(os.path.join(tree, "manifest.json")) as f:
                    doc = json.load(f)
            except (OSError, ValueError):
                doc = {}
        st = source_state(doc) if doc.get("image") else "changed"
        use = "mounted" if cid in busy else (
            "building" if os.path.isdir(tree + ".partial") else "-")
        rows.append((last_used(tree, doc), cid, tree_kb(tree), st, use, doc.get("image", "")))
    for last, cid, kb, st, use, img in sorted(rows):
        print("tree\t%s\t%d\t%d\t%s\t%s\t%s" % (cid, last, kb, st, use, img))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--store", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("card")
    b.add_argument("--key")
    b.add_argument("--force", action="store_true")
    b.add_argument("--tag", help="nothing to the build: a word for s3launch.sh --stop to find it by")
    b.add_argument("--roles", nargs="*", help="only these partitions (rootfs games ...)")
    p = sub.add_parser("path")
    p.add_argument("card")
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    sub.add_parser("gc")
    r = sub.add_parser("remove")
    r.add_argument("card_id")
    sub.add_parser("where")                  # the store's directory
    sub.add_parser("list")                   # trees by last use (PAD-2082)
    a = ap.parse_args(argv)
    a.store = a.store or default_store()
    if a.cmd == "where":
        print(a.store)
        return 0
    return {"build": cmd_build, "path": cmd_path, "status": cmd_status,
            "gc": cmd_gc, "remove": cmd_remove, "list": cmd_list}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
