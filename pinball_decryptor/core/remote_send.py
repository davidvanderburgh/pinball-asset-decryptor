"""Send a build's changes to a machine over remote access, instead of writing the whole card (PAD-1397).

A machine whose card was built with remote access on (PR #38, core/ssh_card.py) runs a key-only SSH server that
trusts this computer's own key (core/pad_ssh_key.py).  On both Spike 2 and Spike 3 the game partition is mounted
read-only at ``/games`` and the system partition at ``/``; root may remount either read-write, and the card's own
``/etc/init.d/game_monitor`` runs ``/games/game`` in a loop, so a game that is stopped starts again by itself.

So a Send:

1. **plans** what to change, from the build and the card it was built from, both read on this computer: every
   file, link and folder of the system and game partitions whose inode differs between the two (size, times,
   owner, mode, link target, blocks; then the bytes compared, so a file that only moved is no change), and the byte
   ranges the build patched in place inside files that kept their blocks (the build record: ``inplace`` on Spike 2,
   ``send_ranges`` on Spike 3).  A build that changes the boot partition, or turns remote access off on the card,
   is refused: that one needs the whole card written;
2. **checks** the machine is running that card: every game file this build leaves alone must be on the machine at
   the build's size, and every file it changes must be either the original's or what an earlier Send put there
   (the machine's own record, ``/data/pad/remote_send.json``), never something else;
3. **uploads** each changed file beside its destination under a temporary name and checks its sha1 on the machine
   (the only hash Spike 2's busybox has), only then remounts the partition read-write, renames them into place,
   applies the in-place ranges (read back after), removes what the build removed, and syncs;
4. **restarts the game** (``kill -9`` of the ``game`` process: game_monitor starts it again on the new files; on
   Spike 3 the crash mark its restart counter would count is taken off again) and remounts read-only.

The remote access session itself runs on the system partition (busybox is the shell and every tool a Send uses;
the server and libc are there too), so a file there is never changed in place, even by the delta: it is replaced
by a new file renamed over it (:func:`delta_replace`), which running programs don't see until the machine
restarts, and system files are removed only after every new one is in place.  Only game files, with the game
stopped, change in place.  PAD-1874: when the system partition hasn't room for a copy beside a data file no running
program holds (a multi-boot card's video mode pictures), its old copy is removed just before its new one goes on.

Files go on with the build's own owner and mode.  Nothing outside ``/`` and ``/games`` is touched apart from the
record in ``/data/pad``.  A Send interrupted part way leaves the machine running the files it had, with temporary
files removed; one cut off during the in-place step is finished by the next Send (the record says so)."""

import contextlib
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import stat
import threading
import time
from pathlib import Path

from .send_arrivals import Arrivals
from .send_map import SendMap, picture_of

GAMES = "/games"
ROOT = "/"
LEDGER = "/data/pad/remote_send.json"
#: PAD-1444 (David: "Network ssh compare is too slow. Can we cache this somehow?"): the sha1s the machine worked
#: out on earlier Sends, each with the file's size, times and inode as they were then (:class:`HashCache`)
HASH_CACHE = "/data/pad/hash_cache.json"
#: a record written as PAD restarted the machine still holds after that restart when the machine came up within
#: this many seconds of it: too soon for its card to have been taken out, rewritten on a computer and put back
HASH_CACHE_REBOOT = 300
#: PAD-1754 (David: "remote access updates need to be as quick as possible"): a multi-boot card's record of how
#: it was made, on its system partition (mkmulticard's build.json: when it was written; trees.json: an update
#: that stopped part way)
CARD_BUILD = "/usr/local/codeselect/build.json"
CARD_TREES = "/usr/local/codeselect/trees.json"
#: a machine whose clock is further than this from the computer's isn't trusted to say a file is older than its card
CLOCK_SLACK = 86400
#: a file of a shared store (``.blobs/<sha256>.<mode>.<uid>.<gid>``): named for what is in it
_BLOB_NAME = re.compile(r"^[0-9a-f]{64}\.[0-7]{4}\.\d+\.\d+$")
TMP_TAG = ".pad-send"
#: room kept free on a partition beyond the files a Send puts on it
SPARE = 8 << 20
#: PAD-1773: the same on the system partition.  It is read-only outside a Send, so nothing else writes there while
#: one runs; the margin only covers the file system's own bookkeeping (each file is also counted in whole blocks,
#: :func:`_on_disk`), and the 5% the file system keeps back for root stays untouched below it.  8 MB of a 16 MB free
#: Godzilla card refused a Send whose biggest change was one 15 MB mode file
ROOT_SPARE = 1 << 20
#: PAD-2784: beside a file a Send replaced while the game runs: the copy the game still has open, under this name, so
#: the card can go back to read-only.  The next Send takes it away
KEPT_TAG = ".pad-was"
#: PAD-2784: bytes a second put on the card while the game runs.  The game reads its clips off the same card, and one
#: that waits too long for a clip restarts itself.  Half of what a good Wi-Fi link carries; not measured on a real card
LIVE_RATE = 4 << 20
#: the file system's block: a file takes whole ones
FS_BLOCK = 4096
#: the longest command sent on the command line itself; longer goes as a script file (dropbear's MAX_CMD_LEN 9000)
SCRIPT_INLINE_MAX = 4000


class SendError(Exception):
    """A Send that must not (or could not) go ahead; the message is for the user."""


class Unreachable(SendError):
    """Nothing answered at the machine's address (PAD-1427: a remembered machine is looked for again)."""


def unreachable_reason(host, port, err, waited):
    """PAD-1430: what a failed connection to the machine means, said so the user knows what to do next.  A
    timeout means nothing is at that address; a refusal means a device is there without remote login; no route
    means this computer can't get to that network at all."""
    import errno
    import socket
    code = getattr(err, "winerror", None) or getattr(err, "errno", None)
    where = "%s on port %d" % (host, port)
    detail = getattr(err, "strerror", None) or str(err) or err.__class__.__name__
    if isinstance(err, socket.timeout) or code in (errno.ETIMEDOUT, 10060):
        return ("Nothing answered at %s in %g seconds: no device seems to be at that address right now. The router "
                "may have given the machine a different address since; press Find my machine to look for it. "
                "Is the machine switched on and finished starting up?" % (where, waited))
    if code in (errno.ECONNREFUSED, 10061):
        return ("A device is at %s, but it turned the connection away: it is not running remote login. Either "
                "it is not the machine (another device has that address now: press Find my machine), or the "
                "machine's card was not set up for remote access." % where)
    if code in (errno.EHOSTUNREACH, errno.ENETUNREACH, 10065, 10051):
        return ("This computer has no route to %s (%s). Is this computer on the same network as the machine, not "
                "a guest network or a VPN?" % (where, detail))
    return ("Couldn't reach %s (%s). Is the machine on, on your network, and running a card set up for remote "
            "access?" % (where, detail))


class NoGameRoom(SendError):
    """PAD-1915: the machine's game partition (/games) hasn't the room this Send needs.  *need* and *free* are in
    bytes; *platform* is the image's, filled in by :func:`send_image`.  Nothing has changed on the machine yet, so
    the app can offer to grow the partition into the SD card's unused room (core/testcard_grow.py) and send again."""

    def __init__(self, message, need=0, free=0):
        super().__init__(message)
        self.need, self.free, self.platform = need, free, ""


class NotThisCard(SendError):
    """The machine isn't running the card a build was made from: the quick Send can't be used, the full one can."""


def _sha1_chunks(chunks):
    h = hashlib.sha1()
    for _off, buf in chunks:
        h.update(buf)
    return h.hexdigest()


# ===================================================================== the two cards
def _fstab(reader):
    """The system partition's /etc/fstab, b'' when there is no such file.  PAD-1619: a card Stern's updater
    brought up to date has it as a link into /spk/packages, which is followed (its own bytes are the link text)."""
    from . import ssh_card
    from .card_extras import ExtrasError
    try:
        node = ssh_card.resolve(reader, "/etc/fstab")[1]
    except ExtrasError:
        return b""
    if node is None or stat.S_IFMT(node["mode"]) != stat.S_IFREG or node["size"] > (1 << 20):
        return b""
    return bytes(reader.read_file_bytes(node))


class _Tree:
    """One partition of one image, walked: ``{machine path: (kind, inode, signature)}``."""

    def __init__(self, reader, mount, digest=True):
        self.reader, self.mount = reader, mount
        #: PAD-2705: False when nothing asks for the sha1 of what a build put on (the undo data of a card's project)
        self.digest = digest
        self.entries = {}
        self._digests = {}                  # PAD-2330: {id(node): (node, sha1, pieces)} of the files read so far
        #: PAD-1543: each regular file's inode number in the image, so files that are one file under several
        #: names (a multi-boot card's shared store) can be told
        self.inos = {}
        for rel, kind, ino, node in reader.iter_tree():
            path = posixpath.join(mount, rel)
            self.entries[path] = (kind, node, self._sig(kind, node))
            if kind == "file":
                self.inos[path] = ino

    def _sig(self, kind, node):
        base = (kind, node["mode"], node["uid"], node["gid"])
        if kind == "dir":
            return base
        sig = base + (node["size"], node["mtime"], node["ctime"])
        if kind == "symlink":
            return sig + (self.reader.read_symlink(node),)
        if kind == "file":
            try:
                runs = tuple((f, d - self.reader.base, n) for f, d, n in self.reader.mapped_ranges(node))
            except Exception:                           # noqa: BLE001 - an inode we can't map: compare bytes
                runs = None
            return sig + (runs,)
        return sig

    def get(self, path):
        return self.entries.get(path)

    def chunks(self, node):
        return self.reader.read_file_chunks(node)

    def digests(self, node):
        """PAD-2330: ``(sha1, the sha1s of its 64 KB pieces as bytes)`` of a file, worked out in one read and kept."""
        got = self._digests.get(id(node))
        if got is None:
            from .send_pieces import digests
            got = self._digests[id(node)] = (node,) + digests(self.chunks(node))
        return got[1:]

    def digested(self, path):
        """:meth:`digests` of the file at *path* when it has been read, else None."""
        e = self.entries.get(path)
        got = self._digests.get(id(e[1])) if e is not None and e[0] == "file" else None
        return got[1:] if got else None

    def sha1(self, node):
        if self.mount == ROOT:                          # nothing asks for a system file's pieces
            return _sha1_chunks(self.chunks(node))
        return self.digests(node)[0]

    def pieces(self, node):
        """The file as ``[(sha1 hex, length)]``, one per 64 KB piece."""
        from .send_pieces import PIECE, hexes
        return [(h, min(PIECE, node["size"] - i * PIECE)) for i, h in enumerate(hexes(self.digests(node)[1]))]

    def link(self, node):
        return self.reader.read_symlink(node)

    def read_range(self, node, off, n):
        return self.reader.read_range(node, off, n)


class _ChunkFile(io.RawIOBase):
    """A file of the build image, read in order, for an upload."""

    def __init__(self, tree, node, arrived=None, pace=None):
        self._tree, self._node = tree, node
        self._pace = pace or (lambda n: None)           # PAD-2784: waits so that the card isn't kept busy
        #: PAD-2456: told how much of the file is on the machine for good while it uploads
        self.arrived = arrived
        self.rewind()

    def rewind(self):
        """PAD-1436: from the first byte again (an upload cut off by a dropped connection is sent again whole)."""
        self._it = iter(self._tree.chunks(self._node))
        self._buf, self._at = b"", 0

    def readable(self):
        return True

    def read(self, n=-1):
        if self._at >= len(self._buf):
            nxt = next(self._it, None)
            if nxt is None:
                return b""
            self._buf, self._at = bytes(nxt[1]), 0
        end = len(self._buf) if n is None or n < 0 else min(len(self._buf), self._at + n)
        out = self._buf[self._at:end]
        self._at = end
        self._pace(len(out))
        return out


class _Pace:
    """PAD-2784: called with each number of bytes, it waits so that they go at *rate* a second at most."""

    def __init__(self, rate, clock=time.monotonic, sleep=time.sleep):
        self.rate, self._clock, self._sleep, self._free = rate, clock, sleep, None

    def __call__(self, n):
        now = self._clock()
        self._free = max(now, self._free or now) + n / float(self.rate)
        if self._free - now > 0.05:
            self._sleep(self._free - now)


class Op:
    """One change: ``mkdir`` / ``put`` (a file whole) / ``link`` / ``delete`` / ``patch`` (byte ranges) / ``move`` (a
    file the machine has under another name, :func:`take_moves`)."""

    def __init__(self, kind, path, **kw):
        self.kind, self.path = kind, path
        self.mount = GAMES if path == GAMES or path.startswith(GAMES + "/") else ROOT
        self.node = kw.get("node")
        self.mode = kw.get("mode", 0)
        self.uid, self.gid = kw.get("uid", 0), kw.get("gid", 0)
        self.size = kw.get("size", 0)
        self.sha1 = kw.get("sha1")
        self.stock = kw.get("stock")          # the original's state: None (absent), ("file", sha1), ("link", t), ("dir",)
        self.target = kw.get("target")
        self.ranges = kw.get("ranges") or []  # [(off, built bytes, stock bytes)]
        self.from_ledger = kw.get("from_ledger", False)
        self.moved = ""                       # PAD-2380: the machine's file renamed to this one first (take_moves)

    def __repr__(self):
        return "Op(%s %s)" % (self.kind, self.path)


def _state(tree, entry):
    if entry is None:
        return None
    kind, node, _sig = entry
    if kind == "file":
        return ("file", tree.sha1(node))
    if kind == "symlink":
        return ("link", tree.link(node))
    if kind == "dir":
        return ("dir",)
    return ("other",)


def _desired(path, out_tree, src_tree, ranges=None, from_ledger=False):
    """The op that makes *path* on the machine what it is on the build, or None when the build has it as the
    original does (and *from_ledger* is False: the machine's record says an earlier Send changed it)."""
    o, s = out_tree.get(path), src_tree.get(path)
    if o is None:
        if s is None and not from_ledger:
            return None
        return Op("delete", path, stock=_state(src_tree, s), from_ledger=from_ledger)
    kind, node, sig = o
    if kind == "file" and s is not None and s[0] == "file" and s[2] == sig:
        # the very inode the original has, blocks and all: only the in-place ranges can differ, and they are
        # sent as ranges (a game's image.bin is gigabytes; reading or sending it whole is what this avoids)
        if ranges:
            return _patch(path, out_tree, src_tree, node, s[1], ranges, from_ledger)
        if not from_ledger:
            return None
    if kind == "file" and not out_tree.digest and (s is None or s[0] != "file" or s[1]["size"] != node["size"]):
        # not the original's file, by its size alone: gigabytes not read to say so
        return Op("put", path, node=node, size=node["size"], mode=stat.S_IMODE(node["mode"]), uid=node["uid"],
                  gid=node["gid"])
    stock = _state(src_tree, s)
    own = dict(mode=stat.S_IMODE(node["mode"]), uid=node["uid"], gid=node["gid"], stock=stock,
               from_ledger=from_ledger)
    same_owner = s is not None and s[2][1:4] == sig[1:4]
    if kind == "dir":
        if s is not None and s[0] == "dir" and s[2] == sig and not from_ledger:
            return None
        return Op("mkdir", path, **own)
    if kind == "symlink":
        t = out_tree.link(node)
        if stock == ("link", t) and same_owner and not from_ledger:
            return None
        return Op("link", path, target=t, **own)
    if kind == "file":
        digest = out_tree.sha1(node)
        if stock == ("file", digest) and same_owner and not ranges and not from_ledger:
            return None
        return Op("put", path, node=node, size=node["size"], sha1=digest, **own)
    raise SendError("%s on the build is a special file, which a Send can't put on a machine; Write the card "
                    "instead." % path)


def _patch(path, out_tree, src_tree, node, src_node, ranges, from_ledger=False):
    rr = []
    for off, n in ranges:
        rr.append((int(off), out_tree.read_range(node, off, n),
                   src_tree.read_range(src_node, off, n) if src_node is not None else None))
    return Op("patch", path, ranges=rr, stock=None, from_ledger=from_ledger)


class Plan:
    """What a Send changes, worked out from the build and its original.  Keeps both images open (``close``)."""

    def __init__(self, build, source, platform, trees, ranges, closers, card_id):
        self.build, self.source, self.platform = build, source, platform
        self.trees = trees            # {mount: (out_tree, src_tree)}
        self.ranges = ranges          # {path: [(off, n)]} recorded in-place ranges
        self._closers = closers
        self.card_id = card_id
        self.ops = []
        for mount, (out_t, src_t) in trees.items():
            for path in sorted(set(out_t.entries) | set(src_t.entries)):
                op = _desired(path, out_t, src_t, ranges.get(path))
                if op is not None:
                    self.ops.append(op)
        done = {op.path for op in self.ops}
        for path, rr in sorted(ranges.items()):
            if path in done:
                continue
            out_t, src_t = self.trees[_mount_of(path)]
            o, s = out_t.get(path), src_t.get(path)
            if o is None or o[0] != "file":
                continue
            self.ops.append(_patch(path, out_t, src_t, o[1], s[1] if s else None, rr))

    def close(self):
        for fn in reversed(self._closers):
            with contextlib.suppress(Exception):
                fn()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # what the machine's record asks for on top of this build's own changes
    def extra_for(self, ledger):
        if not ledger:
            return []
        have = {op.path for op in self.ops}
        extra = []
        for path in sorted(ledger.get("paths") or []):
            if path in have or _mount_of(path) not in self.trees:
                continue
            out_t, src_t = self.trees[_mount_of(path)]
            op = _desired(path, out_t, src_t, from_ledger=True)
            if op is not None:
                extra.append(op)
                have.add(path)
        for path, rr in sorted((ledger.get("ranges") or {}).items()):
            if _mount_of(path) not in self.trees:
                continue
            out_t, src_t = self.trees[_mount_of(path)]
            o, s = out_t.get(path), src_t.get(path)
            if o is None or o[0] != "file":
                continue
            known = next((op for op in self.ops + extra if op.path == path), None)
            if known is not None and known.kind == "put":
                continue
            mine = {r[0] for r in known.ranges} if known is not None else set()
            rest = [(off, n) for off, n in rr if int(off) not in mine]
            if not rest:
                continue
            op = _patch(path, out_t, src_t, o[1], s[1] if s else None, rest, from_ledger=True)
            if known is not None:
                known.ranges += op.ranges
            else:
                extra.append(op)
        return extra

    def record(self):
        """The machine's record once this build is on it: what differs there from the original."""
        return {"card": self.card_id,
                "paths": sorted(op.path for op in self.ops if op.kind != "patch"),
                "ranges": {op.path: [[off, len(b)] for off, b, _s in op.ranges]
                           for op in self.ops if op.kind == "patch"}}


def _mount_of(path):
    return GAMES if path == GAMES or path.startswith(GAMES + "/") else ROOT


def is_store_blob(path):
    """PAD-1754: *path* is a file of a multi-boot card's shared store, named for its content: the sha256 of its
    bytes, its mode and its owner (``.blobs/<sha256>.<mode>.<uid>.<gid>``; a ``.delta`` there is not)."""
    d, name = posixpath.split(path)
    return posixpath.basename(d) == ".blobs" and bool(_BLOB_NAME.match(name))


def card_built_from(build, trees):
    """PAD-1754: :meth:`Machine.card_built` from the card's build.json and trees.json (dicts, or None)."""
    import calendar
    if not isinstance(build, dict) or (isinstance(trees, dict) and trees.get("dirty")):
        return None                         # no record, or an update of the card that stopped part way
    try:
        return calendar.timegm(time.strptime(str(build.get("written")), "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError, OverflowError):
        return None


def untouched_store_files(machine, paths, built, sizes):
    """PAD-1754: the files among *paths* (a shared store's, :func:`is_store_blob`) the machine has as its card was
    made: their bytes are what their names say, so they are never read.  A file is one when the kernel's ctime
    says nothing has changed it since the card's record was written (*built*, :meth:`Machine.card_built`) and it is
    the size its image twin is (*sizes*).  ctime moves on any write, rename, chmod or touch on the machine, and
    nothing can set it back: a store file an older Send changed in place (before PAD-1543) is newer than its card
    and is compared.  A machine whose clock is far from the computer's, or earlier than its card, can't say."""
    paths = [p for p in paths if is_store_blob(p)]
    return {p for p, key in _ids_as_made(machine, paths, built).items() if p in sizes and key[0] == sizes[p]}


def _ids_as_made(machine, paths, built):
    """PAD-1754: ``{path: (size, mtime, inode, ctime)}`` of those of *paths* nothing has changed on the machine since
    *built*, or {} when it can't say (no record, its clock far from the computer's or earlier than its card)."""
    if built is None or not paths:
        return {}
    try:
        got = machine.file_ids(paths)
    except (SendError, OSError, ValueError):
        return {}
    if got is None:
        return {}
    now, ids = got
    if now is None or not (built <= now and abs(now - time.time()) <= CLOCK_SLACK):
        return {}
    return {p: key for p, key in ids.items() if key[3] <= built}


class CardRecord:
    """PAD-1754: what a multi-boot card's own record says of it: *built*, when it was made (build.json), and
    *files*, ``{path: (size, mtime, sha256)}`` of its game trees as the Send mounts them (trees.json)."""

    def __init__(self, built, files=None):
        self.built, self.files = built, files or {}


def recorded_files(trees):
    """PAD-1754: ``{path: (size, mtime, sha256)}`` of a copy-layout multi-boot card's game trees, from its
    trees.json, where the record says what the card holds: a game file the card's bypass patched, or one
    written as a delta of another tree's, is left out (its record is its source's).  {} for anything else."""
    out = {}
    if not isinstance(trees, dict) or trees.get("layout") != "parts" or trees.get("format") not in (1, 2):
        return out
    try:
        for im in trees.get("images") or ():
            m = re.match(r"^/dev/mmcblk0p(\d+)$", str(im.get("device")))
            if not m or int(m.group(1)) == 2:
                continue
            num = int(m.group(1))
            base = GAMES if num == 3 else "%s/p%d" % (TEMP_MOUNT, num)
            sub = str(im.get("tree") or "").strip("/")
            if sub:
                base += "/" + sub
            bypass = im.get("bypass") or {}
            skip = set(im.get("deltas") or ()) | {bypass.get("game_path"), bypass.get("sidx_path")}
            for rel, f in (im.get("files") or {}).items():
                sha = f.get("sha256") if isinstance(f, dict) else None
                if rel in skip or ".." in rel.split("/") or not (isinstance(sha, str) and len(sha) == 64):
                    continue
                out[posixpath.join(base, rel)] = (int(f["size"]), int(f["mtime"]), sha)
    except (TypeError, ValueError, KeyError, AttributeError):
        return {}
    return out


def card_record_from(build, trees, build_times):
    """PAD-1754: the card's :class:`CardRecord` from its build.json and trees.json (dicts, or None), or None.
    *build_times*: build.json's (mtime, ctime) as the card has them.  mkmulticard writes it with the two the
    same; a Send that put another card's build.json there gave it the image's mtime and the machine's ctime
    then, and that card's record would speak of files the Send may not have got to: not trusted."""
    built = card_built_from(build, trees)
    if built is None or not build_times or None in build_times:
        return None
    mtime, ctime = build_times
    if abs(ctime - mtime) > 5 or ctime > built + 3600:
        return None
    return CardRecord(built, recorded_files(trees))


def untouched_files(machine, sizes, record, image_shas=None):
    """PAD-1754: the files among *sizes* (``{path: the image's size}``) the machine has as its card was made, with
    what the image has: never read on either side.  Its ctime no newer than the card's record (*record*,
    :meth:`Machine.card_record`), and the size the image's is, and either a shared store's file (named for its
    bytes, :func:`untouched_store_files`) or one of a copy-layout card's game trees whose size, mtime and sha256
    on the card's record are the machine's file's, and the sha256 the image's own record says (*image_shas*,
    :func:`image_recorded_shas`)."""
    if record is None:
        return set()
    image_shas = image_shas or {}
    wanted = {p: n for p, n in sizes.items() if is_store_blob(p)}
    ours = {p: n for p, n in sizes.items() if p in record.files and p in image_shas
            and record.files[p][2] == image_shas[p] and record.files[p][0] == n}
    ids = _ids_as_made(machine, list(wanted) + list(ours), record.built)
    return {p for p, key in ids.items() if key[0] == sizes[p] and (p in wanted or key[1] == record.files[p][1])}


def image_recorded_shas(target):
    """PAD-1754: ``{path: sha256}`` of the image's files its own multi-boot record (trees.json) speaks for: those
    still as the image was made (ctime no newer than its build.json, size and mtime the record's)."""
    root = getattr(target, "trees", {}).get(ROOT)
    try:
        def js(path):
            e = root.entries.get(path)
            if not e or e[0] != "file":
                return None
            d = json.loads(root.reader.read_file_bytes(e[1]).decode("utf-8"))
            return d if isinstance(d, dict) else None
        b = root.entries.get(CARD_BUILD)
        if not b or b[0] != "file":
            return {}
        rec = card_record_from(js(CARD_BUILD), js(CARD_TREES), (b[1].get("mtime"), b[1].get("ctime")))
    except (AttributeError, OSError, ValueError, TypeError, KeyError):
        return {}
    if rec is None:
        return {}
    out = {}
    for path, (size, mtime, sha) in rec.files.items():
        mount = max((m for m in target.trees if path.startswith(m.rstrip("/") + "/")), key=len, default=None)
        e = target.trees[mount].entries.get(path) if mount else None
        if (e and e[0] == "file" and e[1].get("size") == size and e[1].get("mtime") == mtime
                and e[1].get("ctime") is not None and e[1]["ctime"] <= rec.built):
            out[path] = sha
    return out


# --------------------------------------------------------------- opening the images
def _partitions(path):
    from .ssh_card import _partitions as parts
    with open(path, "rb") as f:
        return parts(f)


def _same_bytes(a_path, a, b_path, b):
    if a[3] != b[3]:
        return False
    with open(a_path, "rb") as fa, open(b_path, "rb") as fb:
        fa.seek(a[2])
        fb.seek(b[2])
        left = a[3]
        while left:
            n = min(left, 4 << 20)
            if fa.read(n) != fb.read(n):
                return False
            left -= n
    return True


def open_plan(build, log=None):
    """The :class:`Plan` for the finished build at *build*.  Raises :class:`SendError` with what to do instead."""
    from ..plugins.stern import engine
    from . import ssh_card
    log = log or (lambda *a, **k: None)
    if not build or not os.path.isfile(build):
        raise SendError("There is no built image to send yet: build it first.")
    rec = engine.read_build_manifest(build) or {}
    if not rec.get("complete"):
        raise SendError("The image at %s is not a finished build; build it again." % build)
    info = ssh_card.inspect_image(build)
    if not info.get("supported"):
        raise SendError("Remote access isn't possible with this card: %s" % (info.get("reason") or ""))
    from . import pad_ssh_key
    mine = pad_ssh_key.public_line().split()
    if not info.get("enabled") or len(mine) < 2 or mine[1] not in info.get("public_keys", ""):
        raise SendError("This build has remote access off, or doesn't let this computer in. Turn Remote access "
                        "on (Network tab) and write the card onto the machine once; after that, Send works.")
    if info["platform"] == "stern-spike3":
        return _open_spike3(build, rec, log)
    return _open_spike2(build, rec, log)


def _open_spike2(build, rec, log, digest=True):
    from ..plugins.stern.ext4 import Ext4Reader
    stock = (rec.get("stock") or {}).get("path")
    if not stock or not os.path.isfile(stock):
        raise SendError("The card this image was built from (%s) isn't there any more, and a Send works out "
                        "what changed from it." % (stock or "unknown"))
    out_parts = {p[0]: p for p in _partitions(build)}
    src_parts = {p[0]: p for p in _partitions(stock)}
    for n in (2, 3):
        if n not in out_parts or n not in src_parts:
            raise SendError("This card's partitions aren't the usual Spike 2 layout; write the card instead.")
    if 1 in out_parts and not _same_bytes(build, out_parts[1], stock, src_parts.get(1, (1, 0, 0, -1))):
        raise SendError("This build changes the card's boot partition, which needs the whole card written.")
    closers, trees = [], {}
    fo, fs = open(build, "rb"), open(stock, "rb")
    closers += [fo.close, fs.close]
    try:
        for n, mount in ((2, ROOT), (3, GAMES)):
            o, s = out_parts[n], src_parts[n]
            trees[mount] = (_Tree(Ext4Reader(fo, o[2], o[3]), mount, digest),
                            _Tree(Ext4Reader(fs, s[2], s[3]), mount))
        text = _fstab(trees[ROOT][0].reader)
        if not any(line.split()[:2] == [b"/dev/mmcblk0p3", b"/games"] for line in text.splitlines()
                   if line.strip() and not line.startswith(b"#")):
            raise SendError("This card doesn't mount its game partition the usual Spike 2 way; write the card "
                            "instead.")
        off_mount = {src_parts[2][2]: ROOT, src_parts[3][2]: GAMES}
        ranges = {}
        for key, rr in (rec.get("inplace") or {}).items():
            part_off, _, rel = key.partition(":")
            mount = off_mount.get(int(part_off))
            if mount is None:
                raise SendError("This build patches a partition other than the system and game ones; write the "
                                "card instead.")
            ranges[posixpath.join(mount, rel.lstrip("/"))] = [(int(a), int(b)) for a, b in rr]
        card = {"name": os.path.basename(stock), "size": os.path.getsize(stock)}
        return Plan(build, stock, "stern-spike2", trees, ranges, closers, card)
    except BaseException:
        for fn in closers:
            fn()
        raise


def _open_spike3(build, rec, log):
    from ..plugins.stern import spike3_card
    from ..plugins.stern.ext4 import Ext4Reader
    from . import ssh_spike3
    stock = rec.get("source_path")
    if not stock or not os.path.isfile(stock):
        raise SendError("The card this image was built from (%s) isn't there any more, and a Send works out "
                        "what changed from it." % (stock or "unknown"))
    if "send_ranges" not in rec:
        raise SendError("This Spike 3 image was built by an older version, which didn't note what it changed in "
                        "place; build it again, then send.")
    out_parts = {p[0]: p for p in _partitions(build)}
    src_parts = {p[0]: p for p in _partitions(stock)}
    if 1 in out_parts and not _same_bytes(build, out_parts[1], stock, src_parts.get(1, (1, 0, 0, -1))):
        raise SendError("This build changes the card's boot partition, which needs the whole card written.")
    keys = ssh_spike3.key_for(build)
    stack = contextlib.ExitStack()
    try:
        trees = {}
        ro = stack.enter_context(ssh_spike3.open_rootfs(build, key_source=keys))
        rs = stack.enter_context(ssh_spike3.open_rootfs(stock, key_source=keys))
        trees[ROOT] = (_Tree(Ext4Reader(ro, 0, ro.size), ROOT), _Tree(Ext4Reader(rs, 0, rs.size), ROOT))
        go = spike3_card.open_games(build, key_source=keys)
        stack.callback(go.close)
        gs = spike3_card.open_games(stock, key_source=keys)
        stack.callback(gs.close)
        trees[GAMES] = (_Tree(Ext4Reader(go, 0, go.size), GAMES), _Tree(Ext4Reader(gs, 0, gs.size), GAMES))
        ranges = {p: [(int(a), int(b)) for a, b in rr] for p, rr in (rec.get("send_ranges") or {}).items()}
        card = {"name": os.path.basename(stock), "size": os.path.getsize(stock)}
        return Plan(build, stock, "stern-spike3", trees, ranges, [stack.close], card)
    except BaseException:
        stack.close()
        raise


# ===================================================================== the machine
class Machine:
    """What a Send asks of the machine.  :class:`SshMachine` over remote access; tests use a stand-in."""

    #: PAD-1436: where a machine says it lost the connection and got it back, and what it asks whether to stop
    #: trying; the Send sets them
    log = staticmethod(lambda *a, **k: None)
    cancel = staticmethod(lambda: False)

    def state(self, paths):
        """``{path: None | ("file", sha1) | ("link", target) | ("dir",) | ("other",)}``."""
        raise NotImplementedError

    def sizes(self, root):
        """``{path: size}`` of every regular file under *root*."""
        raise NotImplementedError

    def read_ranges(self, path, ranges):
        raise NotImplementedError

    def free(self, mount):
        raise NotImplementedError

    def free_for_root(self, mount):
        """Free room counting what the file system holds back for root."""
        raise NotImplementedError

    def remount(self, mount, rw):
        raise NotImplementedError

    def mkdir(self, path, mode, uid, gid):
        raise NotImplementedError

    def upload(self, path, fileobj, size, mode, uid, gid, callback=None):
        raise NotImplementedError

    def commit(self, renames, links, deletes):
        raise NotImplementedError

    def hardlink(self, pairs):
        """PAD-1543: make each ``(existing file, name)``'s *name* that same file (a hard link), replacing what the
        name was.  A multi-boot card's shared store: one file, held once, under each game's own name for it."""
        raise NotImplementedError

    def write_ranges(self, path, ranges):
        raise NotImplementedError

    def remove(self, paths):
        raise NotImplementedError

    def sync(self):
        raise NotImplementedError

    def restart_game(self):
        """Stop the game for game_monitor to start again; returns a line for the log."""
        raise NotImplementedError

    def read_ledger(self):
        raise NotImplementedError

    def write_ledger(self, data):
        raise NotImplementedError

    def close(self):
        pass

    def widen(self, log=None):
        """Make the connection fast for a Send's bulk (PAD-1434, :meth:`SshMachine.widen`); False when not."""
        return False

    # the full Send (an image that isn't a build of the card the machine runs)
    def layout(self):
        raise NotImplementedError

    def mounts(self):
        raise NotImplementedError

    def walk(self, root, skip=()):
        raise NotImplementedError

    def mount_part(self, num, path):
        raise NotImplementedError

    def umount_part(self, path):
        raise NotImplementedError

    def mount_dev(self, dev, path):
        """PAD-2380: mount the machine's device *dev*, mounted elsewhere already, at *path* too.  -> done?"""
        return False

    def raw_sha1(self, num):
        raise NotImplementedError

    def raw_write(self, num, fileobj, size, sha1):
        raise NotImplementedError

    def set_mtime(self, path, mtime):
        pass

    def file_sha1s(self, paths):
        """``{path: ("file", sha1)}`` for regular files (the full Send's compare); :meth:`state` by default."""
        return self.state(paths)

    def file_sizes(self, paths):
        """``{path: size}`` of the files at *paths* the machine has (PAD-1773)."""
        out = {}
        for d in sorted({posixpath.dirname(p) for p in paths}):
            out.update(self.sizes(d))
        return {p: out[p] for p in paths if p in out}

    # PAD-1444: what the hash record (HashCache) needs.  A machine that can't say leaves it off: every compare
    # hashes again, as before
    def file_ids(self, paths):
        """``(machine clock, {path: (size, mtime, inode, ctime)})`` for the regular files among *paths*, or None."""
        return None

    def link_counts(self, paths):
        """PAD-1874: ``{path: names}`` of the regular files among *paths*: how many names each has.  One the machine
        can't say is left out, and so is never removed before its new copy goes on (:func:`can_remove_first`)."""
        return {}

    def check_lane(self):
        """PAD-2330: a second connection to this machine that files can be read over (``file_sha1s``, then
        ``close``) while this one sends, or None."""
        return None

    def check_ranges(self, ranges, helper=None):
        """PAD-2456: parts of files (``(offset, length, path)``) read back from the card: ``{(path, offset): (the
        whole file's size, the part's piece sha1s end to end)}`` of those it could read, or None when this machine
        only hashes whole files.  *helper*: the one another connection put on the machine."""
        return None

    def boot_info(self):
        """``{"boot": boot id, "btime": when it booted, "now": its clock, "mounts": what / and /games are}``."""
        return None

    def card_built(self):
        """PAD-1754: when the machine's card was made, in seconds (a multi-boot card's build.json says), or None:
        a card without that record, or one whose last update stopped part way."""
        return None

    def card_record(self):
        """PAD-1754: the machine's card's :class:`CardRecord` (:func:`card_record_from`), or None."""
        built = self.card_built()
        return None if built is None else CardRecord(built)

    def read_hash_cache(self):
        return getattr(self, "_hash_cache", None)

    def write_hash_cache(self, data):
        self._hash_cache = data

    # the delta
    def block_hashes(self, path):
        """``(size, [sha1 of each DELTA_BLOCK])`` of the machine's file."""
        raise NotImplementedError

    def truncate(self, path, size):
        raise NotImplementedError

    def set_attrs(self, path, mode, uid, gid):
        raise NotImplementedError

    def copy(self, src, dst):
        """A copy of the machine's file made on the machine (mode, owner and times kept): the system partition's
        delta goes into it, then it is renamed over the original."""
        raise NotImplementedError

    # PAD-1435: 64 KB pieces the machine already has (send_pieces); a machine without its helper uses the delta
    def pieces_ready(self):
        """Whether the machine can hash and copy 64 KB pieces itself (``resources/pieces/padpieces``)."""
        return False

    def piece_hashes(self, paths):
        """``{path: (size, [sha1 hex of each send_pieces.PIECE])}`` of the machine's files (an unreadable one is
        left out)."""
        raise NotImplementedError

    def copy_pieces(self, copies):
        """Do *copies* ``[(src, soff, dst, doff, nbytes)]`` on the machine, in order (a missing *dst* is created,
        none is cut short).  Returns the bytes copied."""
        raise NotImplementedError

    def in_use(self):
        """Every file a running program has loaded or open (its program, libraries, open files): replacing one
        frees no room until the machine restarts, as the program keeps the old copy."""
        return set()

    def stop_game(self):
        raise NotImplementedError

    def reboot(self):
        raise NotImplementedError

    # ---- PAD-1427: what the machine shows while a Send changes it (a machine with no screen shows nothing)
    def game_pids(self):
        """PAD-2784: the process ids of the running game (a set), or None when this machine can't say."""
        return None

    def keep_open_copies(self, pairs):
        """PAD-2784: of the ``(file, other name)`` *pairs* about to be replaced, those a running program has open get
        the other name as well.  A file with no name left that is still open keeps its partition writable.  Returns the open files."""

    def drop_kept(self, paths):
        """PAD-2784: remove those of *paths* (:meth:`keep_open_copies`' names) no running program has open now."""

    def pause_game(self):
        """Hold the game for a Send: the card's own message screen says PAD is updating it."""

    def game_held(self):
        """True while a Send holds the machine's game (pause_game until resume_game or a stop)."""
        return False

    def resume_game(self, text=None):
        """The game back after a Send (the card's own loop starts it again); *text* is the screen's last word."""
        return self.restart_game()

    def screen_progress(self, done, total, what=""):
        """How far the Send is, for the machine's screen."""

    def screen_changing(self):
        """From here the machine's files change: a lost connection no longer puts the game back by itself."""

    def screen_stopped(self, changed):
        """A Send that stopped short (an error, Cancel): said on the machine; the game back if nothing changed."""


def screen_text(*lines):
    """A message for the card's own ``dprint``: four lines of sixteen characters, each centred."""
    return "".join(str(l)[:16].center(16) for l in lines[:4]).rstrip()


def _q(path):
    return shlex.quote(path)


#: PAD-2157: which processes are the game's loop and the game itself, by maker (core/maker_machines.py): the
#: scripts below say ``$PAD_LOOPS`` and ``$PAD_GAMES``
from .maker_machines import names_script as _names_script, PB_GAMEHOME as _PB_GAMEHOME, GAME_SH as _GAME_SH  # noqa: E402

#: Processes by the KERNEL's name for them (``/proc/<pid>/stat``): ``game`` is the program /games/game started on
#: both platforms, with or without modes (a hook that execs it hands the name on), ``game_monitor`` the card's
#: loop.  Not ``pidof``: Spike 2's is sysvinit's, which goes by the command line (a hook changes that), and not
#: ``pkill -f``, which matches the very shell running this.
PIDS_FN = r"""
pids_named() {
  for d in /proc/[0-9]*; do
    read -r s < "$d/stat" 2>/dev/null || continue
    case "$s" in *" ($1) "*) printf '%s ' "${d#/proc/}" ;; esac
  done
}
pids_of() {
  for n in "$@"; do pids_named "$n"; done
}
""" + _names_script()

#: the restart, as the card's own tools do it: kill -9 is a crash game_monitor restarts from, where a polite TERM
#: could be the game's own "exit" (Spike 3's game_monitor stops looping on exit reason 2).  Spike 3 counts the
#: restart in /tmp/game_restarts (five clear the connectivity cache, ten reboot): the mark this one left goes.
RESTART_SCRIPT = PIDS_FN + r"""
R=/tmp/game_restarts
before=" $(ls $R 2>/dev/null | tr '\n' ' ') "
old=$(pids_of $PAD_GAMES)
if [ -z "$old" ]; then echo "PAD_SEND_NOT_RUNNING"; exit 0; fi
# PAD-2157: on a Barrels of Fun machine a game that ends sends its loop (the login profile) to the error screen and a
# reboot; held for a moment, the profile waits, then starts the game again
[ -n "$PAD_HOLD" ] && : > "$PAD_HOLD"
kill -9 $old
if [ -n "$PAD_HOLD" ]; then
  i=0
  while [ $i -lt 20 ] && [ -n "$(pids_of $PAD_GAMES)" ]; do sleep 0.5; i=$((i+1)); done
  sleep 2
  rm -f "$PAD_HOLD"
fi
i=0
new=""
while [ $i -lt 40 ]; do
  sleep 1
  new=$(pids_of $PAD_GAMES)
  if [ -n "$new" ] && [ "$new" != "$old" ]; then break; fi
  new=""
  i=$((i+1))
done
for f in $(ls $R 2>/dev/null); do
  case "$before" in *" $f "*) ;; *) rm -f "$R/$f" ;; esac
done
if [ -n "$new" ]; then echo "PAD_SEND_RESTARTED $new"; else echo "PAD_SEND_NOT_BACK"; fi
"""

#: PAD-1427 (David: "what happens if we copy files over in the middle of a game? ... we need some way on the
#: machine to see feedback that the update is happening (and the connection is live)").  A Send holds the game the
#: way the card itself does for an update: game_monitor (its restart loop) is frozen (SIGSTOP), the game ended,
#: and the card's own message screen runs: boot_display + dprint, which Stern's updater uses for "APPLYING UPDATE
#: PLEASE WAIT" (/etc/init.d/game; Spike 3's S95game and game_monitor alike).  PAD redraws it every few seconds
#: with how far the Send is and a mark that moves while the connection is live; a watchdog on the machine puts
#: the game back (SIGCONT: the card's own loop restarts it) when PAD has gone quiet and nothing was changed yet.
SCREEN_DIR = "/run/pad-send-screen"
#: seconds without a word from PAD before the machine gives up on it
SCREEN_LOST = 45

#: PAD-1738 (David: "i want the screen on the pinball machine while it's updating to show more than just percentage.
#: ETA, speed, connection type (5GHz , 2.4GHz) etc. so we have confidence it is moving well"): the link the Send
#: runs over, asked of the CURRENT connection only - never a scan (wpa_cli status / signal_poll read what
#: wpa_supplicant already holds; iw link and iwconfig the driver's association).  The interface is the one holding
#: this login's address (dropbear's SSH_CONNECTION), else the default route's.
LINK_PROBE = r"""
me=$(echo $SSH_CONNECTION | cut -d' ' -f3); dev=""
for d in /sys/class/net/*; do
  n=${d##*/}; [ "$n" = lo ] && continue
  [ -n "$me" ] && ip addr show dev "$n" 2>/dev/null | grep -q "inet $me/" && { dev=$n; break; }
done
[ -n "$dev" ] || dev=$(awk '$2 == "00000000" {print $1; exit}' /proc/net/route 2>/dev/null)
[ -n "$dev" ] || exit 0
echo "dev=$dev"
if [ -d /sys/class/net/$dev/wireless ] || [ -d /sys/class/net/$dev/phy80211 ]; then
  echo "wifi=1"
  for c in /var/run/wpa_supplicant /var/run/padnet_wpa; do
    [ -S $c/$dev ] || continue
    wpa_cli -p $c -i $dev signal_poll 2>/dev/null
    wpa_cli -p $c -i $dev status 2>/dev/null | grep '^freq='
    break
  done
  iw dev $dev link 2>/dev/null | grep -E 'freq|signal'
  iwconfig $dev 2>/dev/null | grep -oE '(Frequency[:=][0-9.]+ GHz|Signal level[:=]-?[0-9]+)'
  awk -v d="$dev:" '$1 == d {print "level=" $4}' /proc/net/wireless 2>/dev/null
else
  echo "wired=$(cat /sys/class/net/$dev/speed 2>/dev/null)"
fi
"""


def parse_link(text):
    """What :data:`LINK_PROBE` printed, as ``{"kind": "wifi"|"wired"|"", "mhz": int, "dbm": int|None,
    "mbit": int}`` (0 / None where it was not said)."""
    got = {"kind": "", "mhz": 0, "dbm": None, "mbit": 0}
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if ln == "wifi=1":
            got["kind"] = "wifi"
        elif ln.startswith("wired="):
            got["kind"] = "wired"
            v = ln[6:].strip()
            got["mbit"] = int(v) if v.isdigit() and 0 < int(v) < 1000000 else 0
        m = re.match(r"(?:FREQUENCY=|freq=|freq:\s*)(\d+)", ln)
        if m and not got["mhz"]:
            got["mhz"] = int(m.group(1))
        m = re.match(r"Frequency[:=]([0-9.]+) GHz", ln)
        if m and not got["mhz"]:
            got["mhz"] = int(float(m.group(1)) * 1000)
        m = re.match(r"(?:RSSI=|signal:\s*|Signal level[:=]|level=)(-?\d+)", ln)
        if m and got["dbm"] is None:
            v = int(m.group(1))
            if -110 < v < 0:                    # a real reading (a driver's 0 or 255 is "not known")
                got["dbm"] = v
    return got


def link_words(link):
    """The link in eight characters or less, kind, band and signal together: ``5G 84%``, ``2.4G 61%``,
    ``WIFI 5G`` (no signal said), ``LAN 100M``, ``LINK OK`` when the machine could not say (PAD-1782: one page,
    so the band and the signal share the line's right half)."""
    link = link or {}
    if link.get("kind") == "wired":
        m = link.get("mbit") or 0
        if not m:
            return "LAN"
        return "LAN %dG" % (m // 1000) if m >= 1000 and not m % 1000 else "LAN %dM" % m if m < 100000 else "LAN"
    if link.get("kind") != "wifi":
        return "LINK OK"
    mhz = link.get("mhz") or 0
    band = "6G" if mhz >= 5925 else "5G" if mhz >= 4900 else "2.4G" if 2400 <= mhz < 2500 else ""
    if link.get("dbm") is None:
        return ("WIFI " + band).strip()
    sig = "%d%%" % max(0, min(100, 2 * (link["dbm"] + 100)))
    return (band or "WIFI") + " " + sig


def _num(v):
    return "%.1f" % v if v < 9.95 else "%d" % (v + 0.5)


def _short_size(n, total):
    """``4.2/23G``: done and total in the total's unit, eight characters or less."""
    for unit, size in (("G", 1 << 30), ("M", 1 << 20), ("K", 1 << 10)):
        if total >= size or unit == "K":
            return "%s/%s%s" % (_num(n / float(size)), _num(total / float(size)), unit)


def _short_rate(bps):
    """``3.9MB/S``, ``850KB/S``: seven characters or less."""
    if bps >= 1 << 20:
        return "%sMB/S" % _num(min(bps / float(1 << 20), 999))
    return "%dKB/S" % min(999, bps / 1024.0)


def _short_time(s):
    s = int(s + 0.5)
    if s < 60:
        return "%d SEC" % s
    if s < 3600:
        return "%d MIN" % ((s + 30) // 60)
    h, m = divmod((s + 30) // 60, 60)
    return "%dH %02dM" % (h, m) if h < 100 else "99H+"


def _eta_time(s):
    """``45S``, ``18M``, ``3H``: three characters (the whole-hour form from 100 minutes on)."""
    s = int(s + 0.5)
    if s < 60:
        return "%dS" % s
    if s < 99.5 * 60:
        return "%dM" % ((s + 30) // 60)
    return "%dH" % min(99, (s + 1800) // 3600)


class SendPace:
    """PAD-1738: how fast the Send's bytes go and when it will be done, from the counts it reports.  The speed is
    over the last :attr:`WINDOW` seconds up to NOW (a Send that stops moving shows its speed falling, not the last
    good one); the time left is the rest at the speed of the last :attr:`LONG` seconds (steadier)."""
    WINDOW = 20.0
    LONG = 120.0
    #: seconds of counts before a speed is said
    FIRST = 5.0

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.key = None
        self.points = []

    def add(self, done, total, kind):
        now = self.clock()
        if self.key != (kind, total) or (self.points and done < self.points[-1][1]):
            self.key, self.points = (kind, total), []
        if self.points and now - self.points[-1][0] < 0.5:
            self.points[-1] = (self.points[-1][0], done)
            return
        self.points.append((now, done))
        while len(self.points) > 2 and now - self.points[1][0] > self.LONG:
            self.points.pop(0)

    def _rate(self, span):
        if len(self.points) < 2:
            return None
        now = self.clock()
        if now - self.points[0][0] < self.FIRST:
            return None
        start = self.points[0]
        for p in self.points:
            if now - p[0] <= span:
                break
            start = p
        return max(0.0, (self.points[-1][1] - start[1]) / max(now - start[0], 0.001))

    def speed(self):
        return self._rate(self.WINDOW)

    def left(self):
        """Seconds still to go, or None while there is no telling."""
        rate = self._rate(self.LONG)
        if not rate or self.key is None:
            return None
        return max(0, self.key[1] - self.points[-1][1]) / rate

    def eta_words(self):
        """``ETA 52M`` (``ETA --`` for the first seconds, ``WAITING`` after two minutes of nothing): seven
        characters or less."""
        if self.speed() is None:
            return "ETA --"
        left = self.left()
        return "WAITING" if left is None else "ETA " + _eta_time(left)

    def speed_words(self):
        """``3.9MB/S`` (``--MB/S`` for the first seconds)."""
        bps = self.speed()
        return "--MB/S" if bps is None else _short_rate(bps)


#: PAD-1782: the spinner, always in the same place (the top line's last column), one step every redraw while PAD
#: is there; it stops when the connection does
SCREEN_SPIN = "|/-\\"
#: cells in the progress bar (each one is 10%)
SCREEN_BAR = 10


def progress_bar(pct):
    """``[####------] 42%``: sixteen characters."""
    pct = max(0, min(100, int(pct)))
    full = pct * SCREEN_BAR // 100
    return "[" + "#" * full + "-" * (SCREEN_BAR - full) + "]" + ("%d%%" % pct).rjust(4)


def send_screen(st, now=None):
    """The machine's screen during a Send: one page that never changes shape (PAD-1782; it was two pages taking
    turns, PAD-1738).  The card's own message screen is four lines of sixteen characters (``boot_display`` cuts
    every message there, whatever the font size), so every line is a full sixteen wide, left-aligned in one block,
    each value in a fixed place::

        KEEP POWER ON  |
        [####------] 42%
        4.2/23G  3.9MB/S
        ETA 52M   5G 84%

    The spinner turns on every redraw.  While the files are checked (the comparison counts per partition: a fast
    one reaches 99% and a slow one then says nothing for minutes) there is no bar, amount or time left, only how
    long the Send has run."""
    tick = st.get("tick", 0)
    top = "KEEP POWER ON".ljust(15) + SCREEN_SPIN[tick % len(SCREEN_SPIN)]
    link = link_words(st.get("link"))
    what = st["what"]
    pace = st.get("pace")
    if what in ("STARTING", "CHECKING"):
        second = {"STARTING": "GETTING READY", "CHECKING": "CHECKING FILES"}[what]
        third, eta = "", ""
    else:
        second = progress_bar(st.get("pct", 0))
        third, eta = "", ""
        if what in ("RECEIVING", "UPDATING") and st.get("total") and pace is not None:
            third = _short_size(st.get("done", 0), st["total"]).ljust(8) + pace.speed_words().rjust(8)
            eta = pace.eta_words()
    if not third and "t0" in st:
        third = "%s SO FAR" % _short_time((time.monotonic() if now is None else now) - st["t0"])
    fourth = eta.ljust(7) + " " + link.rjust(8)
    return screen_text(*(ln[:16].ljust(16) for ln in (top, second, third, fourth)))


SCREEN_FNS = PIDS_FN + r"""
W=@W@
pad_tools() {
  BD=""; DP=""
  for d in /games/spike3/bin /usr/local/spike /usr/local/bin; do
    if [ -z "$BD" ] && [ -x "$d/boot_display" ]; then BD="$d/boot_display"; fi
    if [ -z "$DP" ] && [ -x "$d/dprint" ]; then DP="$d/dprint"; fi
  done
  [ -n "$BD" ] && [ -n "$DP" ]
}
pad_say() {
  if ! pad_tools; then
    # PAD-1587: a JJP machine has no dprint; its own message screen (rungame.sh's "SECURITY KEY MISSING") is jimg
    J=/jjpe/gen1/scripts/jimg; P=/jjpe/gen1/miscfiles/graphics/JJP_logo_message.png
    [ -x "$J" ] && [ -f "$P" ] || return 0
    for p in $(pids_named jimg); do kill $p 2>/dev/null; done
    t=$(printf '%s' "$1" | cut -c1-16 | sed 's/^ *//; s/ *$//')
    m=$(printf '%s' "$1" | cut -c17-64 | sed 's/  */ /g; s/^ //; s/ $//')
    (trap '' HUP; DISPLAY=:0 exec "$J" 60000 "$P" "$t" "$m") </dev/null >/dev/null 2>&1 &
    return 0
  fi
  if [ -z "$(pids_named boot_display)" ]; then
    # detached from this session (the card's busybox has no setsid): hangup ignored, so it outlives the login
    (trap '' HUP; exec "$BD") </dev/null >/dev/null 2>&1 &
    sleep 1
  fi
  "$DP" "$1" >/dev/null 2>&1
}
pad_resume() {
  touch $W/done
  for p in $(pids_named boot_display) $(pids_named jimg); do kill $p 2>/dev/null; done
  c=$(cat $W/menu 2>/dev/null)
  [ -n "$c" ] && kill -CONT $c 2>/dev/null
  rm -f $W/menu
  m=$(cat $W/monitor 2>/dev/null)
  h=$(cat $W/held 2>/dev/null)
  if [ -z "$m" ] && [ -z "$h" ]; then echo "PAD_SEND_NOT_RUNNING"; return 0; fi
  old=" $(cat $W/game 2>/dev/null) "
  before=" $(cat $W/marks 2>/dev/null) "
  [ -n "$m" ] && kill -CONT $m
  # PAD-2157: the hold file gone, a Barrels of Fun machine's profile starts the game again
  [ -n "$h" ] && rm -f "$h"
  rm -f $W/held
  i=0
  new=""
  while [ $i -lt 40 ]; do
    sleep 1
    for p in $(pids_of $PAD_GAMES); do
      case "$old" in *" $p "*) ;; *) new=$p ;; esac
    done
    [ -n "$new" ] && break
    i=$((i+1))
  done
  for f in $(ls /tmp/game_restarts 2>/dev/null); do
    case "$before" in *" $f "*) ;; *) rm -f "/tmp/game_restarts/$f" ;; esac
  done
  rm -f $W/monitor
  if [ -n "$new" ]; then echo "PAD_SEND_RESTARTED $new"; else echo "PAD_SEND_NOT_BACK"; fi
}
"""

#: Simon (2026-12-03): the heartbeat - PAD is still there; when the watchdog gave up while PAD was only late (its
#: "lost" mark: Wi-Fi held the heartbeat back for 45 s while the Send carried on), the watchdog starts again and the
#: progress screen comes back, instead of "CONNECTION LOST / SEND AGAIN" staying up over a Send that is still going.
#: It ends with pad_say: the caller appends the screen's line
HEARTBEAT_SCRIPT = r"""
. @W@/fns
date +%s > $W/alive
if [ -f $W/lost ]; then
  rm -f $W/lost $W/done
  (trap '' HUP; exec /bin/sh $W/watch) </dev/null >/dev/null 2>&1 &
fi
[ -f $W/done ] || pad_say """

#: PAD-2006: the Send is about to change the machine's files.  When the watchdog already gave the game back (PAD was
#: quiet for SCREEN_LOST seconds while nothing had changed), it says so and changes nothing; else the phase is
#: "changing".  Which of the two came first is settled by one ``mkdir $W/fate`` (atomic): the watchdog makes it
#: before it gives the game back, this before it says "changing", and the one that finds it made stands down
CHANGING_SCRIPT = r"""
. @W@/fns
date +%s > $W/alive
if [ "$(cat $W/phase 2>/dev/null)" = "changing" ]; then echo PAD_SEND_CHANGING; exit 0; fi
if ! mkdir $W/fate 2>/dev/null; then echo PAD_SEND_GIVEN_BACK; exit 0; fi
echo changing > $W/phase
echo PAD_SEND_CHANGING
"""

#: the watchdog, left running on the machine for the length of the Send
SCREEN_WATCH = r"""
. @W@/fns
while true; do
  sleep 5
  [ -f $W/done ] && exit 0
  now=$(date +%s)
  last=$(cat $W/alive 2>/dev/null || echo $now)
  [ $((now - last)) -lt @LOST@ ] && continue
  if [ "$(cat $W/phase 2>/dev/null)" = "changing" ]; then
    # Simon (2026-12-03, a Send whose heartbeat was late for 45 s on Wi-Fi): "lost" marks that the watchdog gave up,
    # not that the Send finished - PAD's next heartbeat clears it, starts this watchdog again and redraws the progress
    touch $W/done $W/lost
    pad_say @LOST_CHANGED@
  else
    pad_say @LOST_SAFE@
    sleep 4
    # PAD-2006: PAD heard from again in the meantime, or it has begun changing files (it made `fate` first): the
    # game stays held
    last=$(cat $W/alive 2>/dev/null || echo 0)
    [ $(($(date +%s) - last)) -lt @LOST@ ] && continue
    mkdir $W/fate 2>/dev/null || continue
    pad_resume >/dev/null
  fi
  exit 0
done
"""

#: the game held for a Send: its loop frozen, the game ended, the message screen up, the watchdog started
PAUSE_SCRIPT = r"""
. @W@/fns
rm -f $W/done
rmdir $W/fate 2>/dev/null
date +%s > $W/alive
echo safe > $W/phase
ls /tmp/game_restarts 2>/dev/null | tr '
' ' ' > $W/marks
# the loop that starts the game again when it ends: game_monitor on a Stern; PAD-1587: rungame.sh on a JJP
# (jjp.service: xinit runs it); PAD-2157: S02pinprog and S11vidprog on a Pinball Brothers machine.  A Barrels of
# Fun machine's loop is its login profile, which waits while the hold file is there (core/ssh_bof.py)
rm -f $W/held
if [ -n "$PAD_HOLD" ]; then : > "$PAD_HOLD" && echo "$PAD_HOLD" > $W/held; fi
m=$(pids_of $PAD_LOOPS)
g=$(pids_of $PAD_GAMES)
echo "$m" > $W/monitor
echo "$g" > $W/game
[ -n "$m" ] && kill -STOP $m
# PAD-1587: the hold is checked, not assumed: the loop is stopped (state T) before the game is ended
for p in $m; do
  i=0
  while [ $i -lt 20 ]; do
    read -r st < /proc/$p/stat 2>/dev/null || break
    case "${st##*) }" in T*|t*) break ;; esac
    kill -STOP $p 2>/dev/null; sleep 0.1; i=$((i+1))
  done
done
[ -n "$g" ] && kill -9 $g
# Simon (2026-11-26): "This flickering is happening when the card is being updated" - a test card's menu (or a
# multi-boot card's) is not a game: it kept drawing beside the message screen.  It is frozen, not ended: ended, its
# select.sh would stop the menu network (padnet) the Send is using
c=$(pids_named codeselect)
echo "$c" > $W/menu
[ -n "$c" ] && kill -STOP $c
# PAD-2380: a Spike 3 card's menu (s3select) is run by the script /games/game leads to, so that script was ended above
# as "game", and the held loop starts both again: the menu left alone would draw beside the message screen
s=$(pids_named s3select)
[ -n "$s" ] && kill -9 $s
sleep 1
# PAD-1587: a game the loop started as the hold began (its restart and the hold crossed) is ended too, so no game
# runs on files a Send changes; the loop is stopped now, so none comes after it
for p in $(pids_of $PAD_GAMES); do
  read -r st < /proc/$p/stat 2>/dev/null || continue
  case "${st##*) }" in Z*) continue ;; esac
  case " $g " in *" $p "*) ;; *) kill -9 $p 2>/dev/null; g="$g $p" ;; esac
done
echo "$g" > $W/game
pad_say @TEXT@
(trap '' HUP; exec /bin/sh $W/watch) </dev/null >/dev/null 2>&1 &
echo "PAD_SEND_PAUSED $m"
"""

#: the game a machine runs, as the /games/game link names it; a JJP machine (PAD-1587) has no /games: its
#: setenv.sh names the game, said the same way (``/jjpe/<game>/game``) so machine_scan.game_of reads both
# PAD-2157: a Pinball Brothers machine says its game folder's program (/game/alien/pinprog: the game is "alien")
GAME_LINK = ('readlink /games/game 2>/dev/null || { [ -f /jjpe/gen1/setenv.sh ] && '
             '. /jjpe/gen1/setenv.sh >/dev/null 2>&1 && echo "/jjpe/$GAMENAME/game"; } || '
             '{ [ -f /etc/init.d/S02pinprog ] && { ' + _PB_GAMEHOME + '; } && echo "$G/pinprog"; } || '
             # PAD-2157: a Barrels of Fun machine has no game folder: its updater names the update it takes
             '{ [ -d /home/pinball/craze ] && G=$(' + _GAME_SH['bof'] + ') && [ -n "$G" ] && echo "/bof/$G/game"; } || '
             # PAD-2157: a Spooky machine: the title PAD's update named (scooby_doo)
             '{ { [ -d /game/code/uptest ] || [ -d /usr/local/lib/pad ]; } && G=$(' + _GAME_SH['spooky'] + ') && [ -n "$G" ] && echo "/spooky/$G/game"; } || '
             # PAD-2157: an American Pinball machine: the title PAD's update named (legends_of_valhalla)
             '{ [ -f /usr/local/lib/pad/src ] && G=$(' + _GAME_SH['ap'] + ') && [ -n "$G" ] && echo "/ap/$G/game"; } || '
             # PAD-2157: a Dutch Pinball machine (The Big Lebowski)
             '{ [ -f /home/dp/game/run.sh ] && echo "/dp/tbl/game"; } || '
             # PAD-2383: a Chicago Gaming machine: the game PAD's Write named (mm_remake)
             '{ [ -f /usr/local/lib/pad/cgc ] && G=$(' + _GAME_SH['cgc'] + ') && [ -n "$G" ] && echo "/cgc/$G/game"; }')
DESCRIBE_SCRIPT = GAME_LINK + '; cat /etc/hostname 2>/dev/null; df -k /games 2>/dev/null | tail -n 1'

#: the delta's view of a machine file: its size, then the sha1 of each block (busybox dd + sha1sum, both cards)
BLOCKS_SCRIPT = r"""
f=@F@
s=$(wc -c < "$f") || exit 1
echo $s
n=$(( (s + @BS@ - 1) / @BS@ ))
i=0
while [ $i -lt $n ]; do
  dd if="$f" bs=@BS@ skip=$i count=1 2>/dev/null | sha1sum
  i=$((i+1))
done
"""

#: what running programs hold: each one's program, its mapped libraries and its open files (busybox tools only).
#: PAD-1773: then each folder of the system partition bound somewhere else on it (a multi-boot card binds the
#: running image's modes, /usr/local/codeselect/modes/imgN, over /usr/local/padmode): a program sees a file there
#: by the name it was bound to, the Send by its own (:func:`held_paths`)
IN_USE_SCRIPT = r"""
for d in /proc/[0-9]*; do
  readlink "$d/exe"
  for f in "$d"/fd/*; do readlink "$f"; done
  sed -n 's|^[^/]*\(/.*\)$|\1|p' "$d/maps"
done 2>/dev/null | sort -u
awk '$5 == "/" {d = $3} {dev[NR] = $3; src[NR] = $4; at[NR] = $5}
     END {for (i in dev) if (dev[i] == d && src[i] != "/" && at[i] != "/") print "@BIND " at[i] " " src[i]}' \
  /proc/self/mountinfo 2>/dev/null
"""

#: PAD-2784: is this very file (not its name: a replaced one has lost that) open or mapped in a running program?  By
#: inode number, every program's read once: a Send can bring a hundred clips, and a command per open file takes the
#: machine seconds.  A number that matches by chance (another partition's) only keeps a name too many
OPEN_FN = r"""
H=" $({ ls -diL /proc/[0-9]*/exe /proc/[0-9]*/fd/* | awk '{print $1}'; cat /proc/[0-9]*/maps | awk '$5 > 0 {print $5}'; } \
  2>/dev/null | sort -u | tr '\n' ' ') "
is_open() {
  i=$(ls -di "$1" 2>/dev/null | awk '{print $1}')
  [ -n "$i" ] || return 1
  case "$H" in *" $i "*) return 0 ;; esac
  return 1
}
"""

#: PAD-1444: the machine's clock, then type, size, mtime, inode and ctime of each file (metadata only: no file is read)
IDS_SCRIPT = r"""
date +%s
stat -c '%f %s %Y %i %Z %n' -- @PATHS@ 2>/dev/null
true
"""

#: PAD-1444: which boot this is, when it began, the clock, and what is mounted at / and /games (device, subfolder)
BOOT_SCRIPT = r"""
cat /proc/sys/kernel/random/boot_id
awk '$1 == "btime" {print $2}' /proc/stat
date +%s
awk '$5 == "/" || $5 == "/games" {print $5, $3, $4}' /proc/self/mountinfo
"""

STATE_SCRIPT = r"""
while IFS= read -r p; do
  if [ -L "$p" ]; then printf 'L %s\n' "$(readlink "$p")"
  elif [ -d "$p" ]; then echo D
  elif [ -f "$p" ]; then printf 'F %s\n' "$(sha1sum "$p" | cut -d' ' -f1)"
  elif [ -e "$p" ]; then echo O
  else echo N
  fi
done
"""


#: PAD-1436: a connection that drops part way through a Send (a remote machine's internet link, its Wi-Fi) is dialled
#: again for this long before the Send gives up; the step it cut off is then done again
RECONNECT_FOR = 300
#: the waits between tries, seconds (the last one repeats)
RECONNECT_WAITS = (2, 5, 10, 15, 30)
#: PAD-1436: a keepalive this often keeps a router's or a tunnel's idle timer from dropping the connection while
#: the machine works on a long command (hashing a big file) and nothing else crosses it
KEEPALIVE = 15

#: PAD-1436: after a reconnect, the game hold as it was: the watchdog that gave up on PAD started again (the game
#: still held), or the game it had put back held again (nothing had changed yet)
REHOLD_SCRIPT = r"""
W=@W@
[ -f $W/fns ] || { echo PAD_SEND_GONE; exit 0; }
. $W/fns
date +%s > $W/alive
if [ ! -f $W/done ]; then echo PAD_SEND_HELD; exit 0; fi
if [ -f $W/monitor ]; then
  rm -f $W/done $W/lost
  (trap '' HUP; exec /bin/sh $W/watch) </dev/null >/dev/null 2>&1 &
  echo PAD_SEND_WATCHING
else
  echo PAD_SEND_RESUMED
fi
"""


def held_paths(out):
    """The files :data:`IN_USE_SCRIPT`'s *out* says running programs hold, each under every name the system
    partition gives it: PAD-1773, a file a program opened through a bound folder is held under its own name too."""
    held, binds = set(), []
    for ln in out.splitlines():
        if ln.startswith("@BIND "):
            parts = ln.split(" ")
            if len(parts) == 3 and parts[1].startswith("/") and parts[2].startswith("/"):
                binds.append((parts[1].rstrip("/"), parts[2].rstrip("/")))
        elif ln.startswith("/"):
            held.add(ln[:-len(" (deleted)")] if ln.endswith(" (deleted)") else ln)
    for at, src in binds:
        for p in list(held):
            if p.startswith(at + "/"):
                held.add(src + p[len(at):])
    return held


def _again(fn):
    """PAD-1436: a step of a Send that can be done twice to the same end: when the connection drops under it, the
    machine is dialled again and the step done again from its start."""
    def step(self, *a, **kw):
        tries = 0
        while True:
            try:
                return fn(self, *a, **kw)
            except SendError:
                raise
            except Exception as e:                      # noqa: BLE001 - only a dead connection is retried
                if self._alive():
                    raise
                tries += 1
                if tries > 5:
                    raise SendError("The connection to the machine kept dropping; send again.") from None
                self.reconnect(e)
                for arg in list(a) + list(kw.values()):
                    if hasattr(arg, "rewind"):          # a file being sent goes again from its start
                        arg.rewind()
    step.__name__, step.__doc__ = fn.__name__, fn.__doc__
    return step


# PAD-1434: the Send's faster connection (SshMachine.widen)
LISTENER_PIDFILE = "/var/run/pad-sshd.pid"  # the machine's own listener (resources/ssh/sshd, Spike 2 and 3)
WIDE_PIDFILE = "/var/run/pad-sshd-send.pid"
WIDE_WINDOW = 4194304
WIDE_PORTS = (2222, 22222, 42222)
LANES = 2  # connections at once: one per core of the machine (a third added 4% over Wi-Fi)
SPREAD_MIN = 2 << 20  # a file smaller than this goes over one connection

# PAD-1465: a Send's big writes over plain TCP to the machine's helper (padpieces recv), not through SSH.  On a
# Godzilla's Wi-Fi (ARMv7, dropbear offering only AES-CTR + HMAC-SHA2-256) SSH tops out at 3.7-4.6 MB/s with the
# wide window and two lanes; raw TCP into the helper did 7-8 MB/s with the game running.  Every frame is signed with
# a key that went over SSH and is checked on the machine BEFORE it is written, so the bytes are no less trusted.
# PAD_SEND_RAW=0 keeps every byte on SSH.
RAW_MIN = SPREAD_MIN  # writes smaller than this stay on SSH (a raw lane costs a command and a connection)
RAW_FRAME = 1 << 20  # bytes per signed frame (the helper takes up to 4 MiB)
RAW_LANES = LANES  # raw connections at once (the helper is one process per connection, one per core)
RAW_HELLO = b"pad-recv hello"


def plain_allowed():
    """PAD-1467: False when the user keeps every byte on the encrypted connection (``PAD_SEND_RAW=0``, PAD-1465's
    switch for a Send's big writes; ``PAD_SEND_PLAIN=0`` says the same).  The Network tab's live view of the
    machine's screen asks this before it uses a plain connection of its own."""
    off = ("0", "no", "off", "false")
    return (os.environ.get("PAD_SEND_RAW", "1").strip().lower() not in off
            and os.environ.get("PAD_SEND_PLAIN", "1").strip().lower() not in off)
# stop a temporary listener, only when the pid in its file is still one (a stale file's pid may be reused)
WIDE_STOP = ("p=$(cat {f} 2>/dev/null); if [ -n \"$p\" ] && tr '\\000' ' ' < /proc/$p/cmdline 2>/dev/null "
             "| grep -q {f}; then kill \"$p\"; fi; rm -f {f}").format(f=WIDE_PIDFILE)


def _window(args):
    """The receive window a dropbear command line asks for (its default when none)."""
    for i, a in enumerate(args):
        v = args[i + 1] if a == "-W" and i + 1 < len(args) else a[2:] if a.startswith("-W") and len(a) > 2 else None
        if v is not None:
            with contextlib.suppress(ValueError):
                return int(v)
    return 24576


def _connect_lane(host, port, identity):
    return SshMachine(host, port, expect=identity)


def _pieces(fileobj, size, piece=1 << 20):
    off = 0
    while off < size:
        data = fileobj.read(min(piece, size - off))
        if not data:
            break
        yield off, data
        off += len(data)


def _home_network(host):
    """PAD-1465: whether *host* is on this computer's own network (a private or link-local address), where the
    raw lanes may carry a Send's bytes."""
    import ipaddress
    import socket
    try:
        ip = ipaddress.ip_address(socket.gethostbyname(host))
    except (OSError, ValueError):
        return False
    if ip.is_loopback:
        return _LOOPBACK_OK
    return ip.is_private or ip.is_link_local


#: tests drive the helper on this computer
_LOOPBACK_OK = False


class _RawFailed(Exception):
    """PAD-1465: the raw lane couldn't carry a write (the step then goes over SSH)."""


def raw_frame(key, seq, kind, path=b"", off=0, data=b""):
    """One frame of the helper's ``recv`` (padpieces.c): header, path, data, HMAC-SHA1 over the sequence number
    and all of it."""
    import hmac
    import struct
    hdr = struct.pack(">BQII", ord(kind), off, len(data), len(path))
    mac = hmac.new(key, struct.pack(">Q", seq), hashlib.sha1)
    mac.update(hdr)
    mac.update(path)
    mac.update(data)
    return hdr + path, mac.digest()


class _RawLane:
    """PAD-1465: one plain TCP connection into the machine's helper, started over the SSH connection *machine*."""

    def __init__(self, machine):
        import hmac
        import socket
        self.key, self.seq, self.chan, self.sock = os.urandom(32), 0, None, None
        self._heard, self.asked, self.written = b"", 0, 0
        try:
            self.chan = machine.t.open_session()
            self.chan.settimeout(20)
            self.chan.exec_command("%s recv" % machine._pieces)
            self.chan.sendall(self.key.hex().encode() + b"\n")
            self.chan.shutdown_write()
            line = b""
            until = time.monotonic() + 20
            while not line.endswith(b"\n"):
                if time.monotonic() > until:
                    raise _RawFailed("the helper didn't say its port")
                got = self.chan.recv(256)
                if not got:
                    raise _RawFailed("the helper stopped: %s" % line.decode("utf-8", "replace").strip())
                line += got
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("port "):
                raise _RawFailed(text or "no port")
            self.sock = socket.create_connection((machine.host, int(text[5:])), timeout=5)
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with contextlib.suppress(OSError):
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 << 20)
            self.sock.settimeout(120)
            self.sock.sendall(hmac.new(self.key, RAW_HELLO, hashlib.sha1).digest())
        except BaseException:
            self.close()
            raise

    def write(self, path, off, data):
        head, mac = raw_frame(self.key, self.seq, "W", path.encode("utf-8", "surrogateescape"), off, data)
        self.seq += 1
        self.sock.sendall(head)
        self.sock.sendall(data)
        self.sock.sendall(mac)

    def ask(self):
        """PAD-2456: have the helper say when all sent so far is written; :meth:`hear` counts its answers."""
        head, mac = raw_frame(self.key, self.seq, "S")
        self.seq += 1
        self.asked += 1
        self.sock.sendall(head + mac)

    def _line(self):
        """The next whole line heard that isn't an answer to :meth:`ask`, or None."""
        while b"\n" in self._heard:
            line, _, self._heard = self._heard.partition(b"\n")
            if not line.startswith(b"at "):
                return line.decode("utf-8", "replace").strip()
            self.written += 1
        return None

    def hear(self):
        """Take in what the helper has said, without waiting for it: how many :meth:`ask` it has answered."""
        while self.written < self.asked:
            self.sock.settimeout(0)
            try:
                got = self.sock.recv(600)
            except BlockingIOError:
                break
            finally:
                self.sock.settimeout(120)
            self._heard += got
            text = self._line()
            if text is not None or not got:
                raise _RawFailed(text or "the machine closed the connection")
        return self.written

    def finish(self):
        """End the stream; the bytes the helper wrote, once it says they all are."""
        head, mac = raw_frame(self.key, self.seq, "E")
        self.sock.sendall(head + mac)
        text = self._line()
        while text is None:
            got = self.sock.recv(600)
            if not got:
                text = self._heard.decode("utf-8", "replace").strip()
                break
            self._heard += got
            text = self._line()
        if not text.startswith("ok "):
            raise _RawFailed(text or "the machine closed the connection")
        return int(text[3:])

    def close(self):
        for c in (self.sock, self.chan):
            if c is not None:
                with contextlib.suppress(Exception):
                    c.close()
        self.sock = self.chan = None


class _NotLetIn(Exception):
    """The machine refused this computer's key for one user."""


class _UserSftp:
    """PAD-2157: file transfer for a login that isn't root: root's folders (``/var/lib/pad``, ``/run/pad...``)
    are the user's own (core/maker_machines.py USER_PATHS)."""

    def __init__(self, sftp, user):
        self._sftp, self._user = sftp, user

    def __getattr__(self, name):
        attr = getattr(self._sftp, name)
        if not callable(attr):
            return attr
        from . import maker_machines

        def call(*args, **kw):
            args = [maker_machines.user_path(a, self._user) if isinstance(a, str) else a for a in args]
            return attr(*args, **kw)
        return call


class SshMachine(Machine):
    """A machine over remote access, logged in as root with this computer's key."""

    def __init__(self, host, port=22, timeout=15, expect=None):
        """*expect* (PAD-1434): the identity this must be, ``(kind, base64)``, for a second connection to a
        machine already logged in to; it is never remembered for this port."""
        self.host, self.port, self._timeout, self._expect = host, int(port), timeout, expect
        # PAD-1434 (widen): the connections big files are spread over, the usual connection while a wide one
        # stands in for it, that wide one, and the temporary listener's port
        self._lanes, self._parked, self._wide, self._wide_port = [], None, None, None
        self._widened, self._boot = False, ""
        self._dial()
        if expect is None:                              # a lane (PAD-1434) never reconnects on its own
            _rc, out = self.sh("cat /proc/sys/kernel/random/boot_id 2>/dev/null", check=False)
            self._boot = out.strip()

    def _dial(self):
        from . import maker_machines
        # PAD-2157: root first, as every machine but The Big Lebowski lets in; then its console user (a fresh
        # connection: a server won't take another user on the same one).  A reconnect tries the one that worked.
        users = list(maker_machines.LOGINS)
        if getattr(self, "user", None) in users:
            users.remove(self.user)
            users.insert(0, self.user)
        for n, user in enumerate(users):
            try:
                return self._dial_as(user)
            except _NotLetIn:
                if n == len(users) - 1:
                    raise SendError("%s didn't let this computer in. Write the card onto the machine once with "
                                    "Remote access on, from this computer, and Send works after that."
                                    % self.host) from None

    def _dial_as(self, user):
        import socket
        import paramiko
        from . import pad_ssh_key
        host, timeout, expect = self.host, self._timeout, self._expect
        try:
            # a machine on the home network answers in milliseconds: an address nothing answers at is said soon
            # (PAD-1427: and a remembered machine is then looked for at another one)
            sock = socket.create_connection((host, self.port), timeout=min(timeout, 5))
        except OSError as e:
            raise Unreachable(unreachable_reason(host, self.port, e, min(timeout, 5))) from None
        t = paramiko.Transport(sock)
        try:
            t.start_client(timeout=timeout)
            key = t.get_remote_server_key()
            known = pad_ssh_key.host_key(host, self.port) if expect is None else expect
            mine = self.identity = (key.get_name(), key.get_base64())
            if expect is not None and tuple(expect) != mine:
                raise SendError("%s:%d is not the machine this computer is sending to." % (host, self.port))
            if known is not None and tuple(known) != mine:
                raise SendError("%s answered with a different identity from the last time, so this computer "
                                "won't log in to it. If the machine's card was rewritten from scratch, use "
                                "Forget this machine on the Network tab and try again." % host)
            try:
                t.auth_publickey(user, pad_ssh_key.load_private())
            except paramiko.AuthenticationException:
                raise _NotLetIn() from None
            if known is None:
                pad_ssh_key.remember_host(host, self.port, *mine)
            t.set_keepalive(KEEPALIVE)
            self.t, self.user = t, user
            sftp = paramiko.SFTPClient.from_transport(t)
            self.sftp = sftp if user == "root" else _UserSftp(sftp, user)
        except BaseException:
            t.close()
            raise

    def _alive(self):
        t = getattr(self, "t", None)
        if t is None or not t.is_active():
            return False
        # PAD-1434/1436: a widened Send writes over its lanes too: one of them gone is a dropped connection
        return all(lane is self or lane.t.is_active() for lane in getattr(self, "_lanes", ()))

    def reconnect(self, why=None):
        """PAD-1436: the connection dropped under a Send: dial the machine again (for :data:`RECONNECT_FOR`
        seconds), check it is the same run of it (not restarted), and put the game hold back as it was."""
        self.close()
        self.log("The connection to the machine dropped%s; connecting again..."
                 % ((" (%s)" % str(why).strip().rstrip(":")) if why is not None and str(why).strip() else ""),
                 "warning")
        until = time.monotonic() + RECONNECT_FOR
        n = 0
        while True:
            if self.cancel():
                raise SendError("Send canceled.")
            try:
                self._dial()
                break
            except SendError as e:
                if not isinstance(e, Unreachable):
                    raise                               # a different identity, a refused key: never retried
                last = e
            except Exception as e:                      # noqa: BLE001 - the link half up: tried again
                last = e
            wait = RECONNECT_WAITS[min(n, len(RECONNECT_WAITS) - 1)]
            n += 1
            if time.monotonic() + wait > until:
                raise SendError("The connection to the machine dropped and it didn't answer again for %d minutes "
                                "(%s). Send again once it can be reached: the next Send picks up where this one "
                                "stopped." % (RECONNECT_FOR // 60, str(last).strip() or type(last).__name__)) from None
            for _ in range(int(wait * 10)):
                if self.cancel():
                    raise SendError("Send canceled.")
                time.sleep(0.1)
        _rc, out = self.sh("cat /proc/sys/kernel/random/boot_id 2>/dev/null", check=False)
        if self._boot and out.strip() and out.strip() != self._boot:
            self._paused = False
            raise SendError("The machine restarted while the Send was running. Send again: the next Send picks up "
                            "where this one stopped.")
        if getattr(self, "_paused", False):
            _rc, out = self.sh(self._fns(REHOLD_SCRIPT), check=False, timeout=60)
            if "PAD_SEND_GONE" in out:
                self._paused = False
                raise SendError("The machine restarted while the Send was running. Send again: the next Send "
                                "picks up where this one stopped.")
            if "PAD_SEND_RESUMED" in out:
                # its watchdog gave the game back (nothing had changed yet): held again before going on
                self._beat_stop.set()
                self._paused = False
                self.pause_game()
        if self._widened:
            # PAD-1434: the faster connection went with the old one (close() stopped its listener when it could):
            # started again, or the Send carries on over the usual one
            self._widened = False
            self.widen(self.log)
        self.log("Connected again; the Send carries on.", "info")

    def close(self):
        if getattr(self, "_pieces", None):
            with contextlib.suppress(Exception):
                self.sh("rm -f %s" % self._pieces, check=False, timeout=20)
            self._pieces = None
        lanes, self._lanes = self._lanes, []
        for lane in lanes:
            if lane is not self and lane is not self._wide:
                lane.close()
        if self._wide_port is not None:
            # the temporary listener goes with the Send: over the wide connection, or the usual one if that died
            # (a session is a process of its own, so the one asking outlives the kill)
            for t, sftp in ((self.t, self.sftp), self._parked):
                self.t, self.sftp = t, sftp
                try:
                    self.sh(WIDE_STOP, timeout=20)
                    break
                except Exception:  # noqa: BLE001 - a dead connection; the next Send stops a stale one first
                    continue
            self._wide_port = None
        if self._parked is not None:
            self._wide.close()
            (self.t, self.sftp), self._parked, self._wide = self._parked, None, None
        with contextlib.suppress(Exception):
            self.sftp.close()
        with contextlib.suppress(Exception):
            self.t.close()

    # ---- PAD-1434: a faster connection for the Send
    def _listener_args(self):
        """The arguments the machine's own listener runs with, or ``None`` when it isn't the one PAD set up."""
        _rc, out = self.sh("p=$(cat %s 2>/dev/null) && [ -n \"$p\" ] && tr '\\000' '\\n' < /proc/$p/cmdline"
                           % LISTENER_PIDFILE, timeout=20, check=False)
        args = [a for a in out.split("\n") if a]
        return args if args and posixpath.basename(args[0]) == "dropbear" else None

    def widen(self, log=None):
        """Make this connection a fast one for a Send, and open a second beside it (PAD-1434).

        Dropbear's own receive window (24 KB) holds one connection to ~1.4 MB/s over a machine's Wi-Fi, whatever
        the radio could carry.  A card set up since this starts its listener with ``-W 4194304``; one set up
        before runs the old start script until it is rewritten, so a temporary listener is started beside it:
        the machine's own listener's arguments with another port and the wider window.  It must answer with this
        machine's identity, and is stopped by :meth:`close`.  Then big files go over two connections at once (one
        per core of the machine).  Measured on a Godzilla (Wi-Fi, 72 Mb/s link): 1.4 MB/s before, 3.6 with the
        window, 4.2 with both.  Anything failing leaves the Send on the connection it has.  True when widened."""
        say = log or (lambda *_a: None)
        lanes, port = [], self.port
        try:
            args = self._listener_args()
            if args is None:
                return False
            if _window(args) < WIDE_WINDOW:
                port = self._start_wide(args)
            for _n in range(LANES if port != self.port else LANES - 1):
                try:
                    lanes.append(_connect_lane(self.host, port, self.identity))
                except Exception:  # noqa: BLE001 - one wide connection is still the most of it
                    if not lanes and port != self.port:
                        raise
                    break
        except Exception as e:  # noqa: BLE001 - never stops a Send: the usual connection carries it
            for lane in lanes:
                lane.close()
            if self._wide_port is not None:
                with contextlib.suppress(Exception):
                    self.sh(WIDE_STOP, timeout=20)
                self._wide_port = None
            say("A faster connection didn't start (%s); sending over the usual one."
                % (str(e)[:120] or type(e).__name__), "info")
            return False
        if port != self.port:
            # the wide connection does all of it; the usual one waits to stop the temporary listener if need be
            self._parked = (self.t, self.sftp)
            self.t, self.sftp = lanes[0].t, lanes[0].sftp
            self._wide = lanes[0]
            self._lanes = lanes if len(lanes) > 1 else []
        elif lanes:
            self._lanes = [self] + lanes
        if port != self.port or self._lanes:
            say("Sending over %s%s." % ("two connections at once" if self._lanes else "a faster connection",
                                        " with a wider window" if port != self.port else ""), "info")
        self._widened = True
        return True

    def _start_wide(self, args):
        keep, skip = [args[0]], False
        for a in args[1:]:
            if skip:
                skip = False
                continue
            if a in ("-p", "-P", "-W"):
                skip = True
                continue
            if a[:2] in ("-p", "-P", "-W") or a in ("-F", "-E"):
                continue  # an attached value, or the foreground (a temporary listener must let the step return)
            keep.append(a)
        self.sh(WIDE_STOP, timeout=20)
        last = ""
        for port in WIDE_PORTS:
            if port == self.port:
                continue
            cmd = " ".join(_q(a) for a in keep + ["-p", str(port), "-P", WIDE_PIDFILE, "-W", str(WIDE_WINDOW)])
            rc, out = self.sh(cmd + " 2>&1", timeout=20, check=False)
            if rc == 0:
                self._wide_port = port
                return port
            last = out.strip()[-120:]
        raise SendError(last or "no free port")

    # ---- PAD-1465: big writes over plain TCP into the machine's helper
    def _raw_ready(self):
        if getattr(self, "_raw_off", False) or os.environ.get("PAD_SEND_RAW", "1") == "0":
            return False
        if not _home_network(self.host):
            return False  # signed but not secret: never over the internet (a forwarded port, a tunnel)
        try:
            return self.pieces_ready()
        except Exception:  # noqa: BLE001 - no helper: SSH carries it, as before
            return False

    def _raw_send(self, path, pieces, progress=None, arrived=None):
        """``(offset, bytes)`` pieces of one file over :data:`RAW_LANES` raw connections at once, cut into signed
        frames.  Raises :class:`_RawFailed` when they couldn't carry it (nothing unsigned was written).

        PAD-2456: *arrived* is told, about every ``CHECK_SPAN`` bytes, how much of the file (its *pieces* then come
        in order, from its start) the helper of every connection says it has written."""
        import queue

        from .send_arrivals import CHECK_SPAN
        lanes, errors = [], []
        ask, marks, told, tell = object(), [], [0], threading.Lock()
        try:
            for _n in range(RAW_LANES):
                try:
                    lanes.append(_RawLane(self))
                except Exception:  # noqa: BLE001 - one lane still carries it
                    if not lanes:
                        raise
                    break
        except Exception as e:  # noqa: BLE001
            for lane in lanes:
                lane.close()
            raise _RawFailed(str(e)[:160] or type(e).__name__) from e
        qs = [queue.Queue(maxsize=4) for _ in lanes]
        done = [0] * len(lanes)

        def work(i, lane, q):
            try:
                while True:
                    item = q.get()
                    if item is None:
                        break
                    if item is ask:
                        lane.ask()
                        continue
                    off, data = item
                    mv = memoryview(data)
                    for at in range(0, len(data), RAW_FRAME):
                        lane.write(path, off + at, mv[at:at + RAW_FRAME])
                    done[i] += len(data)
                    if arrived is not None:
                        lane.hear()
                        with tell:
                            n = min(ln.written for ln in lanes)
                            if n > told[0]:
                                told[0] = n
                                arrived(marks[n - 1])
                lane.finish()
            except BaseException as e:  # noqa: BLE001 - raised on the Send's own thread
                errors.append(e)
                while q.get() is not None:  # keep taking pieces, so the dealer never waits on a dead lane
                    pass

        threads = [threading.Thread(target=work, args=(i, lane, q), daemon=True, name="pad-send-raw-%d" % i)
                   for i, (lane, q) in enumerate(zip(lanes, qs))]
        for th in threads:
            th.start()
        try:
            for n, piece in enumerate(pieces):
                if errors:
                    break
                qs[n % len(qs)].put(piece)
                end = piece[0] + len(piece[1])
                if arrived is not None and end // CHECK_SPAN > (marks[-1] if marks else 0) // CHECK_SPAN:
                    marks.append(end)
                    for q in qs:
                        q.put(ask)
                if progress is not None:
                    progress(sum(done))
        finally:
            for q in qs:
                q.put(None)
            for th in threads:
                th.join()
            for lane in lanes:
                lane.close()
        if errors:
            e = errors[0]
            raise _RawFailed(str(e)[:160] or type(e).__name__) from e
        if progress is not None:
            progress(sum(done))

    def _raw_try(self, path, pieces, progress=None, arrived=None):
        """True when the raw lanes carried the write; False (and SSH for the rest of the Send) when they couldn't.
        A dropped SSH connection is raised as it is, so the step is done again once connected again."""
        try:
            self._raw_send(path, pieces, progress, arrived)
            if not getattr(self, "_raw_said", False):
                self._raw_said = True
                self.log("Sending the big files over a direct connection.", "info")
            return True
        except _RawFailed as e:
            if not self._alive():
                raise (e.__cause__ or e) from None
            self._raw_off = True
            self.log("The direct connection didn't work (%s); sending over the usual one." % e, "info")
            return False

    def _put(self, path, fileobj, size, callback=None):
        """A whole file: over the raw lanes when it is big (PAD-1465), else over every SSH lane at once when it is
        big enough to gain (PAD-1434)."""
        again = getattr(fileobj, "rewind", None) or (lambda: fileobj.seek(0))
        arrived = getattr(fileobj, "arrived", None)
        if arrived is not None:
            arrived(0)                                  # PAD-2456: from its start, also when a dropped one is sent again
        if size >= RAW_MIN and (hasattr(fileobj, "rewind") or hasattr(fileobj, "seek")) and self._raw_ready():
            with self.sftp.open(path, "wb"):
                pass
            if self._raw_try(path, _pieces(fileobj, size),
                             None if callback is None else (lambda done: callback(done, size)), arrived):
                got = self.sftp.stat(path).st_size
                if got != size:
                    raise SendError("%s arrived %d bytes long, not %d; send again." % (path, got, size))
                return
            if arrived is not None:
                arrived(0)
            again()
        if len(self._lanes) > 1 and size >= SPREAD_MIN:
            self._spread(path, _pieces(fileobj, size), create=True,
                         progress=None if callback is None else (lambda done: callback(done, size)))
            got = self.sftp.stat(path).st_size
            if got != size:
                raise SendError("%s arrived %d bytes long, not %d; send again." % (path, got, size))
        else:
            self.sftp.putfo(fileobj, path, file_size=size, callback=callback, confirm=True)

    def _spread(self, path, pieces, create=False, progress=None):
        """``(offset, bytes)`` pieces of one file, dealt in turn to each lane's connection, all writing at once
        (pipelined, PAD-1433).  A write the machine refuses raises once every lane has stopped."""
        import queue
        if create:
            with self.sftp.open(path, "wb"):
                pass
        lanes = [lane.sftp for lane in self._lanes]
        qs = [queue.Queue(maxsize=3) for _ in lanes]
        done, errors = [0] * len(lanes), []

        def work(i, sftp, q):
            f = None
            try:
                f = sftp.open(path, "r+b")
                f.set_pipelined(True)
                while True:
                    item = q.get()
                    if item is None:
                        break
                    f.seek(item[0])
                    f.write(item[1])
                    done[i] += len(item[1])
                f.close()
                f = None
            except BaseException as e:  # noqa: BLE001 - raised on the Send's own thread
                errors.append(e)
                while q.get() is not None:  # keep taking pieces, so the dealer never waits on a dead lane
                    pass
            finally:
                if f is not None:
                    with contextlib.suppress(Exception):
                        f.close()

        threads = [threading.Thread(target=work, args=(i, s, q), daemon=True, name="pad-send-lane-%d" % i)
                   for i, (s, q) in enumerate(zip(lanes, qs))]
        for th in threads:
            th.start()
        try:
            for n, piece in enumerate(pieces):
                if errors:
                    break
                qs[n % len(qs)].put(piece)
                if progress is not None:
                    progress(sum(done))
        finally:
            for q in qs:
                q.put(None)
            for th in threads:
                th.join()
        if errors:
            e = errors[0]
            if not isinstance(e, SendError) and not self._alive():
                raise e  # PAD-1436: a dropped connection: the step is done again once connected again
            raise e if isinstance(e, SendError) else SendError(
                "The machine stopped taking %s (%s); send again." % (path, str(e)[:120] or type(e).__name__))
        if progress is not None:
            progress(sum(done))

    def sh(self, script, stdin=b"", timeout=600, check=True):
        # the server gives a session a short PATH (/usr/bin:/bin): the card's own tools are in sbin too
        full = "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexport PATH\n" + script
        if getattr(self, "user", "root") != "root":
            # PAD-2157: a login that isn't root keeps PAD's state in its own folders (maker_machines.USER_PATHS)
            from . import maker_machines
            full = maker_machines.user_path(full, self.user)
        if len(full) > SCRIPT_INLINE_MAX:
            # dropbear drops the connection on a command line past ~9000 bytes (MAX_CMD_LEN): a long one (a
            # hundred files' names) goes as a script file in the machine's /run tmpfs
            self._n = getattr(self, "_n", 0) + 1
            name = "/run/pad-send-%d-%d.sh" % (os.getpid(), self._n)
            with self.sftp.open(name, "wb") as f:
                f.write(full.encode("utf-8", "surrogateescape"))
            cmd = "/bin/sh %s; r=$?; rm -f %s; exit $r" % (name, name)
        else:
            cmd = "/bin/sh -c " + _q(full)
        t = self.t
        chan = t.open_session()
        chan.settimeout(timeout)
        chan.exec_command(cmd)
        if stdin:
            chan.sendall(stdin)
        chan.shutdown_write()
        out, err = io.BytesIO(), io.BytesIO()
        until = time.monotonic() + timeout
        while True:
            got = False
            if chan.recv_ready():
                out.write(chan.recv(1 << 16))
                got = True
            if chan.recv_stderr_ready():
                err.write(chan.recv_stderr(1 << 16))
                got = True
            if not got:
                if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                    break
                if not t.is_active():
                    # PAD-1436: the connection dropped under the command: said now, not at its timeout (hours for
                    # a big file's hashes), so the Send connects again and does the step again
                    raise EOFError("Server connection dropped")
                if time.monotonic() > until:
                    chan.close()
                    # PAD-1899: the connection is still up here, so the machine is busy, not gone: said as that
                    raise SendError("The machine took longer than %s over one step, so the Send stopped. Check the "
                                    "machine and Send again." % _span(timeout))
                time.sleep(0.005)
        rc = chan.recv_exit_status()
        chan.close()
        if rc == -1:
            # PAD-1436: no exit status: the session went with the connection (paramiko closes the channel as if
            # the command ended).  Said as the dropped connection it is - never as a step the machine refused, nor
            # as a half answer - once the connection's end is seen (a moment after the channel's)
            for _ in range(30):
                if not t.is_active():
                    raise EOFError("Server connection dropped")
                time.sleep(0.1)
        text = out.getvalue().decode("utf-8", "replace")
        if check and rc != 0:
            raise SendError("The machine refused a step (%s): %s" % (
                script.strip().splitlines()[0][:60], (err.getvalue().decode("utf-8", "replace").strip()
                                                       or text.strip())[:300]))
        return rc, text

    def state(self, paths):
        paths = list(paths)
        if not paths:
            return {}
        # PAD-1899: it hashes every file it is given (a Send's new files: gigabytes, at ~20 MB/s on a Godzilla), so
        # it gets the time the other hashing steps get, not the 10 minutes of a quick command
        # PAD-2784: after the game's own work when it runs beside this
        nice = "renice -n 10 -p $$ >/dev/null 2>&1\n" if getattr(self, "background", False) else ""
        _rc, out = self.sh(nice + STATE_SCRIPT, stdin=("\n".join(paths) + "\n").encode("utf-8", "surrogateescape"),
                           timeout=7200)
        lines = out.splitlines()
        if len(lines) != len(paths):
            raise SendError("The machine's answer about its files didn't add up; try again.")
        res = {}
        for p, line in zip(paths, lines):
            tag, _, rest = line.partition(" ")
            res[p] = {"F": ("file", rest), "L": ("link", rest), "D": ("dir",), "O": ("other",)}.get(tag)
        return res

    def sizes(self, root):
        out, todo = {}, [root]
        while todo:
            d = todo.pop()
            try:
                items = self.sftp.listdir_attr(d)
            except OSError:
                continue
            for a in items:
                p = posixpath.join(d, a.filename)
                if stat.S_ISDIR(a.st_mode):
                    todo.append(p)
                elif stat.S_ISREG(a.st_mode):
                    out[p] = a.st_size
        return out

    def read_ranges(self, path, ranges):
        with self.sftp.open(path, "rb") as f:
            return [bytes(b) for b in f.readv([(off, n) for off, n in ranges])]

    def free(self, mount):
        _rc, out = self.sh("df -k %s | tail -n 1" % _q(mount))
        toks = out.split()
        try:
            return int(toks[-3]) * 1024
        except (IndexError, ValueError):
            raise SendError("Couldn't read how much room the machine has on %s." % mount) from None

    def free_for_root(self, mount):
        _rc, out = self.sh("df -k %s | tail -n 1" % _q(mount))
        toks = out.split()
        try:
            return (int(toks[-5]) - int(toks[-4])) * 1024
        except (IndexError, ValueError):
            raise SendError("Couldn't read how much room the machine has on %s." % mount) from None

    def remount(self, mount, rw):
        if rw:
            self.sh("mount -o remount,rw %s" % _q(mount))
            return True
        rc, _ = self.sh("i=0; while [ $i -lt 15 ]; do mount -o remount,ro %s && exit 0; sleep 1; i=$((i+1)); "
                        "done; exit 1" % _q(mount), check=False)
        return rc == 0

    def mkdir(self, path, mode, uid, gid):
        self.sh("mkdir -p %s && chown %d:%d %s && chmod %o %s" % (_q(path), uid, gid, _q(path), mode, _q(path)))

    def upload(self, path, fileobj, size, mode, uid, gid, callback=None):
        self._put(path, fileobj, size, callback)
        self.sftp.chown(path, uid, gid)
        self.sftp.chmod(path, mode)

    def commit(self, renames, links, deletes):
        lines = ["set -e"]
        for tmp, final in renames:
            # PAD-1436: done again after a dropped connection: a copy already renamed into place is not missed
            lines.append("{ [ ! -e %s ] && [ -e %s ]; } || mv -f %s %s" % (_q(tmp), _q(final), _q(tmp), _q(final)))
        for path, target, uid, gid in links:
            tmp = posixpath.join(posixpath.dirname(path), "." + posixpath.basename(path) + TMP_TAG)
            # mv -T where it exists: a plain mv onto a link to a folder would move the new link INTO it
            lines.append("rm -f %s; ln -s %s %s; chown -h %d:%d %s 2>/dev/null || true; "
                         "mv -fT %s %s 2>/dev/null || { rm -f %s; mv -f %s %s; }"
                         % (_q(tmp), _q(target), _q(tmp), uid, gid, _q(tmp), _q(tmp), _q(path), _q(path),
                            _q(tmp), _q(path)))
        for path, is_dir in deletes:
            lines.append(("rmdir %s 2>/dev/null || true" if is_dir else "rm -f %s") % _q(path))
        if len(lines) > 1:
            self.sh("\n".join(lines))

    def game_pids(self):
        _rc, out = self.sh(PIDS_FN + 'echo "PAD_PIDS $(pids_of $PAD_GAMES)"', check=False, timeout=30)
        for line in out.splitlines():
            if line.startswith("PAD_PIDS"):
                return {int(x) for x in line.split()[1:] if x.isdigit()}
        return None

    def keep_open_copies(self, pairs):
        if not pairs:
            return []
        _rc, text = self.sh(OPEN_FN + "\n".join("if is_open %s; then ln -f %s %s; echo 'OPEN %d'; fi"
                                                 % (_q(a), _q(a), _q(b), i) for i, (a, b) in enumerate(pairs)) +
                            "\ntrue", check=False, timeout=120)
        return [pairs[int(x[5:])][0] for x in text.splitlines() if x.startswith("OPEN ") and x[5:].isdigit()]

    def drop_kept(self, paths):
        if paths:
            self.sh(OPEN_FN + "\n".join("is_open %s || rm -f %s" % (_q(p), _q(p)) for p in paths) + "\ntrue",
                    check=False, timeout=120)

    def hardlink(self, pairs):
        pairs = list(pairs)
        for i in range(0, len(pairs), 100):
            lines = ["set -e"]
            for src, path in pairs[i:i + 100]:
                tmp = posixpath.join(posixpath.dirname(path), "." + posixpath.basename(path) + TMP_TAG)
                # beside the name and renamed over it: the name is always the old file or the new one.  Done again
                # after a dropped connection it makes the same link.  The last rm: renaming one name of a file
                # over another name of that same file does nothing and leaves both
                lines.append("rm -f %s; ln %s %s; mv -f %s %s; rm -f %s"
                             % (_q(tmp), _q(src), _q(tmp), _q(tmp), _q(path), _q(tmp)))
            self.sh("\n".join(lines), timeout=600)

    def write_ranges(self, path, ranges):
        big = sum(len(d) for _o, d in ranges)
        if big >= RAW_MIN and self._raw_ready() and self._raw_try(path, ranges):
            return
        if len(self._lanes) > 1 and big >= SPREAD_MIN:
            self._spread(path, ranges)
            return
        with self.sftp.open(path, "r+b") as f:
            # PAD-1433: pipelined, as putfo is: each 32 KB packet no longer waits for the last one's answer (+25%
            # measured over a machine's Wi-Fi).  A write the machine refuses still raises, at the close
            f.set_pipelined(True)
            for off, data in ranges:
                f.seek(off)
                f.write(data)
            f.flush()

    def remove(self, paths):
        if paths:
            self.sh("rm -f " + " ".join(_q(p) for p in paths), check=False)

    def sync(self):
        self.sh("sync")

    def _restart_why(self, what):
        """PAD-1788: a line for the card's crash records, left just before a restart: the game's next start reads
        it and says it was restarted by Send to machine or from PAD, not stopped from outside. Nothing on a
        card without PAD's flight recorder (no /dump/pad_crashes). Set ``restart_why = "app"`` before a restart
        from the Network tab; anything else is Send's."""
        why = getattr(self, "restart_why", None) or "send"
        self.restart_why = None
        return ('[ -d /dump/pad_crashes ] && echo "%s%s $(date +%%s)" > /dump/pad_crashes/restart.why 2>/dev/null\n'
                % (what, why if why in ("send", "app") else "send"))

    def restart_game(self):
        _rc, out = self.sh(self._restart_why("") + RESTART_SCRIPT, timeout=120)
        return out.strip().splitlines()[-1] if out.strip() else ""

    def read_ledger(self):
        try:
            with self.sftp.open(LEDGER, "rb") as f:
                data = json.loads(f.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def write_ledger(self, data):
        self.sh("mkdir -p %s" % _q(posixpath.dirname(LEDGER)))
        tmp = LEDGER + ".tmp"
        with self.sftp.open(tmp, "wb") as f:
            f.write(json.dumps(data, indent=1, sort_keys=True).encode("utf-8"))
        self.sh("mv -f %s %s && sync" % (_q(tmp), _q(LEDGER)))

    def describe(self):
        _rc, out = self.sh(DESCRIBE_SCRIPT, check=False)
        return out


    # ---- the full Send's needs
    def layout(self):
        """``{partition number: (start sector, sectors)}`` of the machine's own card (mmcblk0)."""
        _rc, out = self.sh("for d in /sys/block/mmcblk0/mmcblk0p*; do [ -e \"$d/start\" ] && "
                           "echo \"${d##*mmcblk0p} $(cat $d/start) $(cat $d/size)\"; done", check=False)
        res = {}
        for line in out.splitlines():
            try:
                n, a, b = line.split()
                res[int(n)] = (int(a), int(b))
            except ValueError:
                continue
        if not res:
            raise SendError("Couldn't read the machine's card layout.")
        return res

    def mounts(self):
        _rc, out = self.sh("cat /proc/mounts")
        return [tuple(line.split()[:2]) for line in out.splitlines() if len(line.split()) >= 2]

    def walk(self, root, skip=()):
        """``{path: (kind, size, mtime, mode, uid, gid, link target)}`` under *root*, not crossing into *skip*."""
        out, todo = {}, [root]
        skip = set(skip)
        while todo:
            d = todo.pop()
            try:
                items = self.sftp.listdir_attr(d)
            except OSError:
                continue
            for a in items:
                if a.filename in (".", "..") or (d == root and a.filename == "lost+found"):
                    continue
                p = posixpath.join(d, a.filename)
                m = a.st_mode or 0
                kind = ("dir" if stat.S_ISDIR(m) else "file" if stat.S_ISREG(m)
                        else "symlink" if stat.S_ISLNK(m) else "other")
                target = self.sftp.readlink(p) if kind == "symlink" else None
                out[p] = (kind, a.st_size, a.st_mtime, stat.S_IMODE(m), a.st_uid, a.st_gid, target)
                if kind == "dir" and p not in skip:
                    todo.append(p)
        return out

    def mount_part(self, num, path):
        # read-only: compared first; made writable only when the Send changes it (PAD-1427)
        # PAD-1436: done again after a dropped connection, so a partition it already mounted is left as it is
        self.sh("mkdir -p %s && { awk -v p=%s '$2 == p {f = 1} END {exit !f}' /proc/mounts || "
                "mount -t ext4 -o ro /dev/mmcblk0p%d %s; }" % (_q(path), _q(path), int(num), _q(path)))

    def mount_dev(self, dev, path):
        # a file system mounted twice is read-only in both places or in neither, so the second try asks for the other
        q = {"d": _q(dev), "p": _q(path)}
        rc, _ = self.sh("mkdir -p %(p)s && { awk -v p=%(p)s '$2 == p {f = 1} END {exit !f}' /proc/mounts || "
                        "mount -t ext4 %(d)s %(p)s 2>/dev/null || mount -t ext4 -o ro %(d)s %(p)s; }" % q, check=False)
        return rc == 0

    def umount_part(self, path):
        self.sh("sync; umount %s && rmdir %s" % (_q(path), _q(path)), check=False)

    def raw_sha1(self, num):
        _rc, out = self.sh("sha1sum /dev/mmcblk0p%d | cut -d' ' -f1" % int(num))
        return out.strip()

    def raw_write(self, num, fileobj, size, sha1):
        """The whole partition, from a copy on /data checked first: a cut-off upload never reaches the card."""
        tmp = posixpath.join(posixpath.dirname(LEDGER), "p%d.img" % int(num))
        self.sh("mkdir -p %s" % _q(posixpath.dirname(tmp)))
        try:
            self._put(tmp, fileobj, size)
            if self.state([tmp]).get(tmp) != ("file", sha1):
                raise SendError("The boot partition didn't arrive whole on the machine; nothing was written.")
            dev = "/dev/mmcblk0p%d" % int(num)
            self.sh("dd if=%s of=%s bs=1048576 2>/dev/null && sync" % (_q(tmp), dev))
            if self.raw_sha1(num) != sha1:
                raise SendError("The boot partition didn't read back as written. Don't switch the machine off: "
                                "send again.")
        finally:
            self.sh("rm -f %s" % _q(tmp), check=False)

    def set_mtime(self, path, mtime):
        with contextlib.suppress(OSError):
            self.sftp.utime(path, (int(mtime), int(mtime)))

    def block_hashes(self, path):
        script = BLOCKS_SCRIPT.replace("@F@", _q(path)).replace("@BS@", str(DELTA_BLOCK))
        _rc, out = self.sh(script, timeout=7200)
        lines = out.split("\n")
        try:
            size = int(lines[0].strip())
        except (IndexError, ValueError):
            raise SendError("Couldn't read %s on the machine." % path) from None
        return size, [ln.split()[0] for ln in lines[1:] if ln.strip()]

    def file_sha1s(self, paths):
        """One sha1sum for many files (a command per file costs more than the hashing on the card)."""
        out = {}
        paths = list(paths)
        # PAD-2330: beside a Send, after it (a card without nice reads them all the same)
        tool = "n=; nice true 2>/dev/null && n=nice; $n sha1sum " if getattr(self, "background", False) else "sha1sum "
        for i in range(0, len(paths), 200):
            chunk = paths[i:i + 200]
            _rc, text = self.sh(tool + " ".join(_q(p) for p in chunk) + " 2>/dev/null; true", check=False,
                                timeout=7200)
            for line in text.splitlines():
                esc = line.startswith("\\")     # a name with a backslash or newline comes back escaped
                if esc:
                    line = line[1:]
                digest, _, p = line.partition("  ")
                if esc:
                    p = p.replace("\\n", "\n").replace("\\\\", "\\")
                out[p] = ("file", digest)
        return out

    def file_sizes(self, paths):
        out = {}
        for p in paths:
            try:
                a = self.sftp.stat(p)
            except OSError:
                continue
            if stat.S_ISREG(a.st_mode or 0):
                out[p] = a.st_size
        return out

    def link_counts(self, paths):
        out, asked = {}, set(paths)
        paths = sorted(asked)
        for i in range(0, len(paths), 200):
            chunk = paths[i:i + 200]
            _rc, text = self.sh("stat -c '%%f %%h %%n' -- %s 2>/dev/null; true" % " ".join(_q(p) for p in chunk),
                                check=False, timeout=600)
            for line in text.splitlines():
                parts = line.split(" ", 2)
                if len(parts) != 3 or parts[2] not in asked:
                    continue
                try:
                    mode, names = int(parts[0], 16), int(parts[1])
                except ValueError:
                    continue
                if stat.S_ISREG(mode):
                    out[parts[2]] = names
        if paths and not out:
            # PAD-2380: a Spike 3 card has no stat: "-rw-r--r-- 1 root root 512 Jan 1 00:00 /games/a"
            for i in range(0, len(paths), 200):
                _rc, text = self.sh("ls -ld -- %s 2>/dev/null; true" % " ".join(_q(p) for p in paths[i:i + 200]),
                                    check=False, timeout=600)
                for line in text.splitlines():
                    parts, at = line.split(None, 2), line.find(" /")
                    if line.startswith("-") and len(parts) == 3 and parts[1].isdigit() and line[at + 1:] in asked:
                        out[line[at + 1:]] = int(parts[1])
        return out

    def file_ids(self, paths):
        paths = list(paths)
        now, out, asked = None, {}, set(paths)
        if not paths:
            return None
        for i in range(0, len(paths), 200):
            chunk = paths[i:i + 200]
            _rc, text = self.sh(IDS_SCRIPT.replace("@PATHS@", " ".join(_q(p) for p in chunk)), check=False,
                                timeout=600)
            lines = text.splitlines()
            try:
                clock = int(lines[0])
            except (IndexError, ValueError):
                return None
            now = clock if now is None else min(now, clock)
            for line in lines[1:]:
                parts = line.split(" ", 5)
                if len(parts) != 6 or parts[5] not in asked:
                    continue
                try:
                    mode, size, mtime, ino, ctime = (int(parts[0], 16),) + tuple(int(x) for x in parts[1:5])
                except ValueError:
                    continue
                if stat.S_ISREG(mode):
                    out[parts[5]] = (size, mtime, ino, ctime)
        if not out:
            # a card whose busybox has no stat says nothing about any file: told apart from files that aren't there
            _rc, probe = self.sh("stat -c %s / 2>/dev/null", check=False)
            if not probe.strip():
                return None
        return now, out

    def check_lane(self):
        lane = _connect_lane(self.host, self.port, self.identity)
        lane.background = True
        lane._n = 1000000                               # its script files aren't named as this connection's are

        def gone(why=None):
            raise SendError("The second connection to the machine dropped.")
        lane.reconnect = gone                           # it holds no game: what is left is read over this one
        return lane

    def boot_info(self):
        _rc, text = self.sh(BOOT_SCRIPT, check=False)
        lines = text.splitlines()
        try:
            boot, btime, now = lines[0].strip(), int(lines[1]), int(lines[2])
        except (IndexError, ValueError):
            return None
        mounts = {}
        for line in lines[3:]:
            parts = line.split()
            if len(parts) == 3:
                mounts[parts[0]] = parts[1] + " " + parts[2]    # the last of a mount point's lines is the one seen
        if not boot or set(mounts) != {ROOT, GAMES}:
            return None
        return {"boot": boot, "btime": btime, "now": now, "mounts": mounts}

    def _read_json(self, path):
        try:
            with self.sftp.open(path, "rb") as f:
                data = json.loads(f.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def card_record(self):
        build = self._read_json(CARD_BUILD)
        if build is None:
            return None
        got = self.file_ids([CARD_BUILD])
        ids = got[1].get(CARD_BUILD) if got else None
        return card_record_from(build, self._read_json(CARD_TREES), ids and (ids[1], ids[3]))

    def card_built(self):
        rec = self.card_record()
        return rec.built if rec else None

    def read_hash_cache(self):
        try:
            with self.sftp.open(HASH_CACHE, "rb") as f:
                data = json.loads(f.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def write_hash_cache(self, data):
        self.sh("mkdir -p %s" % _q(posixpath.dirname(HASH_CACHE)))
        tmp = HASH_CACHE + ".tmp"
        with self.sftp.open(tmp, "wb") as f:
            f.write(json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        self.sh("mv -f %s %s && sync" % (_q(tmp), _q(HASH_CACHE)))

    def truncate(self, path, size):
        self.sftp.truncate(path, size)

    def set_attrs(self, path, mode, uid, gid):
        self.sftp.chown(path, uid, gid)
        self.sftp.chmod(path, mode)

    def copy(self, src, dst):
        self.sh("rm -f %s && cp -p %s %s" % (_q(dst), _q(src), _q(dst)), timeout=7200)

    def pieces_ready(self):
        if getattr(self, "_pieces", None) is None:
            self._pieces = self._put_pieces_helper() or ""
        return bool(self._pieces)

    def _put_pieces_helper(self):
        """PAD-1435: the helper for this machine's processor, into its /run tmpfs for this Send (gone at close or
        the next boot); None when there isn't one for it or it doesn't run there."""
        try:
            _rc, arch = self.sh("uname -m", check=False, timeout=30)
            sub = PIECES_ARCH.get(arch.strip())
            if sub is None:
                return None
            data = (PIECES_DIR / sub / "padpieces").read_bytes()
            if hashlib.sha256(data).hexdigest() != PIECES_SHA256[sub]:
                return None
            for d in ("/run", "/tmp"):
                name = "%s/pad-pieces-%d" % (d, os.getpid())
                try:
                    with self.sftp.open(name, "wb") as f:
                        f.write(data)
                    self.sftp.chmod(name, 0o755)
                except OSError:
                    continue
                rc, out = self.sh("%s version" % name, check=False, timeout=30)
                if rc == 0 and out.strip() == PIECES_VERSION:
                    return name
                self.sh("rm -f %s" % name, check=False, timeout=30)
        except (OSError, SendError):
            pass
        return None

    def piece_hashes(self, paths):
        from .send_pieces import PIECE
        stdin = "".join(p + "\n" for p in paths).encode("utf-8", "surrogateescape")
        _rc, out = self.sh("%s hash %d" % (self._pieces, PIECE), stdin=stdin, timeout=7200)
        res, cur = {}, None
        for ln in out.split("\n"):
            if ln.startswith("= "):
                size, _, path = ln[2:].partition(" ")
                cur = res[path] = (int(size), [])
            elif ln.startswith("! "):
                res.pop(ln[2:], None)
                cur = None
            elif len(ln) == 40 and cur is not None:
                cur[1].append(ln)
        return res

    def check_ranges(self, ranges, helper=None):
        from .send_pieces import PIECE
        if helper is None and not self.pieces_ready():
            return None
        nice = "n=; nice true 2>/dev/null && n=nice; $n " if getattr(self, "background", False) else ""
        stdin = "".join("%d\t%d\t%s\n" % r for r in ranges).encode("utf-8", "surrogateescape")
        _rc, out = self.sh("%s%s check %d" % (nice, helper or self._pieces, PIECE), stdin=stdin, check=False,
                           timeout=7200)
        res, cur = {}, None
        for ln in out.split("\n"):
            if ln.startswith("= "):
                size, off, path = ln[2:].split(" ", 2)
                cur = ((path, int(off)), int(size), [])
            elif len(ln) == 40 and cur is not None:
                cur[2].append(ln)
            else:
                if ln == "." and cur is not None:       # all of this part was read
                    res[cur[0]] = (cur[1], bytes.fromhex("".join(cur[2])))
                cur = None
        return res

    def copy_pieces(self, copies):
        stdin = "".join("%s\t%d\t%s\t%d\t%d\n" % c for c in copies).encode("utf-8", "surrogateescape")
        _rc, out = self.sh("%s copy" % self._pieces, stdin=stdin, timeout=7200)
        last = (out.strip().splitlines() or [""])[-1]
        if not last.startswith("ok "):
            raise SendError("The machine didn't finish copying the pieces it already has; send again.")
        return int(last[3:])

    def in_use(self):
        _rc, out = self.sh(IN_USE_SCRIPT, check=False, timeout=120)
        return held_paths(out)

    def stop_game(self):
        """For an update: nothing starts the game again on half the files.  PAD-1427: its loop is held, not
        killed, so the game can come back if the Send stops before anything changed, and the machine's screen
        says what is happening."""
        self.pause_game()

    def reboot(self):
        self._screen_finish(screen_text("UPDATE DONE", "RESTARTING", "THE MACHINE"))
        self.sh(self._restart_why("reboot-") + "sync; (sleep 2; reboot) </dev/null >/dev/null 2>&1 &",
                check=False, timeout=30)

    # ---- PAD-1427: the machine's screen while a Send changes it
    def _fns(self, script):
        script = script.replace("@W@", SCREEN_DIR)
        if getattr(self, "user", "root") != "root":
            # PAD-2157: the screen scripts go up as files, where sh()'s swap of root's folders doesn't reach
            from . import maker_machines
            script = maker_machines.user_path(script, self.user)
        return script

    def game_held(self):
        return bool(getattr(self, "_paused", False))

    def pause_game(self):
        if getattr(self, "_paused", False):
            return
        self.sh("mkdir -p %s" % SCREEN_DIR, check=False)
        watch = (SCREEN_WATCH.replace("@LOST@", str(SCREEN_LOST))
                 .replace("@LOST_SAFE@", _q(screen_text("CONNECTION LOST", "NOTHING CHANGED", "RESTARTING GAME")))
                 .replace("@LOST_CHANGED@", _q(screen_text("CONNECTION LOST", "SEND AGAIN", "FROM PAD"))))
        for name, text in (("fns", SCREEN_FNS), ("watch", watch)):
            with self.sftp.open(SCREEN_DIR + "/" + name, "wb") as f:
                f.write(self._fns(text).encode("utf-8"))
        self._screen = {"pct": 0, "what": "STARTING", "tick": 0, "last": 0.0, "done": 0, "total": 0,
                        "pace": SendPace(), "t0": time.monotonic(), "link": self._read_link()}
        self.sh(self._fns(PAUSE_SCRIPT).replace("@TEXT@", _q(self._screen_line())), check=False, timeout=60)
        self._paused = True
        self._beat_stop = threading.Event()
        self._beat = threading.Thread(target=self._heartbeat, daemon=True, name="pad-send-screen")
        self._beat.start()

    def _read_link(self, beat=False):
        """PAD-1738: the link this Send runs over (:data:`LINK_PROBE`; the current connection, never a scan).
        *beat*: asked by the heartbeat, so it tells the watchdog PAD is there too (PAD-2006: on a busy machine a
        slow probe plus a slow beat came near the watchdog's limit)."""
        try:
            _rc, out = self.sh(("date +%%s > %s/alive 2>/dev/null\n" % SCREEN_DIR if beat else "") + LINK_PROBE,
                               check=False, timeout=20)
        except Exception:
            return {}
        return parse_link(out)

    def _screen_line(self):
        return send_screen(self._screen)

    def _heartbeat(self):
        """Every few seconds: tell the machine PAD is still there, and redraw its screen (the moving mark)."""
        # PAD-2006: this beat's own stop: a hold taken again (a reconnect, a game the watchdog gave back) starts a
        # new beat with a new stop, and this one must end rather than wait on that one's
        stop = self._beat_stop
        while not stop.wait(2.5):
            self._screen["tick"] += 1
            if self._screen["tick"] % 12 == 0:
                # PAD-1738: every half minute the link again (the machine can move between 2.4 and 5 GHz)
                with contextlib.suppress(Exception):
                    self._screen["link"] = self._read_link(beat=True)
            with contextlib.suppress(Exception):
                self.sh(self._fns(HEARTBEAT_SCRIPT) + _q(self._screen_line()), check=False, timeout=20)

    def _screen_finish(self, text):
        """The Send's last word on the machine's screen; the heartbeat and the watchdog stop."""
        if not getattr(self, "_paused", False):
            return
        self._beat_stop.set()
        self._beat.join(25)
        self.sh(self._fns(". @W@/fns\ntouch $W/done\npad_say ") + _q(text), check=False, timeout=30)

    def screen_progress(self, done, total, what=""):
        if not getattr(self, "_paused", False):
            return
        self._screen["pct"] = max(0, min(100, int(done * 100 / total))) if total else 0
        self._screen["what"] = {"Uploading": "RECEIVING", "Updating": "UPDATING", "Comparing": "CHECKING",
                                "Checking": "CHECKING", "Finishing": "FINISHING"}.get((what or "").split(" ")[0], "WORKING")
        self._screen["done"], self._screen["total"] = done, total
        if "pace" in self._screen:
            self._screen["pace"].add(done, total, self._screen["what"])

    def screen_changing(self):
        if not getattr(self, "_paused", False):
            return
        _rc, out = self.sh(self._fns(CHANGING_SCRIPT), check=False)
        if "PAD_SEND_GIVEN_BACK" not in out:
            return
        # PAD-2006: the machine was too busy to hear PAD for SCREEN_LOST seconds (40 minutes hashing a big Send's
        # files on its card), so its watchdog took PAD for gone and, nothing having changed yet, gave the game back.
        # The Send carried on as if it still held the game, and changed files under the running game ("text file
        # busy" on its program).  Held again here, before the first change, as a reconnect does
        self.log("The machine was too busy to answer for a while, so it restarted the game. Stopping the game "
                 "again before anything changes.", "warning")
        self._beat_stop.set()
        self._paused = False
        self.pause_game()
        _rc, out = self.sh(self._fns(CHANGING_SCRIPT), check=False)
        if "PAD_SEND_CHANGING" not in out:
            raise SendError("The machine's game couldn't be stopped for the Send. Nothing was changed; send again.")

    def resume_game(self, text=None):
        if not getattr(self, "_paused", False):
            return self.restart_game()
        self._screen_finish(text or screen_text("UPDATE DONE", "RESTARTING GAME"))
        time.sleep(2)
        _rc, out = self.sh(self._restart_why("") + self._fns(". @W@/fns\npad_resume"), check=False, timeout=90)
        self._paused = False
        return out.strip().splitlines()[-1] if out.strip() else "PAD_SEND_NOT_BACK"

    def screen_stopped(self, changed):
        if not getattr(self, "_paused", False):
            return
        if changed:
            self._screen_finish(screen_text("SEND STOPPED", "SEND AGAIN", "FROM PAD"))
            self._paused = False
            return
        self._screen_finish(screen_text("SEND STOPPED", "NOTHING CHANGED", "RESTARTING GAME"))
        time.sleep(2)
        self.sh(self._fns(". @W@/fns\npad_resume"), check=False, timeout=90)
        self._paused = False


# PAD-1436: the steps a dropped connection is reconnected under and done again (each comes to the same end twice)
for _name in ("state", "sizes", "read_ranges", "free", "remount", "mkdir", "upload", "commit", "write_ranges", "remove",
              "sync", "read_ledger", "write_ledger", "layout", "mounts", "walk", "mount_part", "umount_part",
              "raw_sha1", "raw_write", "set_mtime", "block_hashes", "file_sha1s", "truncate", "set_attrs", "copy",
              "in_use", "describe", "file_ids", "boot_info", "read_hash_cache", "write_hash_cache",
              # PAD-1435: a batch of copies is cut where a copy would overwrite a piece the batch read (piece_puts),
              # so done again it reads what it read the first time
              "piece_hashes", "copy_pieces", "check_ranges"):
    setattr(SshMachine, _name, _again(getattr(SshMachine, _name)))
del _name

def connect(address, log=None, look=True):
    """An :class:`SshMachine` for ``host`` or ``host:port``.  *look* False never searches the network for a
    machine that does not answer (a quiet question asked without the user pressing anything).

    PAD-1427: when nothing answers there and it is the machine this computer remembers (a scan found it, so its
    identity is known), the home network is looked over for that same machine at another address (the router
    hands out addresses afresh), and it is remembered there."""
    host, port = parse_address(address)
    try:
        return SshMachine(host, port)
    except Unreachable:
        if not look:
            raise
        from . import machine_scan, pad_ssh_key
        rec = next((m for m in pad_ssh_key.machines() if m["host_key"] and _same_address(m["address"], host, port)),
                   None)
        if rec is None:
            raise
        if log is not None:
            log("The machine didn't answer at %s: looking for it on your network..." % host, "info")
        moved = machine_scan.find_moved(rec["host_key"], port)
        if not moved:
            raise
        pad_ssh_key.remember_host(moved, port, *rec["host_key"])
        new = machine_scan.address_of({"address": moved}, port)
        # the same machine at its new address: still the one used if it was
        pad_ssh_key.remember_machine(new, rec["host_key"], rec["game"], make_current=False)
        if log is not None:
            log("Found it at %s." % moved, "info")
        return SshMachine(moved, port)


def _same_address(address, host, port):
    try:
        return parse_address(address) == (host, port)
    except SendError:
        return False


def parse_address(address):
    a = (address or "").strip()
    if not a:
        raise SendError("Enter the machine's network address (Network tab) first.")
    host, port = a, 22
    if a.count(":") == 1:
        host, _, p = a.partition(":")
        try:
            port = int(p)
        except ValueError:
            raise SendError("%s is not a network address." % a) from None
    if a.startswith("[") and "]" in a:
        host, _, rest = a[1:].partition("]")
        if rest.startswith(":"):
            port = int(rest[1:])
    return host.strip(), port


# ===================================================================== the Send
def _span(seconds):
    """*seconds* as a person says it: "10 minutes", "2 hours"."""
    if seconds >= 3600 and seconds % 3600 == 0:
        n, unit = seconds // 3600, "hour"
    elif seconds >= 60:
        n, unit = round(seconds / 60), "minute"
    else:
        n, unit = int(seconds), "second"
    return "%d %s%s" % (n, unit, "" if n == 1 else "s")


def _human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024.0


class HashCache:
    """PAD-1444 (David: "Network ssh compare is too slow. Can we cache this somehow?"): the sha1s the machine worked
    out on earlier Sends, kept on the machine (:data:`HASH_CACHE`), so a compare reads only the files that changed
    since and not the gigabytes that didn't.

    A file's sha1 is taken from the record only while the file is provably the one that was hashed:

    * its size, mtime, inode and ctime are what they were.  ctime is the kernel's: any write, rename, chmod or
      touch moves it and nothing can set it back, so whatever changes a file through the running machine (a Send,
      an older PAD, Stern's updater, a shell) takes it out of the record.  One changed in the second it was looked
      at isn't recorded (ctime counts whole seconds);
    * a game partition's file: the record is of THIS boot of the machine, or of the boot before when PAD
      restarted it and it came up within :data:`HASH_CACHE_REBOOT` seconds.  A card dumped, patched on a computer
      and written back keeps every inode's size, times and number (PAD's own builds patch audio and scenes in
      place like that), so a record that crossed a power cycle could vouch for bytes that are no longer there:
      those are set aside;
    * PAD-1754 (David: "remote access updates need to be as quick as possible"): what crosses a power cycle is a
      Spike 2 system partition's files (*keep_root*) and a shared store's (:func:`is_store_blob`).  Nothing
      writes either in place off the machine: a build copies the original system partition whole and puts its
      own files there as new ones (debugfs ``rm`` + ``write``: a new ctime, often a new inode), and a store file
      is named for its bytes (mkmulticard writes a new one under a new name).  Their record holds while the
      machine is off;
    * / and /games are the same partitions (and folders of them) they were: a multi-boot card's other image isn't
      taken for the one hashed.

    Only files of / and /games are recorded: a multi-boot card's other images, which a Send mounts itself, may
    have been written whole as a partition.  Anything wrong with the record (a card without ``stat``, a record
    that doesn't read) just leaves it off: the compare hashes everything, as it always did.

    PAD-2330: beside it, what this computer sent the machine last (*sent*, ``machine_sends.MachineRecord``).  A game
    file this record can't vouch for, but which is as that Send left it by its size, times and inode, is *expected*
    to hold what was sent: the Send acts on that at once, and reads the file on the machine before it ends
    (:meth:`unread`, :class:`_Unread`, :meth:`confirm`)."""

    def __init__(self, machine, log=None, keep_root=False):
        self.machine = machine
        self.keep_root = keep_root
        self.files = {}
        self.on = self.dirty = False
        self.hits = self.hit_bytes = 0
        self.info = None
        self.sent, self.expected = None, {}
        try:
            info = machine.boot_info()
            if info is None:
                return
            data = machine.read_hash_cache()
        except (SendError, OSError, ValueError):
            return
        self.info, self.on = info, True
        from . import machine_sends
        identity = getattr(machine, "identity", None)
        if identity and not machine_sends.full_compare():
            self.sent = machine_sends.MachineRecord(identity, info["mounts"])
        if not isinstance(data, dict) or data.get("v") != 1:
            self.dirty = data is not None
            return
        same_boot = data.get("boot") == info["boot"]
        try:
            restarted = (bool(data.get("rebooting"))
                         and 0 <= info["btime"] - int(data.get("written")) <= HASH_CACHE_REBOOT)
        except (TypeError, ValueError):
            restarted = False
        if data.get("mounts") != info["mounts"]:
            self.dirty = True                   # set aside: the next save starts it again
            if log:
                log("The machine's record of the files it hashed before is of other partitions; every file is "
                    "compared again.", "info")
            return
        powered = not (same_boot or restarted)
        dropped = 0
        for path, e in (data.get("files") or {}).items():
            if (isinstance(e, list) and len(e) == 5 and all(isinstance(x, int) for x in e[:4])
                    and isinstance(e[4], str)):
                if powered and not self._lasting(path):
                    dropped += 1
                    continue
                self.files[path] = e
        self.dirty = not same_boot              # taken over by this boot: said so on the next save
        if powered and log:
            if self.sent is not None and self.sent.files:
                log("The machine has been switched off since the last Send. This computer remembers what it sent, so "
                    "it needn't read the game files first.", "info")
            elif self.files:
                log("The machine has been switched off since its record of the files it hashed before: its game "
                    "partition's files are compared again, its %s files (%d) only where they changed."
                    % ("system and shared-store" if self.keep_root else "shared-store", len(self.files)), "info")
            elif dropped:
                log("The machine's record of the files it hashed before is from before it was last switched off; "
                    "every file is compared again.", "info")

    @staticmethod
    def _recordable(path):
        # PAD-1754: a store's files on the partitions a Send mounts itself too: each is named for its bytes, so a
        # partition written whole since can't put other bytes under a recorded name
        return is_store_blob(path) or (_mount_of(path) in (ROOT, GAMES) and not path.startswith(TEMP_MOUNT + "/"))

    def _lasting(self, path):
        """PAD-1754: a record of *path* that holds across a power cycle (see the class)."""
        # PAD-2330: nor is a game partition mounted elsewhere (a multi-boot card running its other image) a system one
        return is_store_blob(path) or (self.keep_root and _mount_of(path) == ROOT
                                       and not path.startswith(tuple(m + "/" for m in (TEMP_MOUNT,) + MULTI_MOUNTS)))

    def _ids(self, paths):
        try:
            return self.machine.file_ids(paths)
        except (SendError, OSError, ValueError):
            return None

    def hashes(self, paths, hasher, expect=False):
        """*hasher(paths)* (``machine.file_sha1s`` or ``machine.state``), asking the machine only about the files
        not in the record unchanged.  *expect* (PAD-2330): nor about those that are as the last Send left them; the
        caller sees to it that they are read before the Send ends."""
        paths = list(paths)
        want = [p for p in paths if self._recordable(p)] if self.on else []
        got = self._ids(want) if want else None
        if got is None:
            return hasher(paths)
        now, ids = got
        out, rest = {}, []
        for p in paths:
            key, e = ids.get(p), self.files.get(p)
            if key is not None and e is not None and tuple(e[:4]) == key:
                out[p] = ("file", e[4])
                self.hits += 1
                self.hit_bytes += key[0]
                continue
            was = self.sent.get(p, key) if expect and self.sent is not None and _mount_of(p) == GAMES else None
            if was is not None:
                out[p] = ("file", was[0])
                self.expected[p] = (key, was[0])
            else:
                rest.append(p)
        if rest:
            res = hasher(rest)
            out.update(res)
            for p in rest:
                self._note(p, ids.get(p), res.get(p), now)
        return out

    def unread(self, but=()):
        """PAD-2330: ``{path: size}`` of the files taken to be as last sent and not read yet, *but* those written
        anew (checked as they are written)."""
        return {p: key[0] for p, (key, _d) in self.expected.items() if p not in but}

    def confirm(self, paths, got):
        """PAD-2330: *got* (``file_sha1s``) of the expected *paths*, read now.  Returns those that aren't what was
        sent: changed with the card out of the machine."""
        wrong = []
        for p in paths:
            key, digest = self.expected.pop(p)
            real = got.get(p)
            if real is not None and real[0] == "file":
                self.files[p] = list(key) + [real[1]]
                self.dirty = True
            if real != ("file", digest):
                self.sent.drop(p)
                wrong.append(p)
        return wrong

    def known(self, paths):
        """PAD-2330: ``{path: (size, [sha1 per 64 KB piece])}`` of the files that are as the last Send left them."""
        from .send_pieces import hexes
        paths = [p for p in paths if self.sent is not None and p in self.sent.files]
        got = self._ids(paths) if paths else None
        out = {}
        for p, key in (got[1] if got else {}).items():
            was = self.sent.get(p, key)
            if was is not None:
                out[p] = (key[0], hexes(was[1]))
        return out

    def remember_sent(self, tree, paths=None):
        """PAD-2330: what the machine's game files are now, for this computer's next Send to it: *paths*, or every
        file of the image's game *tree*, that was read on this computer.  Called once they are checked."""
        if self.sent is None:
            return
        if paths is None:
            paths = tree.entries
            for p in [p for p in self.sent.files if p not in tree.entries]:
                self.sent.drop(p)
        digests = {p: d for p, d in ((p, tree.digested(p)) for p in paths if _mount_of(p) == GAMES) if d}
        got = self._ids(list(digests)) if digests else None
        if got is None:
            return
        now, ids = got
        for p, (digest, pieces) in digests.items():
            if p in ids and ids[p][3] < now:
                self.sent.note(p, ids[p], digest, pieces)
            else:
                self.sent.drop(p)
        self.sent.save()

    def _note(self, path, key, got, now):
        if key is not None and got is not None and got[0] == "file" and key[3] < now:
            self.files[path] = list(key) + [got[1]]
            self.dirty = True
        elif self.files.pop(path, None) is not None:
            self.dirty = True

    def remember(self, digests):
        """``{path: sha1}`` of files a Send just wrote and checked on the machine."""
        digests = {p: d for p, d in digests.items() if self._recordable(p)}
        if not self.on or not digests:
            return
        got = self._ids(list(digests))
        if got is not None and any(k[3] >= got[0] for k in got[1].values()):
            time.sleep(1.2)                     # written this second: recorded once the machine's clock moves on
            got = self._ids(list(digests))
        if got is None:
            for p in digests:
                self.dirty |= self.files.pop(p, None) is not None
            return
        now, ids = got
        for p, d in digests.items():
            self._note(p, ids.get(p), ("file", d), now)

    def save(self, rebooting=False):
        """Write the record back when it changed (or the machine is about to be restarted by PAD)."""
        if not self.on or not (self.dirty or rebooting):
            return
        try:
            info = self.machine.boot_info() or self.info
            self.machine.write_hash_cache({"v": 1, "boot": info["boot"], "written": info["now"],
                                           "rebooting": bool(rebooting), "mounts": info["mounts"],
                                           "files": self.files})
            self.dirty = False
        except (SendError, OSError, ValueError):
            pass

    def said(self, log):
        if log and self.hits:
            log("%d file(s) (%s) the machine had hashed on an earlier Send and that haven't changed since weren't "
                "read again." % (self.hits, _human(self.hit_bytes)), "info")
        if log and self.expected:
            log("%d file(s) (%s) haven't been touched since this computer's last Send. The Send starts without "
                "reading them, and checks them before it ends."
                % (len(self.expected), _human(sum(k[0] for k, _d in self.expected.values()))), "info")


class _Unread:
    """PAD-2330: the files a Send took to be as last sent (*sizes*: ``{path: size}``), read on the machine to make
    sure.  :meth:`start` reads them over a second connection while the Send goes on over its own (it neither writes
    those files nor copies from them); :meth:`finish` waits for that and reads what it didn't get to over the
    Send's.  Only :meth:`finish` and :meth:`stop` are for the Send's thread; nothing here touches the records."""

    WHAT = "Checking the files that didn't change"

    def __init__(self, machine, sizes, cancel=None):
        self.machine, self.sizes, self.cancel = machine, dict(sizes), cancel or (lambda: False)
        self.got, self._lane, self._stopped, self._thread = {}, None, False, None
        #: PAD-2456: says when what is being sent is read back (:meth:`Arrivals.busy`): this waits meanwhile
        self.hold = lambda: False

    def start(self):
        self._thread = threading.Thread(target=self._run, name="pad-send-check", daemon=True)
        self._thread.start()
        return self

    def _batches(self):
        batch, size = [], 0
        for p in sorted(p for p in self.sizes if p not in self.got):
            batch.append(p)
            size += self.sizes[p]
            if len(batch) >= COMPARE_BATCH_FILES or size >= COMPARE_BATCH_BYTES:
                yield batch
                batch, size = [], 0
        if batch:
            yield batch

    def _run(self):
        try:
            self._lane = lane = self.machine.check_lane()
            for batch in self._batches() if lane is not None else ():
                while self.hold() and not self._stopped:
                    time.sleep(0.2)
                if self._stopped:
                    break
                self.got.update(lane.file_sha1s(batch))
        except Exception:                               # noqa: BLE001 - what is left is read over the Send's own
            pass
        finally:
            if self._lane is not None:
                with contextlib.suppress(Exception):
                    self._lane.close()

    def finish(self, progress=None):
        """``{path: ("file", sha1)}`` of every file that could be read."""
        total, said = sum(self.sizes.values()) or 1, None

        def tell():
            nonlocal said
            done = sum(self.sizes[p] for p in list(self.got) if p in self.sizes)
            if progress is not None and done != said:
                said = done
                progress(done, total, self.WHAT)
        try:
            while self._thread is not None and self._thread.is_alive():
                tell()
                self._check()
                self._thread.join(0.2)
            for batch in list(self._batches()):
                tell()
                self._check()
                self.got.update(self.machine.file_sha1s(batch))
        finally:
            self.stop()
        tell()
        return self.got

    def _check(self):
        if self.cancel():
            raise SendError("Send canceled.")

    def stop(self):
        """Give the second connection up (the Send ended, or was stopped)."""
        self._stopped = True
        if self._thread is not None and self._thread.is_alive():
            if self._lane is not None:
                with contextlib.suppress(Exception):
                    self._lane.close()                  # a read under way ends there
            self._thread.join(5)


def _put_op(tree, path):
    """The op that makes the machine's *path* the image's file."""
    node = tree.entries[path][1]
    return Op("put", path, node=node, size=node["size"], sha1=tree.sha1(node), mode=stat.S_IMODE(node["mode"]),
              uid=node["uid"], gid=node["gid"], stock=None, from_ledger=True)


def _put_right(machine, tree, ops, cancel, progress, log):
    """PAD-2330: game files that turned out not to be what was last sent (*ops*), made the image's by the parts that
    differ.  The game is stopped.  Returns the bytes sent."""
    log("%d file(s) on the machine aren't what this computer last sent there (%s): the card was changed outside the "
        "machine. They are updated too." % (len(ops), ", ".join(op.path for op in ops[:3])), "info")
    has = {op.path for op in ops}
    programs, running = game_programs(machine, tree, ops, has)
    sizes = machine_sizes(machine, sorted(programs))
    total, sent, done = sum(op.size for op in ops) or 1, 0, 0
    picture_of(machine).plan([(op.path, op.size) for op in ops])
    for op in ops:
        if cancel():
            raise SendError("Send canceled.")
        sent += games_put(machine, tree, GAMES, op, programs, running, sizes.get(op.path, 0), cancel,
                          progress=lambda n, base=done: progress(base + n, total, "Updating"))
        done += op.size
        progress(done, total, "Updating")
    return sent


def _quick_changes(ops, state, machine, ledger, in_ledger):
    """What of a quick Send's *ops* the machine still *needed*, its files being in *state*, and the *odd* ones out:
    what is there is neither the original card's nor an earlier Send's.  -> ``(needed, odd)``"""
    needed, odd = [], []
    for op in ops:
        if op.kind == "patch":
            have = machine.read_ranges(op.path, [(off, len(b)) for off, b, _s in op.ranges])
            rest = []
            for (off, b, s), h in zip(op.ranges, have):
                if h == b:
                    continue
                if h == s or op.path in in_ledger or (ledger or {}).get("pending"):
                    rest.append((off, b, s))
                else:
                    odd.append("%s at 0x%x" % (op.path, off))
            if rest:
                op.ranges = rest
                needed.append(op)
            continue
        cur = op.cur = state.get(op.path)
        want = {"put": ("file", op.sha1), "link": ("link", op.target), "mkdir": ("dir",), "delete": None}[op.kind]
        if cur == want:
            continue
        if op.kind == "mkdir" and cur is None:
            needed.append(op)
            continue
        if cur == op.stock or op.path in in_ledger or op.from_ledger:
            if (op.kind == "put" and cur not in (None,) and cur[0] != "file") or \
                    (op.kind == "link" and cur not in (None,) and cur[0] == "dir"):
                odd.append(op.path)
                continue
            needed.append(op)
        else:
            odd.append(op.path)
    return needed, odd


def hold(machine, log):
    """PAD-1427 (David: "I'm concerned about letting the game run while we are doing updates and I want to make sure we
    have a clean isolated update path"): the game is held, the machine's screen saying PAD is updating it, before the
    Send changes anything of the card.  PAD-2784: only a Send of nothing but clips and sounds runs beside a game."""
    machine.background = False
    if not machine.game_held():
        log("Holding the machine's game for the Send (a game being played ends); its screen shows PAD updating it "
            "until the Send is done.", "info")
    machine.pause_game()


def _sort_live(plan, needed, machine, ledger, pids):
    """PAD-2784: ``(ops, "")`` when what is *needed* can all go on while the game runs, else ``(needed, why)``."""
    if machine.game_held():
        return needed, "the game is being held already"
    if not pids:
        return needed, "the game isn't running" if pids is not None else "this machine can't say if its game is running"
    if (ledger or {}).get("pending"):
        return needed, "an earlier Send stopped part way"
    from ..plugins.stern import live_send
    ops, why = live_send.sort(plan, needed, machine)
    if why:
        return needed, why
    for mount, spare in ((GAMES, SPARE), (ROOT, ROOT_SPARE)):
        mine = [_on_disk(op.size) for op in ops if op.kind == "put" and op.mount == mount]
        if mine and machine.free(mount) < sum(mine) + spare:
            return needed, "the card has no room for a second copy of the changed files"
    return ops, ""


def _write_sounds(machine, op, pace, progress):
    """PAD-2784: *op*'s ranges written while the game runs, a megabyte at a time.  *progress* gets the bytes."""
    for off, data, _stock in op.ranges:
        for i in range(0, len(data), 1 << 20):
            part = data[i:i + (1 << 20)]
            machine.write_ranges(op.path, [(off + i, part)])
            pace(len(part))
            progress(len(part))


def send(plan, machine, log=None, progress=None, cancel=None, restart=True):
    """Make the machine's system and game partitions match the build's.  Returns a summary line.

    PAD-2784: when all it changes is what the running game picks up by itself (video clips, sounds that keep their
    size: plugins/stern/live_send.py) the game is neither held nor restarted."""
    log = log or (lambda *a, **k: None)
    progress = progress or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)

    def check():
        if cancel():
            raise SendError("Send canceled.")

    ledger = machine.read_ledger()
    if ledger and ledger.get("card") != plan.card_id:
        log("The machine's record of earlier Sends is for another card (%s); it is set aside."
            % (ledger.get("card") or {}).get("name", "?"), "info")
        ledger = None
    in_ledger = set((ledger or {}).get("paths") or []) | set(((ledger or {}).get("ranges") or {}))
    ops = plan.ops + plan.extra_for(ledger)
    check()

    # 2. the machine runs this card
    touched = {op.path for op in ops}
    built = plan.trees[GAMES][0]
    on_machine = machine.sizes(GAMES)
    wrong = []
    for path, (kind, node, _sig) in built.entries.items():
        if kind != "file" or path in touched or path in in_ledger:
            continue
        have = on_machine.get(path)
        if have != node["size"]:
            wrong.append(path)
    if wrong:
        raise NotThisCard("The machine isn't running the card this image was built from (%s): %d of its game "
                        "files differ, %s. Write the card instead."
                        % (plan.card_id["name"], len(wrong), ", ".join(sorted(wrong)[:3])))
    check()
    cache = HashCache(machine, log, keep_root=plan.platform == "stern-spike2")
    state = cache.hashes([op.path for op in ops if op.kind != "patch"], machine.state, expect=True)
    cache.said(log)

    def remember():
        # PAD-2330: for this computer's next Send to it
        cache.remember_sent(built, [op.path for op in ops if op.kind == "put"])
    needed, odd = _quick_changes(ops, state, machine, ledger, in_ledger)
    # PAD-2330: a file taken to be as last sent is read before the build is refused over it, or the machine said to
    # have it all
    doubt = {p: n for p, n in cache.unread().items() if p in odd or not needed}
    if doubt:
        got = _Unread(machine, doubt, cancel).finish(progress)
        if cache.confirm(doubt, got):
            state.update({p: got.get(p) for p in doubt})
            needed, odd = _quick_changes(ops, state, machine, ledger, in_ledger)
    if odd:
        raise NotThisCard("On the machine, %s %s neither the original's nor what an earlier Send put there, so "
                        "the machine isn't running this card as built. Write the card instead."
                        % (", ".join(odd[:3]) + (" and %d more" % (len(odd) - 3) if len(odd) > 3 else ""),
                           "is" if len(odd) == 1 else "are"))
    cache.save()
    if not needed:
        remember()
        log("The machine already has every change in this build; nothing to send.", "success")
        if machine.game_held():
            machine.resume_game(screen_text("NOTHING TO", "UPDATE", "RESTARTING GAME"))
        return "The machine already has this build."

    playing = machine.game_pids() if restart else None
    needed, why = _sort_live(plan, needed, machine, ledger, playing) if restart else (needed, "")
    live = restart and not why
    if live:
        log("Only video clips and sounds changed: they go in while the game runs.", "info")
    elif restart:
        log("This Send restarts the game: %s." % why, "info")
    pace = _Pace(LIVE_RATE) if live else None

    puts = [op for op in needed if op.kind == "put"]
    total = sum(op.size for op in puts) or 1
    # room: a new copy beside each file it replaces, while the game runs.  Without it (David: "space is scarce on
    # the SD card"), the game is stopped and the game files the machine has are changed in place, only the blocks
    # that differ (delta_put): then only growth and new files need room, and the machine restarts at the end.
    # System files always need the room: the session runs on them
    tight = False
    one_by_one = []                         # PAD-1773: system files changed one at a time, after the others
    for mount in (ROOT, GAMES):
        mine = [op for op in puts if op.mount == mount]
        want = sum(op.size for op in mine)
        if not want:
            continue
        free = machine.free(mount)
        if mount == ROOT:
            if free >= sum(_on_disk(op.size) for op in mine) + ROOT_SPARE:
                continue
            # never in place there: the remote access session runs on the system files (delta_replace).  Not room
            # for a copy of each beside it at once: one at a time, each renamed over its file before the next, so
            # only the biggest needs room beside it (and those running programs hold, whose old copies stay).
            # Checked again once the game is held, when its files are no longer held
            existing = machine_sizes(machine, [op.path for op in mine
                                               if (getattr(op, "cur", None) or ("",))[0] == "file"])
            need, parts = root_room_parts(machine, mine, existing, held=set())
            if free < need:
                raise SendError(root_short_words(need, free, parts))
            one_by_one = sorted(mine, key=system_order)
            continue
        if free >= want + SPARE:
            continue
        has = {op.path: getattr(op, "cur", None) for op in mine}
        grow = sum(op.size for op in mine if not (has[op.path] and has[op.path][0] == "file"))
        if free < grow + SPARE:
            raise NoGameRoom("There isn't room on the machine's game partition for the %s of new files this Send "
                             "puts there (%s free). Nothing was changed." % (_human(grow), _human(free)),
                             need=grow + SPARE, free=free)
        tight = True
    if tight:
        log("Not enough room on the machine for a second copy of the changed files: the game is stopped and they "
            "game files are changed in place, only the parts that differ; the machine restarts at the end.", "info")
    if one_by_one:
        log("The machine's system partition has no room to copy every changed file at once, so they are changed "
            "one at a time, each checked before the next.", "info")
    log("Sending %d change(s) to the machine: %d file(s) (%s), %d link(s), %d removal(s), %d in-place patch(es)."
        % (len(needed), len(puts), _human(sum(op.size for op in puts)),
           sum(op.kind == "link" for op in needed), sum(op.kind == "delete" for op in needed),
           sum(op.kind == "patch" for op in needed)), "info")
    check()

    mounts = sorted({op.mount for op in needed})
    temps = []
    rw = []
    uploads = []
    arrivals = Arrivals(machine, temps, cancel)     # PAD-2456: reads what arrives back beside the Send
    reboot_after = False
    changed = False
    done_words = ""
    # PAD-1427: the game is held for the Send (a game being played ends), and the machine's screen says PAD is
    # updating it, how far along, and that the connection is live
    if not live and (restart or tight or one_by_one):
        hold(machine, log)
    progress = _also_on_screen(machine, progress)
    unread = cache.unread({op.path for op in needed})
    reader = _Unread(machine, unread, cancel) if unread else None
    if reader is not None:
        reader.hold = arrivals.busy
        reader.start()
    try:
        removable, leftovers = set(), []
        if one_by_one:
            # the game is held now: what it had open isn't held any more; what still is keeps its old copy
            existing = machine_sizes(machine, [op.path for op in one_by_one
                                               if (getattr(op, "cur", None) or ("",))[0] == "file"])
            held = machine.in_use()
            links = machine_links(machine, list(existing))
            need, parts = root_room_parts(machine, one_by_one, existing, held, links)
            # PAD-1874: copies an earlier Send left beside these files when it was cut off go first, their room
            # with them
            left = machine_sizes(machine, [posixpath.join(posixpath.dirname(op.path),
                                                          "." + posixpath.basename(op.path) + TMP_TAG)
                                           for op in one_by_one])
            leftovers = [p for p, n in left.items() if n]
            free = machine.free(ROOT) + sum(left.values())
            if free < need:
                raise SendError(root_short_words(need, free, parts))
            removable = {op.path for op in one_by_one if op.path in existing and can_remove_first(op, held, links)}
        here, programs, running, here_sizes, known = [], set(), set(), {}, {}
        if tight:
            machine.stop_game()
            # PAD-2323: a program that still runs changes in a copy beside it, which needs its room
            here = [op for op in puts if op.mount == GAMES and (getattr(op, "cur", None) or ("",))[0] == "file"]
            programs, running = game_programs(machine, plan.trees[GAMES][0], here, {op.path for op in here})
            here_sizes = machine_sizes(machine, sorted(programs))
            known = cache.known([op.path for op in here])
            if running:
                need = SPARE + programs_room(here, here_sizes, running) + sum(
                    op.size for op in puts if op.mount == GAMES and op not in here)
                free = machine.free(GAMES)
                if free < need:
                    raise NoGameRoom("There isn't room on the machine's game partition for this Send (%s needed, %s "
                                     "free). Nothing was changed." % (_human(need), _human(free)),
                                     need=need, free=free)
        for mount in mounts:
            machine.remount(mount, True)
            rw.append(mount)
        if leftovers:
            log("Clearing %d copy(s) an earlier Send left on the system partition..." % len(leftovers), "info")
            machine.remove(leftovers)
        # PAD-2784: what earlier Sends left: copies the game had open, and (one cut off while the game ran) uploads
        kept = [p for p in on_machine if posixpath.basename(p).startswith(".") and p.endswith((KEPT_TAG, TMP_TAG))]
        if kept and GAMES in rw:
            machine.drop_kept(kept)
        rec = plan.record()

        def begin():
            machine.write_ledger(dict(rec, pending=True,
                                      paths=sorted(set(rec["paths"]) | set((ledger or {}).get("paths") or [])),
                                      ranges=dict((ledger or {}).get("ranges") or {}, **rec["ranges"])))
        if not live:
            begin()
        for op in sorted((o for o in needed if o.kind == "mkdir"), key=lambda o: o.path.count("/")):
            machine.mkdir(op.path, op.mode, op.uid, op.gid)
        sent = 0
        job = None
        if tight:
            # PAD-1435: the game files changed in place are built from 64 KB pieces the machine has anywhere among
            # them (it reads only those, as the 1 MiB delta did), the rest sent
            data = [op for op in here if op.path not in programs]
            job = pieces_prepare(machine, plan.trees[GAMES][0], GAMES, data, {op.path for op in data}, progress,
                                 log, known)
        first = job.paths if job is not None else ()
        picture = picture_of(machine)
        picture.plan([(op.path, op.size) for op in
                      sorted(puts, key=lambda o: 2 if o in one_by_one else o.path not in first)])
        if tight:
            if job is not None and job.ops:
                if not changed:
                    machine.screen_changing()
                    changed = True
                log("Updating %d game file(s) in place (only the parts that differ)..." % len(job.ops), "info")
                sent = pieces_run(machine, plan.trees[GAMES][0], job, cancel, progress, sent, total, temps,
                                  arrivals=arrivals)
        for op in puts:
            check()
            cur = getattr(op, "cur", None)
            if job is not None and op.path in job.paths or op in one_by_one:
                continue
            if tight and op.mount == GAMES and cur and cur[0] == "file":
                if not changed:
                    machine.screen_changing()
                    changed = True
                log("Updating %s (only the parts that differ)..." % op.path, "info")
                games_put(machine, plan.trees[GAMES][0], GAMES, op, programs, running, here_sizes.get(op.path, 0),
                          cancel, progress=lambda done, base=sent: progress(base + done, total, "Updating"),
                          known=known.get(op.path))
                sent += op.size
                progress(sent, total, "Updating")
                continue
            tmp = posixpath.join(posixpath.dirname(op.path), "." + posixpath.basename(op.path) + TMP_TAG)
            temps.append(tmp)
            uploads.append((tmp, op.path))
            log("Uploading %s (%s)..." % (op.path, _human(op.size)), "info")
            base = sent

            def cb(done, _total, base=base, path=op.path):
                picture.upto(path, done)
                progress(base + done, total, "Uploading")
                arrivals.check()
                if cancel():
                    raise SendError("Send canceled.")
            out_t = plan.trees[op.mount][0]
            coming = arrivals.expect(op.path, tmp, op.size, op.sha1,
                                     "%s didn't arrive whole on the machine (its check failed); nothing was changed. "
                                     "Send again.", digests=lambda: out_t.digests(op.node))
            machine.upload(tmp, _ChunkFile(out_t, op.node, coming, pace), op.size, op.mode, op.uid, op.gid, cb)
            picture.upto(op.path, op.size)
            coming.done()
            sent += op.size
            arrivals.settle()
        arrivals.finish(progress)
        log("Every file arrived whole; putting them in place.", "info")
        progress(1, 1, "Finishing")
        check()
        if live:
            # nothing is changed until here, so a live Send stopped earlier leaves no mark: the next can go live too
            begin()
            loaded = [p for p in machine.keep_open_copies([
                (final, posixpath.join(posixpath.dirname(final), "." + posixpath.basename(final) + KEPT_TAG))
                for _tmp, final in uploads]) or () if p.endswith(".asset")]
            changed = True
        if temps and not changed:
            # PAD-2006: the renames change the machine: from here a lost connection must not put the game back on a
            # half-changed card saying "nothing changed", and a game its watchdog gave back is held again first
            machine.screen_changing()
            changed = True
        links = [(op.path, op.target, op.uid, op.gid) for op in needed if op.kind == "link"]
        deletes = [(op.path, getattr(op, "cur", None) == ("dir",))
                   for op in sorted((o for o in needed if o.kind == "delete"), key=lambda o: -o.path.count("/"))]
        machine.commit(uploads, links, deletes)
        temps.clear()
        for op in one_by_one:
            check()
            if not changed:
                machine.screen_changing()
                changed = True
            replace_one(machine, plan.trees[op.mount][0], op, (getattr(op, "cur", None) or ("",))[0] == "file",
                        cancel, temps, removable=op.path in removable, old=existing.get(op.path, 0),
                        progress=lambda done, base=sent: progress(base + done, total, "Updating"), log=log)
            sent += op.size
        sounds = [0, sum(len(b) for op in needed if op.kind == "patch" for _o, b, _s in op.ranges)]

        def wrote(n):
            sounds[0] += n
            progress(sounds[0], sounds[1], "Finishing: writing the sounds")
        for op in needed:
            if op.kind != "patch":
                continue
            if live:
                _write_sounds(machine, op, pace, wrote)
            else:
                machine.write_ranges(op.path, [(off, b) for off, b, _s in op.ranges])
            back = machine.read_ranges(op.path, [(off, len(b)) for off, b, _s in op.ranges])
            if back != [b for _off, b, _s in op.ranges]:
                raise SendError("The changes inside %s didn't read back as sent; Send again." % op.path)
        if reader is not None:
            wrong = set(cache.confirm(unread, reader.finish(progress)))
            if wrong:
                if live:
                    # the card isn't what it was taken to be: these files can be of any kind
                    log("This Send restarts the game after all: the machine's card was changed outside the machine.",
                        "info")
                    live = False
                    hold(machine, log)
                    machine.screen_changing()
                if not tight:
                    machine.stop_game()             # in place: the machine restarts at the end, as with no room
                    tight = True
                if not changed:
                    machine.screen_changing()
                    changed = True
                if GAMES not in rw:
                    machine.remount(GAMES, True)
                    rw.append(GAMES)
                again = [op for op in ops if op.path in wrong]
                _put_right(machine, built, again, cancel, progress, log)
                needed += again
                puts += again
        machine.sync()
        machine.write_ledger(dict(rec, pending=False))
        line = ""
        if tight:
            # game_monitor was stopped with the game: the machine starts both again, as at power-on
            log("Restarting the machine on the new files...", "info")
            restart = False
            reboot_after = True
        if not live and not reboot_after and any(boot_only(op.path) for op in needed):
            # PAD-1467: a restarted game does not pick these up - the machine reads them when IT starts
            log("Restarting the machine: this Send changed files it reads only when it starts (its Wi-Fi "
                "start-up or driver, or how it starts the game).", "info")
            restart = False
            reboot_after = True
        # PAD-1444: what went on was checked on the machine: the next compare needn't read it again
        cache.remember({op.path: op.sha1 for op in puts})
        cache.save(rebooting=reboot_after)
        remember()
        if live:
            now = machine.game_pids()
            if now and now & playing:
                done_words = "; the game kept running"
                log("The game kept running. New clips show and new sounds are heard the next time they play.",
                    "success")
                if loaded:
                    # the game keeps the last clip of each part of the screen open and only rewinds it (Star Wars ELG)
                    log("%s loaded in the game during the Send: the new picture shows once another clip has played there."
                        % ("1 clip was" if len(loaded) == 1 else "%d clips were" % len(loaded)), "info")
            elif now:
                done_words = "; the game restarted by itself while they went on"
                log("The game restarted by itself while the files went on; it runs on the new files.", "warning")
            else:
                done_words = "; the game isn't running"
                log("The game stopped while the files went on and isn't running now; switch the machine off and on.",
                    "warning")
        elif restart:
            line = machine.resume_game()
            if "RESTARTED" in line:
                done_words = "; the game restarted on the new files"
                log("The game restarted on the new files.", "success")
            elif "NOT_RUNNING" in line:
                log("The game wasn't running; it starts on the new files the next time it does.", "info")
            else:
                log("The game was stopped but hadn't started again after 40 s; switch the machine off and on.",
                    "warning")
    except BaseException:
        arrivals.stop(keep=True)
        if temps:
            with contextlib.suppress(Exception):
                machine.remove(temps)
        if live:
            with contextlib.suppress(Exception):
                log("The Send stopped part way, with the game still running. Send again to finish it." if changed else
                    "The Send stopped before anything changed; the game kept running.", "warning")
        with contextlib.suppress(Exception):
            machine.screen_stopped(changed)
        raise
    finally:
        machine.background = False
        arrivals.stop()
        if reader is not None:
            reader.stop()
        for mount in rw:
            ok = False
            with contextlib.suppress(Exception):
                ok = machine.remount(mount, False)
            if not ok:
                log("The machine's %s partition stays writable until it is switched off and on (something still "
                    "has a replaced file open)." % ("game" if mount == GAMES else "system"), "warning")
    if reboot_after:
        machine.reboot()
    return "Sent %d change(s) (%s) to the machine%s." % (len(needed), _human(sum(op.size for op in puts)),
                                                         "; it is restarting" if reboot_after else done_words)


#: PAD-1467: files the machine reads only when it starts, so a Send that changed one restarts the machine, not
#: just the game: the Wi-Fi start-up choice and adapter driver (core/wifi_card.py: wpa_supplicant and the kernel
#: module are loaded once, at start-up), and the script that starts the game (its running copy is the old one:
#: PAD's modes, a multi-boot menu and remote buttons are all preloaded from it).  Found on a Godzilla: a Send of
#: remote buttons restarted the game and the game came back without them.
BOOT_ONLY = ("/etc/init.d/game_monitor", "/etc/init.d/padwifi", "/etc/rc5.d/S31padwifi", "/etc/wpa_supplicant/",
             "/usr/local/spike/8812bu.ko", "/usr/local/bin/pad-wifi-band", "/usr/local/bin/pad-buttons.so")


def boot_only(path):
    """Whether *path* on the machine takes effect only when the machine starts (:data:`BOOT_ONLY`)."""
    return any(path == p or (p.endswith("/") and path.startswith(p)) for p in BOOT_ONLY)


# ===================================================================== any image: the full Send
#: partitions that are the machine's own (settings, audits, high scores, logs): never synced from an image
OWN_MOUNTS = ("/data", "/dump", "/connectivity")
FAT_TYPES = {0x01, 0x04, 0x06, 0x0b, 0x0c, 0x0e}
EXTENDED_TYPES = {0x05, 0x0f, 0x85}
TEMP_MOUNT = "/run/pad-send"


class Target:
    """A card image as the machine should become it: a tree per partition the machine's files live on, the raw
    bytes of its boot partition, and its partition layout.  Keeps the image open (``close``)."""

    def __init__(self, path, platform, layout, trees, raw, closers, plan=None, card_id=None, info=None):
        self.path, self.platform, self.layout = path, platform, layout
        self.trees = trees            # {machine mount: _Tree}; "/run/pad-send/p7" for an image the machine doesn't mount
        self.parts = {}               # {machine mount: partition number} for those it mounts itself
        self.raw = raw                # {partition number: (offset, size)} written whole (the boot partition)
        self._closers = closers
        self.plan = plan
        self.card_id = card_id
        self.info = info or {}

    def close(self):
        if self.plan is not None:
            self.plan.close()
        for fn in reversed(self._closers):
            with contextlib.suppress(Exception):
                fn()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def raw_chunks(self, num):
        off, size = self.raw[num]
        with open(self.path, "rb") as f:
            f.seek(off)
            left = size
            while left:
                b = f.read(min(left, 1 << 20))
                if not b:
                    raise SendError("The image ends inside its partition %d." % num)
                yield size - left, b
                left -= len(b)

    def raw_sha1(self, num):
        return _sha1_chunks(self.raw_chunks(num))


class _RawFile(io.RawIOBase):
    def __init__(self, chunks):
        # *chunks*: the chunks, or (PAD-1436) what makes them afresh, so a send cut off by a dropped connection
        # starts again from the first
        self._make = chunks if callable(chunks) else None
        self._it, self._buf, self._at = iter(chunks() if callable(chunks) else chunks), b"", 0

    def rewind(self):
        if self._make is None:
            raise SendError("This copy can't be sent again; send again.")
        self._it, self._buf, self._at = iter(self._make()), b"", 0

    def readable(self):
        return True

    def read(self, n=-1):
        if self._at >= len(self._buf):
            nxt = next(self._it, None)
            if nxt is None:
                return b""
            self._buf, self._at = nxt[1], 0
        end = len(self._buf) if n is None or n < 0 else min(len(self._buf), self._at + n)
        out = self._buf[self._at:end]
        self._at = end
        return out


#: the delta (David, 2026-11-17: "space is scarce on the SD card"): a file the machine already has is compared a
#: block at a time and only the blocks that differ are written, in place - no second copy needs room, and only the
#: changes cross the network
DELTA_BLOCK = 1 << 20
#: PAD-1435: the machine's piece helper (resources/pieces/build.sh prints these), by `uname -m`
PIECES_DIR = Path(__file__).resolve().parents[1] / "resources" / "pieces"
PIECES_VERSION = "padpieces 3"
PIECES_ARCH = {"armv7l": "armv7", "armv7": "armv7", "aarch64": "aarch64", "arm64": "aarch64"}
PIECES_SHA256 = {"armv7": "5b61ba385e3f99d5514a8f05ea93313d091dd588e953f3b862a4988ed4fe19bc",
                 "aarch64": "89ea9844a27e63bb99a0099094b86a80eb57acadb4ea28cb0d21b507c3c2e10d"}
#: copies done in one go at most (the bar moves between batches)
PIECES_BATCH = 64 << 20
#: the machine hashes the same-size files a full Send compares in batches this big, the bar moving after each
COMPARE_BATCH_FILES = 200
#: differing blocks written per SFTP open: the bar moves after each batch (4 MB: a few seconds over Wi-Fi)
DELTA_BATCH = 4
COMPARE_BATCH_BYTES = 128 << 20


def _blocks(tree, node, bs=None):
    """The build's file in exact *bs* blocks, ``(offset, bytes)``."""
    bs = bs or DELTA_BLOCK
    buf, at = b"", 0
    for _off, chunk in tree.chunks(node):
        buf += bytes(chunk)
        while len(buf) >= bs:
            yield at, buf[:bs]
            buf, at = buf[bs:], at + bs
    if buf:
        yield at, buf


def delta_put(machine, tree, op, cancel=None, at=None, progress=None, known=None):
    """Make the machine's existing copy of ``op.path`` (or the copy of it at *at*) the build's file by writing
    only the blocks that differ, in place.  Only with the game stopped (it would read a half-changed file), and
    never on the system partition itself (:func:`delta_replace`).  Returns the bytes written.  *progress(done)*
    (PAD-1433) is told how far through the file it is after each batch written, so a big file moves the bar.
    *known* (PAD-2330): the machine's file as the last Send left it, ``(size, [sha1 per 64 KB piece])``: it isn't
    read first; should it not check out after, it is, and put right."""
    from .send_pieces import PIECE
    path = at or op.path
    bs = PIECE if known is not None else DELTA_BLOCK
    size, theirs = known if known is not None else machine.block_hashes(path)
    sent, batch, batch_b = 0, [], 0
    picture, kept = picture_of(machine), []

    def show():
        for o, b in batch:
            picture.landed(op.path, o, len(b))
        for o, n in kept:
            picture.held(op.path, o, n)
        kept.clear()
    for off, block in _blocks(tree, op.node, bs):
        i = off // bs
        if i < len(theirs) and theirs[i] == hashlib.sha1(block).hexdigest():
            kept.append((off, len(block)))
            continue
        batch.append((off, block))
        sent += len(block)
        batch_b += len(block)
        if batch_b >= DELTA_BATCH * DELTA_BLOCK:
            machine.write_ranges(path, batch)
            show()
            batch, batch_b = [], 0
            if progress is not None:
                progress(min(off + len(block), op.size))
        if cancel is not None and cancel():
            raise SendError("Send canceled.")
    if batch:
        machine.write_ranges(path, batch)
    show()
    if size > op.size:
        machine.truncate(path, op.size)
    machine.set_attrs(path, op.mode, op.uid, op.gid)
    machine.set_mtime(path, op.node["mtime"])
    if machine.state([path]).get(path) != ("file", op.sha1):
        if known is not None:
            return sent + delta_put(machine, tree, op, cancel, at, progress)
        raise SendError("%s didn't check out on the machine after its changes were written; send again (the game "
                        "stays stopped until it does)." % op.path)
    return sent


def delta_replace(machine, tree, op, cancel=None, progress=None, known=None):
    """:func:`delta_put` for a system-partition file: the remote access session runs on those (busybox is the
    shell and every tool a Send uses; the server and libc too), and a program changed under its running copy
    breaks, as a file cut off half-written would on the next boot.  So the machine copies the file beside
    itself, the differing blocks go into the copy, and it is renamed over the original: running programs keep
    the old one until the machine restarts, and the file is always either old or new.  Returns the bytes
    written."""
    tmp = posixpath.join(posixpath.dirname(op.path), "." + posixpath.basename(op.path) + TMP_TAG)
    machine.copy(op.path, tmp)
    try:
        sent = delta_put(machine, tree, op, cancel, at=tmp, progress=progress, known=known)
        machine.commit([(tmp, op.path)], [], [])
    except BaseException:
        with contextlib.suppress(Exception):
            machine.remove([tmp])
        raise
    return sent


#: how every program and library starts
ELF = b"\x7fELF"


def game_programs(machine, tree, puts, has):
    """PAD-2323: -> (programs, running): of *puts* on a game partition, the paths the machine *has* a copy of that
    are programs or libraries, and those of them running now.  Holding the game doesn't stop them all: Stern's
    Insider Connected agent (conagent) has its own loop, which starts it again within a second, and the kernel
    refuses to write into a running program ("text file busy"), so a Send to another code version failed there.
    They change in a copy renamed over them (:func:`games_put`).  Told by what is in the file, not only by what
    runs: one caught between two starts runs again by the time its turn comes."""
    held = machine.in_use() & has
    programs = set()
    for op in puts:
        if op.path not in has:
            continue
        if (op.size >= len(ELF) and _read_node(tree, op.node, 0, len(ELF)) == ELF
                or op.path in held and machine.read_ranges(op.path, [(0, len(ELF))])[0] == ELF):
            programs.add(op.path)
    return programs, programs & held


def programs_room(puts, existing, running):
    """The room the *running* programs' new copies take: each old copy keeps its room until the machine restarts."""
    return sum(_on_disk(max(op.size, existing.get(op.path, 0))) for op in puts if op.path in running)


def games_put(machine, tree, mount, op, programs, running, old=0, cancel=None, progress=None, known=None):
    """A file the machine has on game partition *mount*, made the build's by the parts that differ: in place, or for one of
    the *programs* (:func:`game_programs`) in a copy renamed over it.  One that isn't *running* still goes in place
    when there is no room for the copy (*old*: its bytes on the machine).  Returns the bytes written."""
    if op.path in programs and (op.path in running
                                or machine.free(mount) >= _on_disk(max(op.size, old)) + SPARE):
        return delta_replace(machine, tree, op, cancel, progress=progress, known=known)
    try:
        return delta_put(machine, tree, op, cancel, progress=progress, known=known)
    except OSError as e:
        if "text file busy" not in str(e).lower():
            raise
        raise SendError("%s is running on the machine and there isn't room there for a new copy beside it (%s); "
                        "write the card instead." % (op.path, _human(op.size)))


class PieceJob:
    """PAD-1435: one mount's changed game files, to be built from pieces the machine already has
    (:func:`pieces_prepare`, then :func:`pieces_run` with the game stopped)."""

    def __init__(self, mount, ops, plan, uploads):
        self.mount, self.ops, self.plan = mount, ops, plan
        #: new files no piece of which is on the machine: uploaded whole, as before
        self.uploads = uploads
        self.paths = {op.path for op in ops}
        self.net = 0
        #: PAD-2330: True when some of the machine's files are taken to be as last sent, not read
        self.known = False


def pieces_prepare(machine, tree, mount, ops, has, progress=None, log=None, known=None):
    """The :class:`PieceJob` for *ops* (puts on one game mount; *has*: the paths of those the machine has a copy
    of, changed in place), or None when the machine can't do pieces (the 1 MiB delta then, as before).  Reads only
    the machine's copies of the files it changes in place, as the delta did, and none of those *known* (PAD-2330:
    ``{path: (size, [sha1 per piece])}``, as the last Send left them)."""
    from . import send_pieces as SP
    ops = [op for op in ops if not any(c in op.path for c in "\t\n")]
    if not ops or not machine.pieces_ready():
        return None
    progress = progress or (lambda *a, **k: None)
    what = "Comparing the pieces of the changed files"
    index = {op.path: known[op.path] for op in ops if op.path in has and op.path in (known or {})}
    from_record = bool(index)
    old = [op for op in ops if op.path in has and op.path not in index]
    total_b = (sum(op.size for op in old) + sum(op.size for op in ops)) or 1
    done_b, batch, batch_b = 0, [], 0
    progress(0, total_b, what)
    for i, op in enumerate(old):
        batch.append(op.path)
        batch_b += op.size
        if len(batch) >= COMPARE_BATCH_FILES or batch_b >= COMPARE_BATCH_BYTES or i == len(old) - 1:
            index.update(machine.piece_hashes(batch))
            done_b += batch_b
            batch, batch_b = [], 0
            progress(min(done_b, total_b), total_b, what)
    files = []
    for op in ops:
        files.append((op.path, tree.pieces(op.node)))
        done_b += op.size
        progress(min(done_b, total_b), total_b, what)
    # a copy the machine couldn't read is new to it: built like a new file, from pieces and sends
    plan = SP.plan(index, files)
    in_place = set(index)
    uploads = [op for op in ops if op.path not in in_place and not plan.copied_to(op.path)]
    job = PieceJob(mount, [op for op in ops if op not in uploads], plan, uploads)
    job.in_place = in_place
    job.known = from_record
    if log is not None:
        whole = sum(op.size for op in ops)
        log("Of the %s of changed game files, the machine has %s already (%s in place, %s elsewhere on its card, "
            "copied there): %s goes over the network." % (
                _human(whole), _human(plan.kept + plan.copied), _human(plan.kept), _human(plan.copied),
                _human(whole - plan.kept - plan.copied)), "info")
    return job


def pieces_run(machine, tree, job, cancel, progress, base, total, temps, free=None, arrivals=None):
    """Make the machine's files *job*'s: copies of its own pieces first, in :func:`send_pieces.plan`'s order and in
    batches each safe to do again after a dropped connection (none overwrites a piece the batch read), then what
    it doesn't have, then each file's size, owner, mode and time, checked whole.  A new file is built beside its
    name and renamed over it, or in place when the room isn't there for that.  Returns *base* plus the job's
    bytes (the bar's count); ``job.net`` is what crossed the network."""
    from .send_pieces import PIECE
    plan = job.plan
    news = [op for op in job.ops if op.path not in job.in_place]
    room = machine.free(job.mount) if free is None else free
    beside = room >= sum(op.size for op in news) + SPARE
    dest = {}
    for op in job.ops:
        if op.path in job.in_place or not beside:
            dest[op.path] = op.path
        else:
            dest[op.path] = posixpath.join(posixpath.dirname(op.path),
                                           "." + posixpath.basename(op.path) + TMP_TAG)
            temps.append(dest[op.path])
    done = plan.kept
    picture = picture_of(machine)
    for path, spans in plan.keeps.items():
        for off, n in spans:
            picture.held(path, off, n)
    progress(base + done, total, "Updating")
    batch, reads, batch_b = [], set(), 0

    def flush():
        nonlocal batch, reads, batch_b, done
        if batch:
            machine.copy_pieces([(s, so, dest.get(d, d), do, n) for s, so, d, do, n in batch])
            done += batch_b
            for _s, _so, d, do, n in batch:
                picture.held(d, do, n)
            progress(base + done, total, "Updating")
            if cancel is not None and cancel():
                raise SendError("Send canceled.")
        batch, reads, batch_b = [], set(), 0

    for c in plan.copies:
        s, so, d, do, n = c
        writes = {(d, k) for k in range(do // PIECE, (do + n + PIECE - 1) // PIECE)}
        if writes & reads or batch_b + n > PIECES_BATCH:
            flush()
        batch.append(c)
        batch_b += n
        reads.update((s, k) for k in range(so // PIECE, (so + n + PIECE - 1) // PIECE))
    flush()
    # PAD-2456: each file is finished before the next one's parts are sent, and read back meanwhile
    mine = Arrivals(machine, temps, cancel) if arrivals is None else arrivals
    try:
        for op in job.ops:
            done = _pieces_file(machine, tree, job, op, dest[op.path], mine, cancel, done,
                                lambda done: progress(base + done, total, "Updating"))
            mine.settle()
        if arrivals is None:
            mine.finish(progress)
    finally:
        if arrivals is None:
            mine.stop()
    return base + sum(op.size for op in job.ops)


def _pieces_file(machine, tree, job, op, path, arrivals, cancel, done, progress):
    """What the machine hasn't got of one of *job*'s files, sent into its copy at *path*, and the file finished;
    *arrivals* checks it.  Returns *done* with the bytes sent added."""
    def put_right():
        # PAD-2330: a piece wasn't what was last sent there: the file is read now, and put right
        job.net += delta_put(machine, tree, op, cancel, at=path)

    coming = arrivals.expect(op.path, path, op.size, op.sha1,
                             "%s didn't check out on the machine after its changes were written; send again (the "
                             "game stays stopped until it does).", final=op.path if path != op.path else None,
                             repair=put_right if job.known else None, digests=lambda: tree.digests(op.node))
    ranges = job.plan.sends.get(op.path, ())
    for i in range(0, len(ranges), DELTA_BATCH):
        if cancel is not None and cancel():
            raise SendError("Send canceled.")
        arrivals.check()
        data = [(off, _read_node(tree, op.node, off, n)) for off, n in ranges[i:i + DELTA_BATCH]]
        machine.write_ranges(path, data)
        if i + DELTA_BATCH < len(ranges):
            coming(ranges[i + DELTA_BATCH][0])          # the machine's own pieces before it are there already
        got = sum(len(b) for _o, b in data)
        job.net += got
        done += got
        for off, b in data:
            picture_of(machine).landed(op.path, off, len(b))
        progress(done)
    machine.truncate(path, op.size)
    machine.set_attrs(path, op.mode, op.uid, op.gid)
    machine.set_mtime(path, op.node["mtime"])
    coming.done()
    return done


def _read_node(tree, node, off, n):
    data = tree.read_range(node, off, n)
    if len(data) != n:
        raise SendError("Couldn't read the build's file at %d." % off)
    return bytes(data)


def machine_sizes(machine, paths):
    """``{path: size}`` of the machine's files at *paths*; one it can't say the size of counts as empty, so all
    of its new copy counts toward the room (PAD-1773)."""
    try:
        got = machine.file_sizes(paths) if paths else {}
    except (SendError, OSError):
        got = {}
    return {p: int(got.get(p) or 0) for p in paths}


def replace_one(machine, tree, op, has, cancel, temps, removable=False, old=0, progress=None, log=None):
    """PAD-1773: one system file made the build's, in a copy beside it renamed over it (:func:`delta_replace`
    when the machine *has* one, else uploaded whole), checked before the rename: the file is always either old or
    new, and its old copy's room comes back at the rename unless a running program holds it.

    PAD-1874: a file that is *removable* (:func:`can_remove_first`; *old* bytes on the machine) when the partition
    hasn't room for a copy beside it has its old copy removed first and the new one uploaded in its place, so the
    Send needs room only for what it grows by.  Until the new copy is in, the machine lacks the file; a Send cut
    off there is finished by the next one, which puts it back."""
    log = log or (lambda *a, **k: None)
    if has and removable and machine.free(ROOT) < _on_disk(max(op.size, old)) + ROOT_SPARE:
        if machine.free(ROOT) + _on_disk(old) < _on_disk(op.size) + ROOT_SPARE:
            raise SendError(root_short_words(_on_disk(op.size) + ROOT_SPARE, machine.free(ROOT) + _on_disk(old),
                                             [(op.path, _on_disk(op.size), "alone")]))
        log("Updating %s (%s): no room for a copy beside it, so its old copy is removed first (nothing on the "
            "machine has it open) and the new one is sent whole..." % (op.path, _human(op.size)), "info")
        machine.commit([], [], [(op.path, False)])
        try:
            return _upload_beside(machine, tree, op, cancel, temps, progress)
        except BaseException:
            log("%s isn't on the machine until a Send puts it there; send again." % op.path, "warning")
            raise
    if has:
        log("Updating %s (%s; only the parts that differ are sent)..." % (op.path, _human(op.size)), "info")
        return delta_replace(machine, tree, op, cancel, progress=progress)
    log("Uploading %s (%s)..." % (op.path, _human(op.size)), "info")
    return _upload_beside(machine, tree, op, cancel, temps, progress)


def _upload_beside(machine, tree, op, cancel, temps, progress=None):
    """*op*'s file uploaded beside its place, checked, and renamed into it.  Returns the bytes sent."""
    tmp = posixpath.join(posixpath.dirname(op.path), "." + posixpath.basename(op.path) + TMP_TAG)
    temps.append(tmp)

    def cb(done, _total):
        picture_of(machine).upto(op.path, done)
        if progress is not None:
            progress(done)
        if cancel is not None and cancel():
            raise SendError("Send canceled.")
    machine.upload(tmp, _ChunkFile(tree, op.node), op.size, op.mode, op.uid, op.gid, cb)
    picture_of(machine).upto(op.path, op.size)
    machine.set_mtime(tmp, op.node["mtime"])
    if machine.state([tmp]).get(tmp) != ("file", op.sha1):
        raise SendError("%s didn't arrive whole on the machine; send again." % op.path)
    machine.commit([(tmp, op.path)], [], [])
    temps.remove(tmp)
    return op.size


def can_remove_first(op, held, links):
    """PAD-1874: whether the machine's old copy of system file *op* may be removed before its new one goes on, when
    there is no room for both: no running program holds it (*held*: :meth:`Machine.in_use`), it has no other name
    that would keep its room taken (*links*: :meth:`Machine.link_counts`), and it is data, not a program or library
    (:func:`system_order`): a Send cut off part way must leave the machine able to start and take the next one."""
    return op.path not in held and links.get(op.path) == 1 and not system_order(op)[0]


def _on_disk(n):
    """PAD-1773: the room a file of *n* bytes takes: whole blocks, and one more for what the file system keeps
    about it."""
    return -(-n // FS_BLOCK) * FS_BLOCK + FS_BLOCK


def root_room_parts(machine, root_puts, existing, held=None, links=None):
    """-> (needed, parts): the most room the system partition needs at once for *root_puts*, and what takes it
    (``[(path, bytes, why)]``, biggest first; *why* "new", "held", "named", "replaced" or "grows").  Files change
    one at a time, by copy and rename (:func:`delta_replace`) or uploaded beside: a new file takes its room for
    good; each file a running program holds, or with another name, keeps its old copy, so both stay; any other
    replaced file frees its old copy at its rename, so only the largest counts once, with what each grows by.
    PAD-1874: a data file that may be removed first (:func:`can_remove_first`) needs only what it grows by.
    Unchanged files count nothing (*root_puts* are only the changed ones)."""
    held = machine.in_use() if held is None else held
    if links is None:
        links = machine_links(machine, list(existing))
    parts, grow, other = [], 0, None
    for op in root_puts:
        if op.path not in existing:
            parts.append((op.path, _on_disk(op.size), "new"))
        elif op.path in held:
            parts.append((op.path, _on_disk(op.size), "held"))
        elif links.get(op.path, 1) > 1:
            parts.append((op.path, _on_disk(op.size), "named"))
        else:
            g = max(0, _on_disk(op.size) - _on_disk(existing[op.path]))
            grow += g
            if can_remove_first(op, held, links):
                if g:
                    parts.append((op.path, g, "grows"))
            elif other is None or op.size > other.size:
                other = op
    if other is not None:
        parts.append((other.path, _on_disk(other.size), "replaced"))
    parts.sort(key=lambda t: -t[1])
    return sum(n for _p, n, w in parts if w != "grows") + grow + ROOT_SPARE, parts


def machine_links(machine, paths):
    """PAD-1874: :meth:`Machine.link_counts`, empty when the machine can't say (nothing is then removed first)."""
    try:
        return machine.link_counts(paths) if paths else {}
    except (SendError, OSError):
        return {}


def root_room(machine, root_puts, existing, held=None):
    """The room :func:`root_room_parts` says the system partition needs."""
    return root_room_parts(machine, root_puts, existing, held)[0]


def root_short_words(need, free, parts):
    """PAD-1773: the refusal of a Send that doesn't fit the system partition: how much is short, and which files
    take the room."""
    whys = {"new": "a new file", "replaced": "the biggest file it replaces",
            "held": "in use, so its old copy stays until the machine restarts",
            "named": "it has another name, so its old copy stays",
            "grows": "what it grows by; its old copy is removed first",
            "alone": "even with its old copy removed first"}
    named = ["%s (%s, %s)" % (p, _human(n), whys[w]) for p, n, w in parts[:5]]
    more = len(parts) - len(named)
    return ("There isn't room on the machine's system partition for this Send: it needs %s free and has %s, "
            "%s short. Nothing was changed. What needs the room: %s%s. Write the card instead."
            % (_human(need), _human(free), _human(need - free), "; ".join(named),
               "; and %d more" % more if more > 0 else ""))


def _check_root_room(machine, root_puts, existing, freed=0):
    """Refuses a Send the system partition can't take, before anything changes.  *freed*: what the Send clears
    off it first (PAD-1773: the copies an earlier Send left when it was cut off).  Returns the paths of the files
    whose old copy may be removed before the new one goes on when there is no room for both (PAD-1874)."""
    if not root_puts:
        return set()
    held = machine.in_use()
    links = machine_links(machine, list(existing))
    need, parts = root_room_parts(machine, root_puts, existing, held, links)
    free = machine.free(ROOT) + freed
    if free < need:
        raise SendError(root_short_words(need, free, parts))
    return {op.path for op in root_puts if op.path in existing and can_remove_first(op, held, links)}


def is_send_leftover(path):
    """PAD-1773: a copy an earlier Send made beside a file (``.<name>.pad-send``) and left when it was cut off."""
    base = posixpath.basename(path)
    return base.startswith(".") and base.endswith(TMP_TAG) and len(base) > len(TMP_TAG) + 1


def system_order(op):
    """PAD-1773: the order system files change in: data first (modes, pictures, records), then programs and
    libraries, so a Send cut off part way leaves the machine's programs as they were, still able to start it and
    run the next Send, which finishes the job."""
    base = posixpath.basename(op.path)
    program = bool((getattr(op, "mode", 0) or 0) & 0o111) or ".so" in base or op.path.startswith(
        ("/bin/", "/sbin/", "/lib/", "/usr/bin/", "/usr/sbin/", "/usr/lib/", "/etc/", "/boot/"))
    return (program, op.path)


def games_room(ops, existing, shared, running=()):
    """-> (needed, freed): the room a game partition's *ops* take, and what its deletes give back first.
    *existing*: ``{path: size}`` of the files the machine has there.  On a plain game partition the deletes run
    first and a file the machine has changes in place, so only the net growth counts.  A
    shared store (PAD-1543) frees nothing until its last step relinks the games' names, and every file sent
    there is a new name beside the old, so each counts whole and its deletes give nothing back (PAD-1715: a
    multi-boot card of the new layout over the old one ran out of room 6 GB into 21 GB).  PAD-2323: a program that is
    *running* (:func:`game_programs`) needs room for its new copy beside the old."""
    puts = [op for op in ops if op.kind == "put"]
    if shared:
        return sum(op.size for op in puts) + SPARE, 0
    # what the partition holds once it is done: a file rewritten in place gives back what it shrinks by (the
    # pieces job builds a new file out of an old one's room), so only the net growth is sure to be wanted
    need = max(0, sum(op.size - existing.get(op.path, 0) for op in puts))
    freed = sum(existing.get(op.path, 0) for op in ops if op.kind == "delete")
    return need + programs_room(puts, existing, running) + SPARE, freed


#: PAD-2380: a changed file smaller than this is sent whole, not moved and then brought up to date
MOVE_LEAST = 1 << 20


def take_moves(machine, tree, walk, ops, log=None):
    """PAD-2380: *ops* with the files the machine has in another folder renamed there instead of deleted and sent
    again.  A Spike 3 test card or multi-boot card keeps a one-game card's whole game in a folder of its own, so a
    Send between the two would send tens of gigabytes the machine has.  A file that is the same byte for byte
    becomes a ``move`` op.  A big one that differs stays a ``put`` whose ``moved`` is its old path: renamed, then
    updated like any other the machine has.  *walk* (the machine's files) is made to say what it has once they are
    renamed.  A file with a second name stays as it was, and so does a changed program or one in use."""
    gone = {}
    for op in ops:
        m = walk.get(op.path)
        if op.kind == "delete" and m and m[0] == "file" and m[1]:
            gone.setdefault(posixpath.basename(op.path), []).append(op.path)
    wants = [op for op in ops if op.kind == "put" and op.path not in walk and op.size
             and posixpath.basename(op.path) in gone]
    if not wants:
        return ops
    names = machine.link_counts(sorted(p for olds in gone.values() for p in olds))

    def alike(path, old, size):
        a, b = path.split("/")[::-1], old.split("/")[::-1]
        n = 0
        while n < min(len(a), len(b)) and a[n] == b[n]:
            n += 1
        return walk[old][1] == size, n
    taken, pairs = set(), []
    for op in wants:
        best = max(((alike(op.path, old, op.size), old) for old in gone[posixpath.basename(op.path)]
                    if old not in taken and names.get(old) == 1), default=None)
        if best is None or (best[0][1] < 2 and not best[0][0]):
            continue
        taken.add(best[1])
        pairs.append((op, best[1], best[0][0]))
    have = machine.file_sha1s([old for _op, old, same_size in pairs if same_size])
    moves, busy = {}, None
    for op, old, _same in pairs:
        if have.get(old) == ("file", op.sha1):
            moves[op.path] = Op("move", op.path, node=op.node, size=op.size, sha1=op.sha1, mode=op.mode, uid=op.uid,
                                gid=op.gid)
            moves[op.path].moved = old
            continue
        if min(op.size, walk[old][1]) < MOVE_LEAST or _read_node(tree, op.node, 0, len(ELF)) == ELF:
            continue
        if busy is None:
            busy = machine.in_use()
        if old not in busy:
            op.moved = old
    out = [moves.get(op.path, op) if op.kind == "put" else op for op in ops]
    renamed = [op for op in out if op.moved]
    left = {op.moved for op in renamed}
    for op in renamed:
        walk[op.path] = walk.pop(op.moved)
    if renamed and log:
        log("%d file(s) (%s) are on the machine already, in another folder: they are moved, not sent again."
            % (len(renamed), _human(sum(op.size for op in renamed))), "info")
    return [op for op in out if not (op.kind == "delete" and op.path in left)]


def _check_games_room(machine, all_ops, walks, shared, running=()):
    """Every game partition's room, checked before anything on the machine is touched (PAD-1715: a Send that
    found out halfway had already put the new menu over the old games)."""
    for mount, ops in all_ops.items():
        if mount == ROOT or not any(op.kind == "put" for op in ops):
            continue
        existing = {p: v[1] for p, v in (walks.get(mount) or {}).items() if v and v[0] == "file"}
        need, freed = games_room(ops, existing, mount in shared, running)
        free = machine.free(mount)
        if free + freed < need:
            words = ("There isn't room on the machine's game partition for this card (%s needed, %s free). Nothing "
                     "was changed." % (_human(need), _human(free + freed)))
            if mount != GAMES:
                # a multi-boot card's other games (partition 7): a grow can't enlarge that one
                raise SendError(words + " Write the card instead.")
            raise NoGameRoom(words, need=need, free=free + freed)


class _Overlaid(io.RawIOBase):
    """*f* read with *writes* (``[(offset, bytes)]``) laid over it: the file itself is not changed."""

    def __init__(self, f, writes):
        self._f, self._writes, self._at = f, sorted(writes), 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._at

    def seek(self, off, whence=0):
        self._at = self._f.seek(off, whence) if whence == 2 else off + (self._at if whence == 1 else 0)
        return self._at

    def read(self, n=-1):
        self._f.seek(self._at)
        data = self._f.read(n)
        lo, hi = self._at, self._at + len(data)
        self._at = hi
        for off, b in self._writes:
            a, z = max(lo, off), min(hi, off + len(b))
            if a < z:
                data = data[:a - lo] + b[a - off:z - off] + data[z - lo:]
        return data


def _check_switched_off(f, parts, log):
    """PAD-2443: *f*, a Spike 2 card image nobody has built on (Stern's own), read with Stern's SD-card check
    switched off (``valpatch``).  A machine that takes a Send keeps its remote access files, which that check
    refuses: it would come up saying GAME VALIDATION ERROR - UPDATE SD CARD.  The image file stays as it is."""
    from ..plugins.stern import engine, valpatch
    try:
        linux = sorted(((p["start_lba"] * 512, p["sectors"] * 512) for p in parts if p["ptype"] == 0x83),
                       key=lambda p: -p[1])
        reader, _fw, _img = engine._locate(f, linux)
        writes, _status = valpatch.compute_writes(reader, log)
    except Exception as e:                                  # noqa: BLE001 - a game without the check still goes
        log("Couldn't switch off the game's SD-card check (%s). The machine may show GAME VALIDATION ERROR - "
            "UPDATE SD CARD." % e, "warning")
        return f
    return _Overlaid(f, writes) if writes else f


def open_target(image, log=None):
    """The :class:`Target` for any card image: a PAD build, or a card of Stern's or anyone's (a new code version,
    a custom code card, a multi-boot card).  Its quick :class:`Plan` rides along when it is a finished PAD build
    whose original is still here."""
    from ..plugins.stern import spike3
    from ..plugins.stern.ext4 import Ext4Reader
    from . import ssh_card
    log = log or (lambda *a, **k: None)
    if not image or not os.path.isfile(image):
        raise SendError("Pick the card image to send.")
    info = ssh_card.inspect_image(image)
    platform = info.get("platform")
    if platform not in ("stern-spike2", "stern-spike3"):
        raise SendError("This isn't a Stern Spike 2 or Spike 3 card image PAD can send: %s"
                        % (info.get("reason") or "not recognized"))
    with open(image, "rb") as f:
        parts = spike3.parse_partitions(f)
    layout = {p["index"]: (p["start_lba"], p["sectors"], p["ptype"]) for p in parts}
    plan = None
    from ..plugins.stern import engine
    if engine.read_build_manifest(image):
        try:
            plan = open_plan(image, log)
        except SendError as e:
            log("This build can't be sent the quick way (%s); everything on the machine is compared with it."
                % e, "info")
    closers, trees, raw = [], {}, {}
    try:
        if platform == "stern-spike3":
            from ..plugins.stern import spike3_card
            from . import ssh_spike3
            keys = ssh_spike3.key_for(image)
            stack = contextlib.ExitStack()
            closers.append(stack.close)
            ro = stack.enter_context(ssh_spike3.open_rootfs(image, key_source=keys))
            trees[ROOT] = _Tree(Ext4Reader(ro, 0, ro.size), ROOT)
            go = spike3_card.open_games(image, key_source=keys)
            stack.callback(go.close)
            trees[GAMES] = _Tree(Ext4Reader(go, 0, go.size), GAMES)
            for p in parts:
                if p["ptype"] in FAT_TYPES and p["index"] == 1:
                    raw[1] = (p["start_lba"] * 512, p["sectors"] * 512)
            target = Target(image, platform, layout, trees, raw, closers, plan, None, info)
        else:
            from ..plugins.stern import multiimage
            f = open(image, "rb")
            closers.append(f.close)
            if plan is None:                                # a build of PAD's has it off already
                f = _check_switched_off(f, parts, log)
            for p in parts:
                num, ptype = p["index"], p["ptype"]
                off, size = p["start_lba"] * 512, p["sectors"] * 512
                if ptype in FAT_TYPES:
                    raw[num] = (off, size)
                    continue
                if ptype != 0x83:
                    continue
                try:
                    reader = Ext4Reader(f, off, size)
                except Exception:                           # noqa: BLE001 - not ext: left alone
                    continue
                if num == 2:
                    trees[ROOT] = _Tree(reader, ROOT)
                elif num == 3:
                    trees[GAMES] = _Tree(reader, GAMES)
                elif multiimage._images_in(reader, num):
                    # a multi-boot card's other game images: the machine doesn't mount them; the Send does
                    mount = "%s/p%d" % (TEMP_MOUNT, num)
                    trees[mount] = _Tree(reader, mount)
            if ROOT not in trees or GAMES not in trees:
                raise SendError("This card's partitions aren't the usual Spike 2 layout.")
            text = _fstab(trees[ROOT].reader)
            if not any(line.split()[:2] == [b"/dev/mmcblk0p3", b"/games"] for line in text.splitlines()
                       if line.strip() and not line.startswith(b"#")):
                raise SendError("This card doesn't mount its game partition the usual Spike 2 way.")
            target = Target(image, platform, layout, trees, raw, closers, plan, None, info)
            target.parts = {m: int(m.rsplit("/p", 1)[1]) for m in trees if m.startswith(TEMP_MOUNT)}
        target.card_id = plan.card_id if plan is not None else {"name": os.path.basename(image),
                                                               "size": os.path.getsize(image)}
        return target
    except BaseException:
        if plan is not None:
            plan.close()
        for fn in reversed(closers):
            with contextlib.suppress(Exception):
                fn()
        raise


def _gb(sectors):
    return "%.1f GB" % (sectors * 512 / 1e9)


def _menu_conf(target):
    """The entry of the boot menu's conf on *target*, with its tree: on the system partition, or (PAD-2380) on the
    game partition of a Spike 3 card, whose menu lives there.  ``(None, None)``: the image has no PAD menu."""
    trees = getattr(target, "trees", None) or {}
    for mount, path in ((ROOT, TESTCARD_CONF), (GAMES, GAMES_MENU_CONF)):
        tree = trees.get(mount)
        ent = tree.entries.get(path) if tree is not None else None
        if ent and ent[0] == "file":
            return tree, ent
    return None, None


def _has_boot_menu(target):
    """PAD-1543: is *target* a multi-boot image: it carries the boot menu's list of games (and it isn't a test card,
    whose menu runs no game)?"""
    return _menu_conf(target)[1] is not None and not is_test_card(target)


#: a Spike 3 card's /games, its last partition
SPIKE3_GAMES_PART = 6


def check_layout(target, machine_layout, replace_ok=False):
    """Refuse an image the machine's card can't take file by file: those need the card written.

    PAD-1432: on a Spike 2 card only what the Send needs is checked, not where each partition sits: a machine whose
    card was written with a bigger game partition (or an image built with one) still takes a Send.  A partition
    copied whole (the boot partition) must be the same size; the system and game partitions are synced file by file
    into the machine's own, whose free space the Send checks; any other partition the Send syncs (a multi-boot
    card's game images) must be at least as big on the machine; partitions the Send doesn't touch (the extended
    one, /data, /dump) may be anywhere.  Other platforms keep the exact layout, but for the length of a Spike 3 card's
    games partition (PAD-2509): it is the last one and synced file by file, so a card or an image built for a bigger
    SD card differs only there."""
    bad = []
    spike2 = getattr(target, "platform", "") == "stern-spike2"
    spike3 = getattr(target, "platform", "") == "stern-spike3"
    synced = set(getattr(target, "parts", {}).values())
    raw = set(getattr(target, "raw", {}) or ())
    for num, (start, sectors, ptype) in sorted(target.layout.items()):
        have = machine_layout.get(num)
        if have is None:
            bad.append("partition %d is missing" % num)
        elif not spike2:  # parity: dispatch, each era has its own card layout check
            grows = spike3 and num == SPIKE3_GAMES_PART
            if have[0] != start or (ptype not in EXTENDED_TYPES and have[1] != sectors and not grows):
                bad.append("partition %d is placed or sized differently" % num)
        elif num in raw:
            if have[1] != sectors:
                bad.append("partition %d (the boot partition, copied whole) is %s on the machine but %s in the "
                           "image" % (num, _gb(have[1]), _gb(sectors)))
        elif num in synced and have[1] < sectors:
            bad.append("partition %d is %s on the machine, smaller than the image's %s"
                       % (num, _gb(have[1]), _gb(sectors)))
        elif num >= 7 and ptype not in EXTENDED_TYPES and have[1] < sectors:
            # PAD-1543: a store-layout multi-boot card's work partition, where its menu rebuilds at boot the files
            # the card holds as differences from another game's.  Too small for this image's, the menu would
            # start the game with the other game's files in their place and say nothing
            bad.append("partition %d (where the card's menu rebuilds files it holds as differences) is %.0f MB "
                       "on the machine, smaller than the %.0f MB this image needs"
                       % (num, have[1] * 512 / 1e6, sectors * 512 / 1e6))
    extra = sorted(set(machine_layout) - set(target.layout))
    if spike2 and replace_ok and not _has_boot_menu(target):  # parity: only Spike 2 multi-boot cards use partition 7
        # Simon (2026-11-27): a multi-boot card replaced by one game or a test card (the user was asked) - "leave
        # partition 7 unused": the Send never touches a partition the image hasn't
        extra = [n for n in extra if n < 7]
    if extra:
        bad.append("the machine has partition%s %s that the image doesn't"
                   % ("s" if len(extra) > 1 else "", ", ".join(map(str, extra))))
    # PAD-1543 (David sent a multi-boot image to a machine running a one-game card and was told only "partition 7
    # is missing ... write the card instead"): say what the two cards are and what to do
    menu = _has_boot_menu(target)
    missing = sorted(set(target.layout) - set(machine_layout))
    if spike2 and menu and missing:  # parity: a Spike 3 multi-boot menu lives inside its games partition, not in the layout
        sizes = ""
        if 3 in target.layout and 3 in machine_layout:
            sizes = " (its game partition is %s; this image's is %s)" % (_gb(machine_layout[3][1]),
                                                                        _gb(target.layout[3][1]))
        raise SendError("This is a multi-boot image, and the card in the machine isn't laid out for one: partition "
                        "%s is missing%s. Send it from the Network tab (Send an image to the machine...): it asks, then "
                        "lays the machine's card out for it before it sends. Or write this image to the SD card "
                        "once; after that, new builds of it can be sent to the machine."
                        % (", ".join(map(str, missing)), sizes))
    # parity: a Spike 3 multi-boot menu lives inside its games partition, not in the layout
    if spike2 and not menu and extra and not missing and max(extra) >= 7 and not replace_ok:
        raise SendError("The image's partitions don't match the machine's card (%s). If the machine runs a "
                        "multi-boot card, this one-game image can't replace one of its games: build the multi-boot "
                        "image again with this version in it and send that, or send this image from the Network tab "
                        "(Send an image to the machine...) to replace the multi-boot card with this one game."
                        % "; ".join(bad))
    if bad:
        raise SendError("The image's partitions don't match the machine's card (%s), so it can't be sent file by "
                        "file: write the card instead." % "; ".join(bad))


def _protected(platform, target_tree):
    """The machine's remote access (PR #38's files) where the image has none: kept, so the machine can still be
    reached after an update to a card without it."""
    from . import ssh_card
    l = ssh_card.layout(platform)
    keep = set(l["files"].values()) | {l["hook"], l["ssh_dir"]}
    keep = {p for p in keep if target_tree.get(p) is None}
    for p in list(keep):
        d = posixpath.dirname(p)
        while d not in ("/", ""):
            keep.add(d)
            d = posixpath.dirname(d)
    return keep


#: PAD-1543: a multi-boot card's shared store (mkmulticard's store layout): every game's files are hard links to
#: the files of this folder of the game partition, each held once
STORE_DIR = ".blobs"


def store_links(tree, mount):
    """PAD-1543: ``{name: the file it is another name of}`` for a partition of the image that holds a multi-boot
    card's shared store, else ``{}``.  There, one file has several names (the store's, and each game's own); the
    Send sends it once, under the first, and makes the others hard links to it, as they are on the image.  Taken
    as separate files (as a Send did before), a changed file was sent and held once per name, and a file two
    games share, changed in place under one game's name, changed under the other's too."""
    store = posixpath.join(mount, STORE_DIR)
    if (tree.get(store) or ("",))[0] != "dir":
        return {}
    groups = {}
    for path, ino in tree.inos.items():
        groups.setdefault(ino, []).append(path)
    out = {}
    for paths in groups.values():
        if len(paths) < 2:
            continue
        paths.sort(key=lambda p: (not p.startswith(store + "/"), p))
        for p in paths[1:]:
            out[p] = paths[0]
    return out


def store_link_ops(tree, mine, followers, put_paths, ids, differ=()):
    """PAD-1543: the ``hardlink`` ops for *followers* (:func:`store_links`): a name that isn't, on the machine, the
    very file its first name is (*ids*: ``{path: inode}`` there), or whose file the Send writes anew
    (*put_paths*).  A machine that can't say which files are one (*ids* None: its busybox has no stat) had its
    names compared like any file instead, and the ones that *differ* are linked: there a card left with two
    copies of a file keeps them, as nothing can tell."""
    ops = []
    for path, first in sorted(followers.items()):
        m = mine.get(path)
        if m is not None and m[0] == "dir":
            raise SendError("%s is a folder on the machine but not on the image; write the card instead." % path)
        if ids is None:
            if path not in differ:
                continue
        elif (first not in put_paths and m is not None and m[0] == "file"
                and ids.get(path) is not None and ids.get(path) == ids.get(first)):
            continue
        node = tree.entries[path][1]
        ops.append(Op("hardlink", path, target=first, mode=stat.S_IMODE(node["mode"]), uid=node["uid"],
                      gid=node["gid"], stock=None, from_ledger=True))
    return ops


def sync_ops(tree, mine, prefix, protected, own_mounts, hashes_on_machine, log=None, progress=None,
             followers=(), named=None):
    """The ops that make the machine's files under *prefix* (*mine*: its walk) the image's *tree*.  A file the
    same size on both is compared by sha1 (``hashes_on_machine(paths)``), so an unchanged file is never sent.
    *followers* (PAD-1543, :func:`store_links`): names left to :func:`store_link_ops`, never compared or sent.
    *named* (PAD-1754): ``named({path: size})`` -> the files the machine has with the image's bytes as the
    multi-boot card's record says (:func:`untouched_files`: a shared store's by name, a copy-layout card's by its
    trees.json): read on neither side."""
    ops, same_size = [], []
    for path, (kind, node, _sig) in sorted(tree.entries.items()):
        if any(path == m or path.startswith(m + "/") for m in own_mounts if m != prefix):
            continue
        if kind == "file" and path in followers:
            continue
        m = mine.get(path)
        own = dict(mode=stat.S_IMODE(node["mode"]), uid=node["uid"], gid=node["gid"], stock=None, from_ledger=True)
        if kind == "dir":
            if m is None:
                ops.append(Op("mkdir", path, **own))
            elif m[0] != "dir":
                ops.append(Op("delete", path, from_ledger=True))
                ops[-1].cur = ("file",)
                ops.append(Op("mkdir", path, **own))
            continue
        if m is not None and m[0] == "dir":
            if prefix == ROOT:
                raise SendError("%s is a folder on the machine but not on the image; write the card instead." % path)
            # PAD-2380: a Spike 3 menu or test card has links where a one-game card has the game's folders: what is
            # in the folder isn't on the image, so it is deleted below, and the emptied folder with it
            ops.append(Op("delete", path, from_ledger=True))
            ops[-1].cur = ("dir",)
            m = None
        if kind == "symlink":
            t = tree.link(node)
            if m is None or m[0] != "symlink" or m[6] != t:
                ops.append(Op("link", path, target=t, **own))
            continue
        if kind != "file":
            continue
        if m is not None and m[0] == "file" and m[1] == node["size"]:
            same_size.append((path, node, own))
        else:
            ops.append(Op("put", path, node=node, size=node["size"], sha1=None, **own))
    if same_size and named is not None:
        ok = named({p: n["size"] for p, n, _o in same_size})
        if ok:
            def kept(path, own):
                m_mode, m_uid, m_gid = mine[path][3:6]
                return (m_mode == own["mode"] and (m_uid is None or m_uid == own["uid"])
                        and (m_gid is None or m_gid == own["gid"]))
            same_size = [t for t in same_size if not (t[0] in ok and kept(t[0], t[2]))]
    if same_size:
        if log:
            log("Comparing %d file(s) the same size on the machine and the image..." % len(same_size), "info")
        # PAD-1433: the machine hashes its copies in batches, and the bar moves by the bytes hashed.  One call for
        # every file sat the bar at the last partition's 99% for the minutes the machine read gigabytes
        what = "Comparing the %s files" % ("system" if prefix == ROOT else "game" if prefix == GAMES else prefix)
        total_b = sum(n["size"] for _p, n, _o in same_size) or 1
        theirs, done_b, batch, batch_b = {}, 0, [], 0
        if progress:
            progress(0, total_b, what)
        for i, (path, n, _own) in enumerate(same_size):
            batch.append(path)
            batch_b += n["size"]
            if len(batch) >= COMPARE_BATCH_FILES or batch_b >= COMPARE_BATCH_BYTES or i == len(same_size) - 1:
                theirs.update(hashes_on_machine(batch))
                done_b += batch_b
                batch, batch_b = [], 0
                if progress:
                    progress(min(done_b, total_b), total_b, what)
        for path, node, own in same_size:
            digest = tree.sha1(node)
            m_mode, m_uid, m_gid = mine[path][3:6]
            # the card's SFTP server doesn't say who owns a file (None): an owner it doesn't name isn't a difference
            other_owner = ((m_uid is not None and m_uid != own["uid"])
                           or (m_gid is not None and m_gid != own["gid"]))
            if theirs.get(path) != ("file", digest) or m_mode != own["mode"] or other_owner:
                ops.append(Op("put", path, node=node, size=node["size"], sha1=digest, **own))
    for path in sorted(set(mine) - set(tree.entries), key=lambda p: -p.count("/")):
        if path in protected:          # exact paths: a protected folder keeps itself, not what else is in it
            continue
        op = Op("delete", path, from_ledger=True)
        op.cur = ("dir",) if mine[path][0] == "dir" else ("file",)
        ops.append(op)
    for op in ops:
        if op.kind == "put" and op.sha1 is None:
            op.sha1 = tree.sha1(op.node)
    return ops


#: PAD-1715: where codeselect mounts a multi-boot card's game partition when it boots one of its other images (one
#: image's folder bound over /games); select.sh's MULTI, then MULTI_FALLBACK on a read-only system partition
MULTI_MOUNTS = ("/mnt/multi", "/var/volatile/multi")


def games_partition_at(mounts):
    """PAD-1715: where the machine has its WHOLE game partition: /games, or, when the boot menu booted one of a
    multi-boot card's other images (that image's folder bound over /games), where the menu mounted the partition.
    A Send compares the image's game partition with the whole of it: compared with /games it found every other
    image and the shared store missing (21.4 GB to send over a card that had all of it but 27 files)."""
    dev = None
    for d, mp in mounts:
        if mp == GAMES:
            dev = d                         # the last mount at /games is the one in use
    for mp in MULTI_MOUNTS:
        if dev is not None and (dev, mp) in mounts:
            return mp
    return GAMES


def sync(target, machine, log=None, progress=None, cancel=None):
    """The full Send: make every file of the machine's card the image's (apart from its own settings, scores and
    logs), then reboot it.  Returns a summary line."""
    log = log or (lambda *a, **k: None)
    progress = progress or (lambda *a, **k: None)
    cancel = cancel or (lambda: False)

    def check():
        if cancel():
            raise SendError("Send canceled.")

    mounts = machine.mounts()
    on = {mp for _dev, mp in mounts}
    for need in (ROOT, GAMES):
        if need not in on:
            raise SendError("The machine has nothing mounted at %s; it isn't running a Spike card PAD knows." % need)
    trees = dict(target.trees)
    games_at = games_partition_at(mounts)
    games_dev = None
    at_games = [dev for dev, mp in mounts if mp == GAMES]
    if games_at == GAMES and len(at_games) > 1:
        # PAD-2380: a Spike 3 menu binds the chosen game's folder over /games and keeps the whole partition mounted
        # nowhere else: it is mounted once more for the Send
        games_dev, games_at = at_games[0], TEMP_MOUNT + "/games"
        on.add(games_at)
    if games_at != GAMES:
        log("The machine runs one of the card's other games (its folder over %s): the whole game partition, at %s, "
            "is compared." % (GAMES, games_at), "info")
        trees[games_at] = _Tree(trees.pop(GAMES).reader, games_at)
    busy = [num for num in target.parts.values() if any(dev.endswith("p%d" % num) for dev, _mp in mounts)]
    if busy:
        raise SendError("The machine is using its partition %d; switch it to the main game and send again." % busy[0])
    cache = HashCache(machine, log, keep_root=target.platform == "stern-spike2")
    # PAD-1754: a multi-boot card's files, as it was made, need no reading: a shared store's names say their bytes,
    # and a copy-layout card's record (trees.json) says the sha256 of each file of its game trees
    try:
        record = machine.card_record()
    except (SendError, OSError, ValueError):
        record = None
    image_shas = image_recorded_shas(target) if record is not None and record.files else {}
    by_name = [0, 0]

    def named(sizes):
        ok = untouched_files(machine, sizes, record, image_shas)
        by_name[0] += len(ok)
        by_name[1] += sum(sizes[p] for p in ok)
        return ok
    log("Comparing everything on the machine with %s (the image isn't a build of the card the machine runs, so "
        "this reads every file it may need to change%s)." % (
            os.path.basename(target.path),
            "; those as this computer last sent them aren't read first" if cache.sent is not None and cache.sent.files
            else "; those it hashed on an earlier Send and that haven't changed since aren't read again" if cache.files
            else ": a few minutes"), "info")
    mounted, rw, all_ops, temps, walks = [], [], {}, [], {}
    arrivals = Arrivals(machine, temps, cancel)     # PAD-2456: reads what arrives back beside the Send
    shared = {}                             # PAD-1543: {mount: store_links()} of the mounts holding a shared store
    reboot = False
    changed = False
    delta_bytes = 0
    reader = None                           # PAD-2330: reads the files taken to be as last sent, beside the Send
    # PAD-1427 (David: "I'm concerned about letting the game run while we are doing updates and I want to make sure
    # we have a clean isolated update path"): the game is held, the machine's screen saying so, BEFORE the
    # comparison reads the card - nothing of a Send runs beside a game being played
    machine.pause_game()                    # already held when it came through send_image
    progress = _also_on_screen(machine, progress)
    try:
        if games_dev:
            mounted.append(games_at)
            if not machine.mount_dev(games_dev, games_at):
                raise SendError("The machine is running one of its multi-boot card's games, and its whole game "
                                "partition couldn't be opened beside it. Nothing was changed. Restart the machine, "
                                "leave its menu on the screen and send again.")
        for mount, num in sorted(target.parts.items()):
            machine.mount_part(num, mount)
            mounted.append(mount)
        for mount, tree in trees.items():
            check()
            protected = _protected(target.platform, tree) if mount == ROOT else set()
            skip = [m for m in on if m != mount and (m.startswith(mount.rstrip("/") + "/") or mount == ROOT)]
            mine = walks[mount] = machine.walk(mount, skip)
            # PAD-1543: a multi-boot card's shared store: each file once, its other names hard links to it
            followers = store_links(tree, mount) if mount != ROOT else {}
            ids = None
            if followers:
                shared[mount] = followers
                names = sorted(p for p in set(followers) | set(followers.values())
                               if (mine.get(p) or ("",))[0] == "file")
                got = machine.file_ids(names) if names else (0, {})
                ids = None if got is None else {p: v[2] for p, v in got[1].items()}
            ops = sync_ops(tree, mine, mount, protected, skip,
                           lambda paths, expect=mount == GAMES and not followers: cache.hashes(
                               paths, machine.file_sha1s, expect), log, progress,
                           followers if ids is not None else (), named)
            if followers:
                differ = {op.path for op in ops if op.kind == "put" and op.path in followers}
                ops = [op for op in ops if not (op.kind == "put" and op.path in differ)]
                ops += store_link_ops(tree, mine, followers, {op.path for op in ops if op.kind == "put"}, ids,
                                      differ)
            if mount == games_at and not followers:
                ops = take_moves(machine, tree, mine, ops, log)
            if ops:
                all_ops[mount] = ops
        raws = {}
        for num in sorted(target.raw):
            check()
            want = target.raw_sha1(num)
            if machine.raw_sha1(num) != want:
                raws[num] = want
        cache.said(log)
        if by_name[0]:
            log("%d file(s) (%s) of the multi-boot card weren't read: its record says what is in each (a shared "
                "store's by its name), the image has the same, and none has changed since the card was made."
                % (by_name[0], _human(by_name[1])), "info")
        unread = cache.unread({op.path for op in all_ops.get(GAMES, ()) if op.kind == "put"})
        if unread and not all_ops and not raws:
            # PAD-2330: nothing to send, as far as this computer remembers: made sure of before it is said
            wrong = cache.confirm(unread, _Unread(machine, unread, cancel).finish(progress))
            unread = {}
            if wrong:
                all_ops[GAMES] = [_put_op(trees[GAMES], p) for p in wrong]
        cache.save()                            # kept even if the Send stops part way
        n = sum(len(v) for v in all_ops.values())
        if not n and not raws:
            if GAMES in trees:
                cache.remember_sent(trees[GAMES])
            log("The machine already has everything on this image; nothing to send. Its game starts again.",
                "success")
            if machine.game_held():
                machine.resume_game(screen_text("NOTHING TO", "UPDATE", "RESTARTING GAME"))
            return "The machine already has this image."
        # PAD-1435: changed game files are built from 64 KB pieces the machine has anywhere among the files it
        # rewrites (only those are read, as the 1 MiB delta read them), the rest sent
        jobs, programs, running, known = {}, set(), set(), {}
        if unread:
            reader = _Unread(machine, unread, cancel)
            reader.hold = arrivals.busy
            reader.start()
        for mount, ops in all_ops.items():
            if mount == GAMES:
                # PAD-2330: what the last Send left in the files this one changes (or copies, from a shared store)
                known = cache.known({op.path for op in ops if op.kind == "put"} | set(shared.get(mount, ())))
            if mount == ROOT or mount in shared:
                # PAD-1543: nothing of a shared store is changed in place (below), so no pieces job there
                continue
            mine_puts = [op for op in ops if op.kind == "put" and not op.moved]
            has = {op.path for op in mine_puts if (walks[mount].get(op.path) or ("",))[0] == "file"}
            # PAD-2323: its programs change in a copy beside them, one by one: some run through a Send
            mine_programs, mine_running = game_programs(machine, trees[mount], mine_puts, has)
            programs |= mine_programs
            running |= mine_running
            job = pieces_prepare(machine, trees[mount], mount,
                                 [op for op in mine_puts if op.path not in mine_programs],
                                 has - mine_programs, progress, log, known)
            if job is not None:
                jobs[mount] = job
        puts = [op for ops in all_ops.values() for op in ops if op.kind == "put"]
        total = sum(op.size for op in puts) or 1
        picture = picture_of(machine)
        picture.plan([(op.path, op.size) for mount, ops in all_ops.items() for op in
                      sorted((o for o in ops if o.kind == "put"),
                             key=lambda o: mount not in jobs or o.path not in jobs[mount].paths)])
        relinks = sum(op.kind == "hardlink" for v in all_ops.values() for op in v)
        shifted = sum(op.kind == "move" for v in all_ops.values() for op in v)
        log("Sending %d change(s): %d file(s) (%s), %d link(s), %d removal(s)%s%s%s."
            % (n, len(puts), _human(sum(op.size for op in puts)),
               sum(op.kind == "link" for v in all_ops.values() for op in v),
               sum(op.kind == "delete" for v in all_ops.values() for op in v),
               (", %d file(s) moved" % shifted if shifted else ""),
               (", %d name(s) of files the card's games share" % relinks if relinks else ""),
               (", and the boot partition" if raws else "")), "info")
        # the system partition is what the session runs on: its files change by copy and rename, never in place,
        # so its room is checked before anything is touched
        root_puts = [op for op in all_ops.get(ROOT, ()) if op.kind == "put"]
        # PAD-1773: copies an earlier Send left beside system files when it was cut off go first, their room
        # with them (the other system deletes wait to the end: commands the Send runs may need them)
        leftovers = [op.path for op in all_ops.get(ROOT, ()) if op.kind == "delete" and is_send_leftover(op.path)
                     and (walks[ROOT].get(op.path) or ("",))[0] == "file"]
        removable = _check_root_room(machine, root_puts, {op.path: walks[ROOT][op.path][1] for op in root_puts
                                                          if (walks[ROOT].get(op.path) or ("",))[0] == "file"},
                                     freed=sum(walks[ROOT][p][1] for p in leftovers))
        _check_games_room(machine, all_ops, walks, shared, running)
        # the game was held before the comparison: an update, not an edit.  The machine restarts on a new system
        # or game partition or boot files; other changes (a multi-boot card's spare images) restart only its game
        reboot = bool(all_ops.get(ROOT) or all_ops.get(games_at) or raws)
        if reboot:
            machine.stop_game()                 # held already: the game's loop stays frozen until the reboot
        machine.screen_changing()
        changed = True
        for mount in all_ops:
            machine.remount(mount, True)
            rw.append(mount)
        sent = 0
        for mount, ops in all_ops.items():
            tree = trees[mount]
            dels = [(op.path, getattr(op, "cur", None) == ("dir",))
                    for op in sorted((o for o in ops if o.kind == "delete"), key=lambda o: -o.path.count("/"))]
            # game files go first (their room is wanted); system files last, so every command the Send still runs
            # finds the libraries it was built against
            moves = [(op.moved, op.path) for op in ops if op.moved]
            # a folder a moved file is still in goes once the file has left it
            later = [d for d in dels if d[1] and any(old.startswith(d[0] + "/") for old, _new in moves)]
            if dels and mount != ROOT:
                machine.commit([], [], [d for d in dels if d not in later])
            if mount == ROOT and leftovers:
                log("Clearing %d copy(s) an earlier Send left on the system partition (%s)..."
                    % (len(leftovers), _human(sum(walks[ROOT][p][1] for p in leftovers))), "info")
                machine.commit([], [], [(p, False) for p in leftovers])
                dels = [d for d in dels if d[0] not in leftovers]
            for op in sorted((o for o in ops if o.kind == "mkdir"), key=lambda o: o.path.count("/")):
                machine.mkdir(op.path, op.mode, op.uid, op.gid)
            if moves:
                machine.commit(moves, [], later)
                for op in ops:
                    if op.kind == "move" and walks[mount][op.path][3:6] != (op.mode, op.uid, op.gid):
                        machine.set_attrs(op.path, op.mode, op.uid, op.gid)
            job = jobs.get(mount)
            if job is not None and job.ops:
                check()
                log("Updating %d game file(s) (%s) from the pieces the machine has and the parts it doesn't..."
                    % (len(job.ops), _human(sum(op.size for op in job.ops))), "info")
                sent = pieces_run(machine, tree, job, cancel, progress, sent, total, temps, arrivals=arrivals)
            names = {}                          # PAD-1543: {a shared file: its other names}
            for name, first in shared.get(mount, {}).items():
                names.setdefault(first, []).append(name)
            # programs last: the old copy of one that runs keeps its room until the machine restarts
            order = system_order if mount == ROOT else (lambda o: o.path in programs)
            for op in sorted((o for o in ops if o.kind == "put" and (job is None or o.path not in job.paths)),
                             key=order):
                check()
                have = walks[mount].get(op.path)
                if have is not None and have[0] == "file":
                    # the machine has a copy: only its changed blocks go (the game is stopped; a cut-off Send is
                    # finished by the next one, which compares everything again).  Game files change in place
                    # (their programs in a copy renamed over them, PAD-2323: one may be running);
                    # system files in a copy renamed over them (delta_replace: the session runs on those), and so
                    # do a shared store's (PAD-1543: in place, a file changes under every name it has, another
                    # game's among them)
                    step = (lambda done, base=sent: progress(base + done, total, "Updating"))
                    if mount != ROOT:
                        log("Updating %s (%s; only the parts that differ are sent)..." % (op.path, _human(op.size)),
                            "info")
                    if mount == ROOT:
                        # PAD-1874: a copy beside it when there is room, else its old copy removed first
                        delta_bytes += replace_one(machine, tree, op, True, cancel, temps,
                                                   removable=op.path in removable, old=have[1], progress=step,
                                                   log=log)
                    elif mount in shared:
                        delta_bytes += delta_replace(machine, tree, op, cancel, progress=step,
                                                     known=known.get(op.path))
                    else:
                        delta_bytes += games_put(machine, tree, mount, op, programs, running, have[1], cancel, step,
                                                 known.get(op.path))
                    sent += op.size
                    progress(sent, total, "Updating")
                    continue
                tmp = posixpath.join(posixpath.dirname(op.path), "." + posixpath.basename(op.path) + TMP_TAG)
                # PAD-1543: a shared store names a file by what is in it, so a changed file is a NEW one there.
                # The machine's old version is still under the game's own name for it: a copy of that, beside
                # the new file's name, takes only the blocks that differ, then gets the name
                old = next((p for p in sorted(names.get(op.path, ()))
                            if (walks[mount].get(p) or ("",))[0] == "file"), None)
                if old is not None and machine.free(mount) >= op.size + walks[mount][old][1] + SPARE:
                    log("Updating %s (%s; from the machine's %s, only the parts that differ are sent)..."
                        % (op.path, _human(op.size), old), "info")
                    machine.copy(old, tmp)
                    temps.append(tmp)
                    delta_bytes += delta_put(machine, tree, op, cancel, at=tmp, known=known.get(old),
                                             progress=lambda done, base=sent: progress(base + done, total,
                                                                                       "Updating"))
                    machine.commit([(tmp, op.path)], [], [])
                    temps.remove(tmp)
                    sent += op.size
                    progress(sent, total, "Updating")
                    continue
                direct = mount != ROOT and machine.free(mount) < op.size + SPARE
                dest = op.path if direct else tmp
                if direct and machine.free(mount) < op.size + (1 << 20):
                    raise SendError("There isn't room on the machine for %s (%s); write the card instead."
                                    % (op.path, _human(op.size)))
                if not direct:
                    temps.append(tmp)
                log("Uploading %s (%s)..." % (op.path, _human(op.size)), "info")
                base = sent

                def cb(done, _total, base=base, path=op.path):
                    picture.upto(path, done)
                    progress(base + done, total, "Uploading")
                    arrivals.check()
                    if cancel():
                        raise SendError("Send canceled.")
                coming = arrivals.expect(op.path, dest, op.size, op.sha1,
                                         "%s didn't arrive whole on the machine; send again.",
                                         final=None if direct else op.path, digests=lambda: tree.digests(op.node))
                machine.upload(dest, _ChunkFile(tree, op.node, coming), op.size, op.mode, op.uid, op.gid, cb)
                picture.upto(op.path, op.size)
                machine.set_mtime(dest, op.node["mtime"])
                coming.done()
                sent += op.size
                arrivals.settle()
            # PAD-2456: every file of this partition in place before the links to them, and before the next one's
            arrivals.finish(progress)
            if job is not None:
                delta_bytes += job.net
            links = [(op.path, op.target, op.uid, op.gid) for op in ops if op.kind == "link"]
            if links:
                machine.commit([], links, [])
            # PAD-1543: last, when every file they are names of is in place
            hard = [(op.target, op.path) for op in ops if op.kind == "hardlink"]
            if hard:
                check()
                log("Linking %d name(s) to the files the card's games share..." % len(hard), "info")
                machine.hardlink(hard)
            if dels and mount == ROOT:
                machine.commit([], [], dels)
        if reader is not None:
            wrong = cache.confirm(unread, reader.finish(progress))
            if wrong:
                if not reboot:
                    machine.stop_game()
                    reboot = True
                if GAMES not in rw:
                    machine.remount(GAMES, True)
                    rw.append(GAMES)
                again = [_put_op(trees[GAMES], p) for p in wrong]
                delta_bytes += _put_right(machine, trees[GAMES], again, cancel, progress, log)
                all_ops.setdefault(GAMES, []).extend(again)
        for num, want in raws.items():
            check()
            log("Writing the boot partition (%s)..." % _human(target.raw[num][1]), "info")
            machine.raw_write(num, _RawFile(lambda num=num: target.raw_chunks(num)), target.raw[num][1], want)
        machine.sync()
        rec = target.plan.record() if target.plan is not None else {"paths": [], "ranges": {}}
        machine.write_ledger(dict(rec, card=target.card_id, pending=False))
        # PAD-1444: every file it put there was checked on the machine: the next compare needn't read it again
        cache.remember({op.path: op.sha1 for ops in all_ops.values() for op in ops
                        if op.kind in ("put", "move")})
        cache.save(rebooting=reboot)
        if GAMES in trees:
            cache.remember_sent(trees[GAMES])
    except BaseException:
        arrivals.stop(keep=True)
        if temps:
            with contextlib.suppress(Exception):
                machine.remove(temps)
        with contextlib.suppress(Exception):
            machine.screen_stopped(changed)
        raise
    finally:
        arrivals.stop()
        if reader is not None:
            reader.stop()
        for mount in rw:
            with contextlib.suppress(Exception):
                machine.remount(mount, False)
        for mount in mounted:
            with contextlib.suppress(Exception):
                machine.umount_part(mount)
    n = sum(len(v) for v in all_ops.values())
    progress(1, 1, "Finishing")
    if reboot:
        log("Restarting the machine on the new card...", "info")
        machine.reboot()
    else:
        machine.resume_game()
    if delta_bytes:
        log("Of the files the machine already had, only the parts that differ were sent: %s." % _human(delta_bytes),
            "info")
    return "Sent %d change(s)%s to the machine%s." % (
        n, " and its boot partition" if raws else "", "; it is restarting" if reboot else "")


def _also_on_screen(machine, progress):
    """*progress*, also shown on the machine's screen (PAD-1427)."""
    def both(done, total, what=""):
        machine.screen_progress(done, total, what)
        if progress is not None:
            progress(done, total, what)
    return both


#: a PAD TEST CARD (PAD-1279; mkmulticard testcard): its boot menu's conf says testcard=on, and it runs no game
TESTCARD_CONF = "/usr/local/codeselect/images.conf"
#: PAD-2380: the same file on a Spike 3 card, whose menu lives on the game partition
GAMES_MENU_CONF = "/games/pad/images.conf"
_TESTCARD_ON = re.compile(rb"^[ \t]*testcard[ \t]*=[ \t]*on[ \t]*\r?$", re.M)
TESTCARD_ONLY = ("This is a PAD test card, and the machine isn't running one: a Send makes the machine's "
                 "/games what the image has, so its game would be deleted. Write this test card to an SD card "
                 "for that machine; once it runs one, its test card can be sent over the network.")
#: Simon (2026-11-26): "create a card which is only a test card no multiboot (over the network)" - a machine running
#: a PAD multi-boot card may have it replaced by a test card, but only when the user was asked (Send to machine...)
TESTCARD_OVER_MENU = ("This is a PAD test card, and the machine runs a PAD multi-boot card: a Send makes the "
                      "machine's /games what the image has, so its games would be deleted. Send it from the Test "
                      "card tab's Send to machine..., which asks before it replaces the multi-boot card.")


def is_test_card(target):
    """Is *target* a PAD test card image: its menu's conf says testcard=on?"""
    tree, ent = _menu_conf(target)
    if ent is None:
        return False
    try:
        return bool(_TESTCARD_ON.search(bytes(tree.reader.read_file_bytes(ent[1]))))
    except Exception:                                   # noqa: BLE001 - unreadable: not one we know
        return False


def machine_card_kind(machine):
    """What the machine runs: "testcard" (a PAD test card), "menu" (a PAD multi-boot card: the boot menu's list on
    its system partition, or on the game partition of a Spike 3 one) or "game" (a one-game card).  PAD-2380: a
    Spike 3 menu that started a game has that game's folder over /games, which hides the list: two mounts at /games
    say it is a multi-boot card (a test card starts no game)."""
    _rc, text = machine.sh("for f in %s %s; do [ -f $f ] || continue; "
                           "if grep -qE '^[[:space:]]*testcard[[:space:]]*=[[:space:]]*on[[:space:]]*$' $f; then "
                           "echo PAD_TESTCARD; else echo PAD_MENU_CARD; fi; exit 0; done; "
                           "[ \"$(grep -c ' /games ' /proc/mounts)\" -gt 1 ] && echo PAD_MENU_CARD"
                           % (TESTCARD_CONF, GAMES_MENU_CONF), check=False)
    text = text or ""
    return "testcard" if "PAD_TESTCARD" in text else "menu" if "PAD_MENU_CARD" in text else "game"


def check_test_card_target(target, machine, replace_menu_card=False):
    """Simon (2026-11-22): a test card updated over the network.  Sending one to a machine running a GAME card
    would delete the game (a full Send makes /games the image's), so a test card goes only to a machine that runs
    a test card already - or, Simon (2026-11-26), to one running a PAD multi-boot card when *replace_menu_card*
    says the user was asked and said yes."""
    if not is_test_card(target):
        return
    kind = machine_card_kind(machine)
    # Simon (2026-11-27): "whatever they write it must be possible to change it to anything else" - a one-game card
    # too, once the user was asked (replace_question)
    if kind == "testcard" or replace_menu_card:
        return
    raise SendError(TESTCARD_OVER_MENU if kind == "menu" else TESTCARD_ONLY)


def _image_kind(target):
    """"testcard", "menu" (a PAD multi-boot image) or "game"."""
    return "testcard" if is_test_card(target) else "menu" if _has_boot_menu(target) else "game"


_KIND_WORDS = {"testcard": "a PAD test card", "menu": "a PAD multi-boot card", "game": "a one-game card"}


_PART7_STAYS = ("Partition 7, which held them, stays on the card unused, so a multi-boot card can be sent again later "
                "without laying the card out again.")


def replace_question(image, machine, log=None):
    """Simon (2026-11-27): "whatever they write it must be possible to change it to anything else".  The question
    to ask before sending *image* to *machine* when the Send changes what kind of card the machine runs and that
    deletes something or changes its partitions - None when it needs no more than the usual "Send?".  Send it with
    ``replace_menu_card=True`` once the user said yes.  Raises :class:`SendError` when it can't be done at all
    (a multi-boot image that doesn't fit the machine's SD card)."""
    from . import card_relayout
    with open_target(image, log) as target:
        spike2 = getattr(target, "platform", "") == "stern-spike2"
        new = _image_kind(target)
    now = machine_card_kind(machine)
    name = os.path.basename(image)
    keep = ("Its remote access and settings are kept. Only the files that differ are copied; leave the machine "
            "switched on until it is done.")
    # parity: only a Spike 2 multi-boot card has a partition of its own for the other games
    if spike2 and new == "menu" and card_relayout.needs(image, machine.layout()):
        p, _need, _free = card_relayout.survey(machine, image)
        return ("Lay out the machine's card for this multi-boot image (%s)?\n\nThe machine runs %s, which has no "
                "partition 7 for the multi-boot card's other games. The machine restarts twice while its card is "
                "laid out again: %s. What is on the machine now is replaced by the multi-boot card.\n\n%s"
                % (name, _KIND_WORDS[now], p.words(), keep))
    if new == "testcard" and now != "testcard":
        return ("Replace %s on the machine with this test card (%s)?\n\nWhat it runs now is deleted: afterwards the "
                "machine has only the test card.\n\n%s" % (_KIND_WORDS[now], name, keep))
    if new == "game" and now == "menu":
        # parity: only a Spike 2 multi-boot card has a partition of its own for the other games
        after = _PART7_STAYS if spike2 else "To have them again, send the multi-boot card again."
        return ("Replace the multi-boot card on the machine with this one game (%s)?\n\nIts menu and its other "
                "games are deleted. %s\n\n%s" % (name, after, keep))
    return None


def _is_iso(path):
    from .ssh_jjp import is_iso
    return is_iso(path)


def send_image(image, machine, log=None, progress=None, cancel=None, replace_menu_card=False):
    """Send *image* to *machine*: the quick Send when it is a build of the card the machine runs, else the full
    one.  Returns a summary line.  *replace_menu_card*: a test card may replace a PAD multi-boot card (the user
    was asked)."""
    log = log or (lambda *a, **k: None)
    from . import remote_send_jjp
    if remote_send_jjp.is_build(image) or _is_iso(image):
        # PAD-1587: a JJP install ISO: its Send record says what it changed, file by file
        return remote_send_jjp.send_build(image, machine, log, progress, cancel)
    with open_target(image, log) as target:
        check_layout(target, machine.layout(), replace_menu_card)
        check_test_card_target(target, machine, replace_menu_card)
        # PAD-2784: a build of the card the machine runs is compared beside the game, as what it changes says whether
        # the game must be held at all (send()).  Any other image holds it before anything is read
        if target.plan is not None:
            log("Comparing with the machine's card while the game runs...", "info")
            machine.background = True
        else:
            hold(machine, log)
        try:
            if target.plan is not None:
                try:
                    return send(target.plan, machine, log, progress, cancel)
                except NotThisCard as e:
                    log(str(e).split(" Write the card")[0] + "; sending the whole image's differences instead.",
                        "info")
                    hold(machine, log)
            if target.info.get("enabled"):
                from . import pad_ssh_key
                mine = pad_ssh_key.public_line().split()
                if len(mine) < 2 or mine[1] not in target.info.get("public_keys", ""):
                    raise SendError("This image's remote access doesn't let this computer in, so after it the "
                                    "machine couldn't be reached from here again. Build it with Remote access on, "
                                    "on this computer.")
            return sync(target, machine, log, progress, cancel)
        except NoGameRoom as e:
            # PAD-1915: refused before anything changed; the app may offer to grow the game partition
            e.platform = getattr(target, "platform", "")
            with contextlib.suppress(Exception):
                machine.screen_stopped(False)
            raise
        except BaseException:
            # refused before anything changed: the game back (a Send that stopped part way has said so already)
            with contextlib.suppress(Exception):
                machine.screen_stopped(False)
            raise


def grow_offer(machine, err, image):
    """PAD-1915 (a Send told a user "no room" when the SD card had plenty): what to do about a Send refused for
    want of room on the game partition.  -> (question, ""): the SD card has unused room past the card's partitions
    and growing the game partition into it makes the Send fit, so the app asks whether to grow it and send again;
    or (None, words to add to the refusal saying why the card can't simply grow).  Reads the machine; changes
    nothing.  A Spike 2 card only: Spike 3's game partition is laid out and locked differently."""
    from . import testcard_grow as tg
    if err.platform != "stern-spike2":
        return None, " Write the card instead."
    try:
        p, sys_need, sys_free = tg.survey(machine)
    except SendError as e:
        if "already fills" in str(e) or "grown already" in str(e):
            return None, (" The game partition already fills the machine's SD card, so it can't grow: write this "
                          "image to a bigger SD card.")
        return None, " Write the card instead."
    if sys_need > sys_free:
        return None, (" The game partition could grow into the SD card's unused room, but the system partition "
                      "hasn't the %s free that growing it needs. Write the card instead." % _human(sys_need))
    # a grown file system keeps a little of its new room for its own tables
    after = err.free + int(p.gain * 0.97)
    if after < err.need:
        return None, (" Even grown to fill the machine's %s SD card, the game partition would have only %s free. "
                      "Write this image to a bigger SD card." % (_human(p.card * tg.SECTOR), _human(after)))
    return ("This build needs %s free on the machine's game partition, and it has %s.\n\nThe machine's %s SD card "
            "has unused room. Grow the game partition from %s to %s, then send %s? The machine restarts once while "
            "the partition grows (a few minutes). Its games, settings, high scores and remote access are kept."
            % (_human(err.need), _human(err.free), _human(p.card * tg.SECTOR), _human(p.old[3][1] * tg.SECTOR),
               _human(p.p3[1] * tg.SECTOR), os.path.basename(image)), "")


# ===================================================================== the app's run
from .pipeline_base import BasePipeline, PipelineError  # noqa: E402


#: PAD-1433: a Send's own chips in the status bar (it used to borrow the Write build's, and never moved them)
SEND_PHASES = ("Connect", "Compare", "Send", "Finish")
#: the word a Send's progress starts with -> its chip
_PHASE_OF = (("Comparing", 1), ("Updating", 2), ("Uploading", 2), ("Writing", 2), ("Checking", 3),
             ("Finishing", 3))


class SendPipeline(BasePipeline):
    """A Send as one of the app's runs: its log, its progress bar, its Cancel (the Write tab's)."""

    def __init__(self, image, address, log_cb, phase_cb, progress_cb, done_cb, connect_fn=None, backup_keep=None,
                 replace_menu_card=False, grow_first=False, sleep=None, clock=None):
        super().__init__(log_cb, phase_cb, progress_cb, done_cb)
        self.image, self.address = image, address
        self.replace_menu_card = bool(replace_menu_card)
        # PAD-1915: grow the machine's game partition into its SD card's unused room before the Send (the user
        # said yes to grow_offer, the question a Send short of room left behind)
        self.grow_first = bool(grow_first)
        self.grow_offer = None
        self._sleep, self._clock = sleep, clock
        # PAD-1588: the machine's settings backed up before anything is sent (None: the owner turned that off)
        self.backup_keep = backup_keep
        self._connect = connect_fn or connect
        self._phase_now = -1
        self._rate = []
        self.picture = None                             # PAD-2612: the machine that fills beside the bar

    def _connect_logged(self):
        machine = self._connect(self.address)
        machine.log, machine.cancel = self._log, (lambda: self._cancelled)
        return machine

    def _to_phase(self, index):
        if index != self._phase_now:
            self._phase_now = index
            self._rate = []
            self._set_phase(index)

    def _send_progress(self, done, total, what=""):
        """The bar, its chip, and (PAD-1433) for the bytes going to the machine the rate and the time left: over a
        machine's Wi-Fi a big Send takes hours, and the user should see that, not a crawling bar."""
        for word, index in _PHASE_OF:
            if what.startswith(word):
                self._to_phase(index)
                break
        if self._phase_now == 2 and total:
            from .rawdevice import _rate_note
            what = "Sending %s of %s%s" % (_human(done), _human(total), _rate_note(self._rate, done, total))
        self._progress(int(done * 100 / total) if total else 0, 100, what)

    def _run(self):
        self._to_phase(0)
        self.picture = SendMap(emit=self._card_cb)
        self.picture.show()
        self._log("Sending %s to the machine at %s..." % (os.path.basename(self.image), self.address), "info")
        try:
            machine = self._connect(self.address)
        except SendError as e:
            raise PipelineError("Connect", str(e)) from None
        machine.log, machine.cancel = self._log, (lambda: self._cancelled)    # PAD-1436: a reconnect says so
        try:
            if self.backup_keep:
                from . import machine_backups
                machine_backups.before_send(machine, self.backup_keep, self._log)
            from . import remote_send_jjp
            if self.replace_menu_card and not (remote_send_jjp.is_build(self.image) or _is_iso(self.image)):
                # Simon (2026-11-27): a multi-boot image to a card with no partition 7 (the user was asked): the
                # card is laid out for it first, over the network, then sent as any multi-boot card
                from . import card_relayout
                if card_relayout.has_p7(self.image) and 7 not in machine.layout():
                    machine.close()
                    machine = card_relayout.run(self._connect_logged, self.image, self._log, self._send_progress,
                                                lambda: self._cancelled)
            if self.grow_first:
                from . import testcard_grow
                machine, _room = testcard_grow.grow(machine, self._connect_logged, self._log, lambda: self._cancelled,
                                             sleep=self._sleep, clock=self._clock)
            if hasattr(machine, "widen"):
                machine.widen(self._log)
            # PAD-1690: what the machine has stored now, before the Send changes anything
            settings_note = self._settings_note(machine)
            # only when set: a test card replacing a PAD multi-boot card (the Test card tab asked)
            more = {"replace_menu_card": True} if self.replace_menu_card else {}
            machine.picture = self.picture
            summary = send_image(self.image, machine, self._log, self._send_progress, lambda: self._cancelled,
                                 **more)
            self.picture.finish()
        except NoGameRoom as e:
            self.grow_offer, more = grow_offer(machine, e, self.image)
            raise PipelineError("Send", str(e) + more) from None
        except SendError as e:
            raise PipelineError("Send", str(e)) from None
        finally:
            machine.close()
        self._log(summary, "success")
        for text, level in settings_note:
            self._log(text, level)
        self._done(True, summary)

    def _settings_note(self, machine):
        """PAD-1690: the log lines naming the settings this card gives a new default that the machine will keep
        its own value for (changed on it), read off the machine's settings store before the Send.  A Stern card
        only; [] when there is nothing to say or it can't be read (never fails the Send)."""
        from . import remote_send_jjp
        if remote_send_jjp.is_build(self.image) or _is_iso(self.image):
            return []
        try:
            from ..plugins.stern import machine_settings
            got = machine_settings.card_table(self.image)
            if got is None:
                return []
            table, title = got
            store = machine_settings.read_machine_store(machine, title)
            if not store:
                return []
            # the card it was built from: which defaults this build changed
            from ..plugins.stern import engine
            stock = ((engine.read_build_manifest(self.image) or {}).get("stock") or {}).get("path")
            got = machine_settings.card_table(stock) if stock and os.path.isfile(stock) else None
            return machine_settings.describe(machine_settings.compare(table, store, got[0] if got else None))
        except Exception:                                   # noqa: BLE001 - a note, never the Send's failure
            return []
