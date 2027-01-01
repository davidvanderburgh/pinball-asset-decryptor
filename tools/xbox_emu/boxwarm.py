#!/usr/bin/env python3
"""boxwarm.py <command> RIG RUN [ARGS...] - start a boxed game from the state
saved after its last boot when the edits allow it (PAD-2591).  Root.

box.sh calls it on a run with PAD_WARM=1, with $BOX, $BOX_SLOT and the R_*
values of boxrigs.sh in the environment.  The rule is
pinball_decryptor/core/warm_start.py, what a boxed boot is made of is
core/box_warm.py, and this is the rig's half:

  open     before the game: exit 0 = the saved boot still fits this start and
           is ready for boxload.sh.  Exit 1 = boot (the line printed says why).
  watch    beside a boot, started before the game: note every file of the
           build that the game opens, and keep the boot once the game is up
  record   (its second half, beside the game: write down what the boot was of)
  loaded   the game is back: still up in a few seconds, its saved boot is good
           for the next start as well

The saved boot is $R_SAVES/.boot<slot>/ (a dot folder, so not in the list of
saves), one for each rig slot; another game's takes its place:

  state/        boxsave.sh's folder, not packed: img/ files.tar links dirs ...
  prog          a Godot game's program, under a second name
  record.json   written last, and out of the way (record.loading) while it is
                loaded: a half-made one, or one that does not load, is never
                used again

A Godot game is one file with everything in it, read through a table in the
game's memory.  A changed picture or sound the game has not read yet is added
to the end of that file and its line in the saved table is pointed there.
Nothing is ever taken off the end again, since a save the owner made may use it.

Everything here is quiet about its own troubles and ends in a boot.
"""
import collections
import concurrent.futures
import contextlib
import ctypes
import hashlib
import json
import mmap
import os
import platform
import re
import select
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from pinball_decryptor import __version__                               # noqa: E402
from pinball_decryptor.core import box_warm, warm_start                 # noqa: E402

VERSION = 1
#: How long a loaded game must stay up before its save is trusted again.
STAYS_UP_S = 4
BANK_REL = "ccdata/usb.so"               # what plugins/cgc/warm_start.py calls such a bank
#: The game is at rest when it has opened nothing new for this long.
QUIET_S, SETTLE_S = 2.5, 40
SAVE_TRIES = 2
#: What edits may add to a Godot game's file before it is booted afresh.
GROWTH = 1 << 30
#: The game's own table of its files: offset, size, md5 (Godot's PackedFile).
ENTRY = struct.Struct("<QQ16s")


def say(msg):
    print(msg, flush=True)


def _load(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _store(path, what):
    with open(path + ".new", "w", encoding="utf-8", errors="surrogateescape") as f:
        json.dump(what, f)
    os.replace(path + ".new", path)


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except OSError:
        return ""


def _sha(data):
    return hashlib.sha1(data).hexdigest()


def _mark(st):
    return [st.st_size, st.st_mtime_ns, st.st_ino]


def digest_file(path, start=0, length=None):
    h = hashlib.sha1()
    with open(path, "rb", buffering=0) as f:
        f.seek(start)
        left = os.fstat(f.fileno()).st_size - start if length is None else length
        buf = memoryview(bytearray(1 << 20))
        while left > 0:
            n = f.readinto(buf[:min(left, len(buf))])
            if not n:
                break
            h.update(buf[:n])
            left -= n
    return h.hexdigest()


def stamp_file(path, size):
    """Enough of a file to tell a new one from the old, for the words only."""
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for at in sorted({0, max(0, size // 2 - 32768), max(0, size - 65536)}):
            f.seek(at)
            h.update(f.read(65536))
    return h.hexdigest()


# ------------------------------------------------------------- the build
class Build:
    """The files of an unpacked game by their place in it: ``at[place]`` is the
    real path.  *layers*: Pinball Brothers' overlay, the topmost first."""

    def __init__(self, folder, layers=()):
        self.folder, self.at, self.images = folder, {}, {}
        self.over = None                # Alice: a project's files over that disk (PAD-2770), all of them or none
        self.own = {}                   # what prepare keeps there: linked too, but no part of the game
        for top in layers or (folder,):
            image = os.path.join(os.path.dirname(top), "root.img")
            if layers and os.path.isfile(image):
                self.images[os.path.basename(os.path.dirname(top))] = image
                continue
            self._walk(top, bool(layers))
        root = os.path.join(folder, "root.ext4")        # Alice: the whole game is a disk
        if os.path.isfile(root):
            self.at.pop("root.ext4", None)
            self.images["root.ext4"] = root
            self.over = {p: self.at.pop(p) for p in list(self.at) if p.startswith("project/")}

    def _walk(self, top, overlay):
        tops = [("", top)]
        for name in ([] if overlay else sorted(os.listdir(top))):
            p = os.path.join(top, name)
            if os.path.islink(p) and os.path.isdir(p):
                tops.append((name + "/", os.path.realpath(p)))
        for head, base in tops:
            for folder, _dirs, names in os.walk(base):
                rel = os.path.relpath(folder, base)
                rel = head if rel == "." else head + rel.replace(os.sep, "/") + "/"
                for n in names:
                    p = os.path.join(folder, n)
                    if not overlay and box_warm.ours(rel + n):
                        self.own[rel + n] = p
                    elif rel + n not in self.at:
                        try:
                            if stat.S_ISREG(os.lstat(p).st_mode) or os.path.islink(p):
                                self.at[rel + n] = p
                        except OSError:
                            pass


class Digests:
    """What was worked out about files, kept for as long as each is the same
    file (size, time, number)."""

    def __init__(self, root, build):
        self.path = os.path.join(root, "digests", _sha(os.fsencode(build)) + ".json")
        old = _load(self.path) or {}
        self.build = build
        self.old = old.get("files", {}) if old.get("version") == VERSION else {}
        self.new, self.lock = {}, threading.Lock()

    def get(self, path, what, make):
        st = os.stat(path)
        key = what + ":" + path
        was = self.new.get(key) or self.old.get(key)
        if was and was[0] == _mark(st):
            got = was[1]
        else:
            got = make()
        with self.lock:
            self.new[key] = [_mark(st), got]
        return got

    def save(self):
        folder = os.path.dirname(self.path)
        with contextlib.suppress(OSError):
            os.makedirs(folder, exist_ok=True)
            _store(self.path, {"version": VERSION, "build": self.build, "files": {**self.old, **self.new}})
            for n in os.listdir(folder):
                p = os.path.join(folder, n)
                if n.endswith(".json") and not os.path.exists((_load(p) or {}).get("build") or "/nonexistent"):
                    os.unlink(p)


# ------------------------------------------------------------- Godot
class Pack:
    """The files inside a Godot game's program."""

    def __init__(self, path, d):
        self.path = path
        self.head = d.pck_off
        self.flags = [d.version, d.flags]
        self.at = {}                    # name -> (offset in the program, size, md5, flags)
        for e in d.entries:
            name = e["praw"].rstrip(b"\0").decode("utf-8", "surrogateescape")
            self.at[name] = (d.pck_off + d.base + e["ofs"], e["size"], e["md5"], e["flags"])
        self.end = d.pck_off + d.pck_size + 12

    @classmethod
    def read(cls, path):
        """None when *path* is not a Godot program."""
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            if size < 1 << 20:
                return None
            f.seek(-4, 2)
            if f.read(4) not in (b"GDPC", b"GBOF", b"RHBP"):
                return None
        from pinball_decryptor.plugins.bof import pck_directory
        d = pck_directory.read(path)
        return cls(path, d) if d and d.entries else None

    def digests(self, pool):
        """The bytes themselves, not the md5 the directory gives for them."""
        out = {}

        def some(names):
            with open(self.path, "rb") as f:
                for n in names:
                    at, size = self.at[n][:2]
                    f.seek(at)
                    out[n] = _sha(f.read(size))
        names = sorted(self.at, key=lambda n: self.at[n][0])
        list(pool.map(some, [names[i:i + 64] for i in range(0, len(names), 64)]))
        return out


def find_entries(img_dir, wanted):
    """Where the saved game's memory holds each file's line of its table:
    ``{name: [pages file, offset]}`` for the ones found exactly once.
    *wanted*: ``{name: (offset, size, md5)}``."""
    import numpy as np
    if not wanted:
        return {}
    names = sorted(wanted, key=lambda n: wanted[n][0])
    ats = np.array([wanted[n][0] for n in names], dtype=np.uint64)
    by = {ENTRY.pack(*wanted[n][:3]): n for n in names}
    hits = collections.defaultdict(list)
    for img in sorted(os.listdir(img_dir)):
        if not re.match(r"pages-\d+\.img$", img) or not os.path.getsize(os.path.join(img_dir, img)):
            continue
        with open(os.path.join(img_dir, img), "rb") as f, \
                mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            step = 64 << 20
            for start in range(0, len(m), step):
                a = np.frombuffer(m[start:start + step + 32], dtype=np.uint64, count=(min(len(m) - start, step + 32)) // 8)
                near = np.nonzero((a >= ats[0]) & (a <= ats[-1]))[0]
                near = near[near < step // 8]
                if not len(near):
                    continue
                v = a[near]
                i = np.minimum(np.searchsorted(ats, v), len(ats) - 1)
                for k in near[ats[i] == v].tolist():
                    pos = start + k * 8
                    n = by.get(m[pos:pos + 32])
                    if n is not None:
                        hits[n].append([img, pos])
    return {n: h[0] for n, h in hits.items() if len(h) == 1}


def pack_reads(log):
    """The places in its program a Godot game has gone to (boxgodot.c); None
    when there were too many to note."""
    with open(log, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        n = struct.unpack("<QQ", f.read(16))[1]
        if n >= size // 8 - 2:
            return None
        return set(struct.unpack("<%dQ" % n, f.read(8 * n)))


# ------------------------------------------------------------- the watcher
class Watcher(threading.Thread):
    """Which of *inos* (numbers of files on *disk*) does anything but us open?
    With *overlay*, which files under that folder of the box."""

    OPEN, ADD_FILESYSTEM = 0x20, 0x101
    CLOEXEC, NONBLOCK, NO_LIMITS, WITH_FID = 1, 2, 0x30, 0x200

    def __init__(self, disk=None, inos=None, overlay=None, under=None, box=None):
        super().__init__(daemon=True)
        self.inos, self.under, self.box = inos, under, box
        self.seen, self.last, self.lost, self.stop = set(), time.monotonic(), False, False
        self.ns = os.readlink("/proc/self/ns/pid")
        libc = ctypes.CDLL(None, use_errno=True)
        flags = self.CLOEXEC | self.NONBLOCK | self.NO_LIMITS | (0 if overlay else self.WITH_FID)
        self.fd = libc.fanotify_init(ctypes.c_uint(flags), ctypes.c_uint(
            os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOATIME))
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "fanotify_init")
        if libc.fanotify_mark(self.fd, ctypes.c_uint(self.ADD_FILESYSTEM), ctypes.c_uint64(self.OPEN),
                              ctypes.c_int(-100), os.fsencode(overlay or disk)):
            raise OSError(ctypes.get_errno(), "fanotify_mark")
        self.start()

    def _ours(self, pid):
        """An open from outside the box?  One nobody can tell counts as the game's."""
        if pid == os.getpid():
            return True
        try:
            ns = os.readlink("/proc/%d/ns/pid" % pid)
        except OSError:
            return False
        return ns == self.ns or bool(self.box() and ns != self.box())

    def run(self):
        while not self.stop:
            if select.select([self.fd], [], [], 0.2)[0]:
                self.drain()

    def drain(self):
        while True:
            try:
                data = os.read(self.fd, 1 << 16)
            except BlockingIOError:
                return
            except OSError:
                self.lost = True
                return
            pos = 0
            while pos < len(data):
                n, _v, _r, _head, mask, fd, pid = struct.unpack_from("<IBBHQii", data, pos)
                if mask & 0x4000:               # the queue ran over
                    self.lost = True
                elif self.under is None:
                    # an info record: type, pad, length; the disk's id; the handle
                    ino = struct.unpack_from("<I", data, pos + 24 + 4 + 8 + 8)[0]
                    if ino in self.inos and ino not in self.seen and not self._ours(pid):
                        self._saw(ino)
                elif fd >= 0:
                    try:
                        path = os.readlink("/proc/self/fd/%d" % fd)
                    except OSError:
                        path = ""
                    os.close(fd)
                    _, found, rel = path.partition(self.under + "/")
                    if found and rel not in self.seen and not self._ours(pid):
                        self._saw(rel)
                pos += n

    def _saw(self, what):
        self.seen.add(what)
        self.last = time.monotonic()


# ------------------------------------------------------------- the rig
class Rig:
    def __init__(self, rig, run, args):
        env = os.environ
        self.rig, self.run, self.args = rig, run, args
        self.ns, self._ns = os.readlink("/proc/self/ns/pid"), ""
        self.box, self.slot, self.root = env["BOX"], env["BOX_SLOT"], env["R_ROOT"]
        self.rigs = [r for r in env["R_RIGS"].split("\n") if r]
        self.caches = [c for c in env["R_CACHE"].split("\n") if c]
        self.boot = os.path.join(env["R_SAVES"], ".boot" + self.slot)
        self.state = os.path.join(self.boot, "state")
        self.record = os.path.join(self.boot, "record.json")
        self.aside = os.path.join(self.boot, "record.loading")
        self.pin = os.path.join(self.boot, "prog")
        self.bank_pin = os.path.join(self.boot, "bank")
        self.pool = concurrent.futures.ThreadPoolExecutor(min(6, os.cpu_count() or 2))

    def look(self):
        """Which build this start is of, and what is in it."""
        rig, args = self.rig, self.args
        self.overlay = rig == "pbio"
        self.program = ""               # bof: the one file the game runs from, in the cache itself
        first = args[0] if args else ""
        if rig == "bof":
            self.program = first
            folder = os.path.dirname(first)
        else:
            folder = first if first.startswith("/") else next(
                (p for p in (os.path.join(c, first) for c in self.caches) if os.path.isdir(p)), first)
        if not first or not os.path.isdir(folder):
            raise ValueError("no build")
        self.folder = os.path.realpath(folder)
        layers = [ln for ln in _text(os.path.join(folder, "layers")).splitlines() if ln] if self.overlay else ()
        self.build = Build(self.folder, layers)
        self.digests = Digests(self.root, self.folder)
        self.pack = self.pack_place = None
        self.appended = {}
        self.nvr = None
        for place, path in self.build.at.items():
            if not box_warm.media(place) and os.path.getsize(path) > 100 << 20:
                self.pack = Pack.read(path)
                if self.pack:
                    self.pack_place = place
                    break

    # -- what this boot is made of ------------------------------------------
    def facts(self):
        tools = os.path.join(self.box, "pad", "tools") + "/"
        env = {k: v.replace(os.path.dirname(HERE) + "/", tools) for k, v in os.environ.items()}
        opts, self.special = box_warm.options(env)
        # (not the build: its name is the update's, another one after an edit)
        tools = hashlib.sha1()
        top = os.path.join(self.box, "pad")
        for folder, dirs, names in os.walk(top):
            dirs.sort()
            for n in sorted(names):
                p = os.path.join(folder, n)
                if os.path.isfile(p):
                    tools.update(os.fsencode(os.path.relpath(p, top)) + b"\0" + digest_file(p).encode())
        return {
            "app": [[__version__, VERSION], "the app was updated"],
            "emulator": [[tools.hexdigest(), self.rig, self.run], "the emulator itself changed"],
            "linux": [[platform.release(), _sha(_text("/var/lib/dpkg/status").encode("utf-8", "replace"))],
                      "PAD's Linux part was updated"],
            "options": [_sha(json.dumps([[os.path.basename(a) for a in self.args[1:]], opts], sort_keys=True).encode()),
                        "it is started with other options"],
        }

    def files(self, kinds, unknown=warm_start.FROZEN):
        """``{place: File}``.  *kinds* ``{place: kind}``: only a FROZEN file is
        read whole; the ones *kinds* does not have are *unknown* (a function
        of the place, or a kind)."""
        def one(item):
            place, path = item
            k = kinds.get(place) or (unknown(place) if callable(unknown) else unknown)
            w = box_warm.what(place)
            if os.path.islink(path):
                return place, warm_start.File(k, 0, os.readlink(path), w, None)
            size = os.path.getsize(path)
            if k == warm_start.SWAP:
                return place, warm_start.File(*self.digests.get(path, "bank", lambda: self.bank_look(path)[0]))
            if k == warm_start.FROZEN:
                return place, warm_start.File(k, size, self.digests.get(path, "sha", lambda: digest_file(path)), w, None)
            return place, warm_start.File(k, size, None, w, self.digests.get(path, "stamp", lambda: stamp_file(path, size)))
        out = dict(self.pool.map(one, [i for i in self.build.at.items() if i[0] != self.pack_place], chunksize=32))
        for name, path in self.build.images.items():
            st = os.stat(path)
            out["disk/" + name] = warm_start.File(warm_start.FROZEN, st.st_size, str(st.st_mtime_ns), "game file", None)
        if self.build.over is not None:
            over = [[p, self.digests.get(f, "sha", lambda f=f: digest_file(f))] for p, f in sorted(self.build.over.items())]
            out["disk/project"] = warm_start.File(warm_start.FROZEN, len(over), _sha(json.dumps(over).encode()),
                                                  "game file", None)
        if self.pack:
            p = self.pack
            out["program"] = warm_start.File(warm_start.FROZEN, p.head, [p.flags, self.digests.get(
                p.path, "head", lambda: digest_file(p.path, 0, p.head))], "game file", None)
            sums = self.digests.get(p.path, "pack", lambda: p.digests(self.pool))
            for name, (_at, size, _md5, flags) in p.at.items():
                k = kinds.get("pack:" + name) or unknown
                k = k("pack:" + name) if callable(k) else k
                out["pack:" + name] = warm_start.File(
                    k, size, [sums[name], flags] if k == warm_start.FROZEN else flags, box_warm.what(name), sums[name])
        return out

    # -- a sound bank the game holds in memory (Pedretti) ---------------------
    def bank_look(self, path):
        """``(File, {sound: how many of them})``."""
        from pinball_decryptor.plugins.cgc import warm_start as cgc
        got, keys = cgc.look(path, BANK_REL)
        return got, dict(collections.Counter(keys))

    def put_sounds(self, rec, place, new):
        """Write the sounds that differ into the saved boot.  Words when it cannot be."""
        from pinball_decryptor.core import criu_swap
        from pinball_decryptor.plugins.cgc import warm_start as cgc
        path, index = self.build.at[place], rec["index"]
        try:
            swaps = cgc.swaps(self.bank_pin, path, BANK_REL)
            if swaps:
                criu_swap.put(os.path.join(self.state, "img"), swaps, lambda old, n: index.get(cgc.key(old), 0) > n,
                              lambda data: cgc.key(data) in index, what="sound", late=False)
        except criu_swap.Refused as e:
            return str(e)
        os.unlink(self.bank_pin)
        os.link(path, self.bank_pin)
        rec["files"][place], rec["index"] = list(new), self.bank_look(path)[1]
        return ""

    # -- settings and scores -------------------------------------------------
    def settings(self, path, data=None):
        """The digest of a file that holds counters too (Pinball Brothers'
        ``<title>.nvr``), else None."""
        if not path.endswith(".nvr"):
            return None
        if self.nvr is None:
            self.nvr = set()
            for place, at in self.build.at.items():
                if place.endswith("/pinprog"):
                    with open(at, "rb") as f:
                        self.nvr = set(box_warm.symbols(f.read(), box_warm.NVR_COUNTERS))
        if data is None:
            with open(path, "rb") as f:
                data = f.read()
        return _sha(box_warm.nvr_settings(data, self.nvr))

    def kept_now(self, folders):
        out = {}
        for folder in folders:
            for f, _dirs, names in os.walk(folder):
                for n in names:
                    p = os.path.join(f, n)
                    if not box_warm.noise(os.path.relpath(p, folder)) and os.path.isfile(p) and not os.path.islink(p):
                        out[p] = self.settings(p) or digest_file(p)
        return out

    def kept_saved(self, folders):
        out = {}
        with tarfile.open(os.path.join(self.state, "files.tar"), errors="surrogateescape") as t:
            for m in t:
                p = "/" + m.name
                for folder in folders:
                    if m.isfile() and p.startswith(folder + "/") and not box_warm.noise(os.path.relpath(p, folder)):
                        data = t.extractfile(m).read()
                        out[p] = self.settings(p, data) or _sha(data)
        return out

    # -- a start ---------------------------------------------------------------
    def open(self):
        rec = _load(self.record)
        facts = self.facts()
        if self.special:
            return 1                    # (such a run is not a boot after an edit)
        if not rec:
            say("Booting: %s." % warm_start.decide(None, {}, {}, {}).reason)
            return 1
        kinds = {k: v[0] for k, v in rec["files"].items()}
        reads = set(rec.get("reads") or ())

        def unknown(place):
            # a file the update adds: under Pinball Brothers' overlay it may stand
            # in for one of the machine's own disk
            return box_warm.kind(place, place in reads) if self.overlay else warm_start.FROZEN
        files = self.files(kinds, unknown)
        self.digests.save()
        if not box_warm.same_game(rec["files"], files):
            say("Booting: another game was played last.")
            return 1
        kept = self.kept_now(rec["kept"])
        got = warm_start.decide(rec, facts, files, {"store": _sha(json.dumps(sorted(kept.items())).encode())})
        if os.environ.get("BOXWARM_DEBUG"):
            was = {k: warm_start.File(*v) for k, v in rec["files"].items()}
            say("  files: %s" % [k for k in sorted(set(was) | set(files)) if was.get(k) != files.get(k)][:8])
            say("  kept: %s" % [k for k in sorted(set(kept) | set(rec["store"])) if kept.get(k) != rec["store"].get(k)][:8])
        if got.load:
            why = self.ready(rec, files, got.swap)
            if why:
                got = got._replace(load=False, reason=why)
        if not got.load:
            say("Booting: %s." % got.reason)
            return 1
        say("Starting from the saved boot: %s." % got.reason)
        return 0

    def ready(self, rec, files, swap=()):
        """Make the saved boot one of this build; words when it cannot be."""
        links = []
        for run, place in rec["links"]:
            if place == self.pack_place:
                links.append((run, self.pin))
            elif place in self.build.at:
                links.append((run, self.build.at[place]))
            elif place in self.build.own:
                links.append((run, self.build.own[place]))
            elif not box_warm.ours(place):
                return "a game file changed"
        lower = []
        if self.overlay:
            upper = os.path.join(self.rigs[0], "upper")
            for d in rec["lower"]:
                if not os.path.isdir(d):
                    os.makedirs(d)
            for place, f in files.items():
                path, was = self.build.at.get(place), rec["real"].get(place)
                if path and not (was and os.path.isfile(was[0]) and _mark(os.stat(was[0])) == was[1]):
                    lower.append((os.path.join(upper, place), path))
        patches, blob = [], []
        if self.pack:
            pin = os.stat(self.pin)
            if self.program and (not os.path.isfile(rec["program"]) or os.stat(rec["program"]).st_ino != pin.st_ino):
                return "the game it was made with is no longer unpacked"
            if pin.st_size < rec["pack_size"]:
                return "the saved boot could not be read"
            patches, blob = self.entries(rec, files)
            if pin.st_size + sum(len(b) for _m, b in blob) - rec["pack_size"] > GROWTH:
                return "there have been many edits since it was made"
        # from here on a failure must not leave a record behind
        os.replace(self.record, self.aside)
        for place in swap:
            why = self.put_sounds(rec, place, files[place])
            if why:
                return why
        if blob:
            self.append(rec, blob)
        self.patch(rec, patches)
        rec["appended"] = self.appended
        _store(self.aside, rec)
        with open(os.path.join(self.state, "links"), "w", encoding="utf-8", errors="surrogateescape") as f:
            f.writelines("%s\t%s\n" % x for x in links + lower)
        with open(os.path.join(self.state, "build"), "w", encoding="utf-8") as f:
            f.write(self.args[0] + "\n")
        return ""

    def entries(self, rec, files):
        """What each line of the frozen game's table has to say, and the bytes
        its program does not have yet."""
        self.appended = dict(rec.get("appended") or {})
        patches, blob, coming = [], [], {}
        with open(self.pack.path, "rb") as f:
            for name, (img, pos) in rec["places"].items():
                at, size, md5, sha = rec["pack"][name]
                now = files["pack:" + name]
                if now.stamp != sha:
                    here = self.pack.at[name]
                    key = "%s:%d" % (now.stamp, now.size)
                    if key not in self.appended and key not in coming:
                        f.seek(here[0])
                        coming[key] = f.read(here[1])
                        blob.append((key, coming[key]))
                    at, size, md5 = key, now.size, here[2].hex()
                patches.append((img, pos, at, size, md5))
        return patches, blob

    def append(self, rec, blob):
        before = os.stat(self.pin)
        with open(self.pin, "r+b") as f:
            end = f.seek(0, 2)
            for key, data in blob:
                end += -end % 32
                f.seek(end)
                f.write(data)
                self.appended[key] = end
                end += len(data)
            f.seek(end)
            f.write(struct.pack("<Q", end - rec["pack_head"]) + rec["pack_magic"].encode("latin-1"))
        os.utime(self.pin, ns=(before.st_atime_ns, before.st_mtime_ns))

    def patch(self, rec, patches):
        by = collections.defaultdict(list)
        for img, pos, at, size, md5 in patches:
            by[img].append((pos, ENTRY.pack(self.appended[at] if isinstance(at, str) else at, size, bytes.fromhex(md5))))
        for img, todo in by.items():
            with open(os.path.join(self.state, "img", img), "r+b") as f, mmap.mmap(f.fileno(), 0) as m:
                for pos, data in todo:
                    if m[pos:pos + 32] != data:
                        m[pos:pos + 32] = data

    # -- a boot ------------------------------------------------------------------
    def box_pid(self):
        pid = _text(os.path.join(self.box, "game.pid")).strip()
        return int(pid) if pid.isdigit() else 0

    def box_ns(self):
        if not self._ns:
            with contextlib.suppress(OSError):
                ns = os.readlink("/proc/%d/ns/pid" % self.box_pid())
                # its first process starts out in our namespace's box.sh
                self._ns = ns if ns != self.ns else ""
        return self._ns

    def alive(self):
        pid = self.box_pid()
        return bool(pid) and os.path.isdir("/proc/%d" % pid)

    def logs(self):
        """{the rig's switch log: how long it is}."""
        name = box_warm.PRESSES.get(self.rig, ("",))[0]
        out = {}
        for r in self.rigs if name else ():
            with contextlib.suppress(OSError):
                p = os.path.join(r, name)
                out[p] = os.path.getsize(p)
        return out

    def pressed(self, since):
        """Has a switch been pressed since the logs were as long as that?"""
        text = ""
        for p, at in self.logs().items():
            with open(p, "rb") as f:
                f.seek(since.get(p, 0))
                text += f.read().decode("utf-8", "replace") + "\n"
        return os.path.exists(os.path.join(self.box, "pressed")) or bool(box_warm.presses(self.rig, text))

    def watch(self):
        """Exit 0: the boot was saved (what is left goes on beside the game)."""
        facts = self.facts()
        shutil.rmtree(self.boot, ignore_errors=True)
        if self.special:
            return 1
        by_ino = {}
        for place, path in self.build.at.items():
            by_ino.setdefault(os.stat(path).st_ino, []).append(place)
        rc = os.path.join(self.box, "rc")
        ready = os.path.join(self.box, "watching")
        if self.overlay:
            open(ready, "w").close()
            mounted = os.path.join(self.box, "overlay")
            end = time.monotonic() + 60
            while not os.path.exists(mounted):
                if time.monotonic() > end or os.path.exists(rc):
                    return 1
                time.sleep(0.02)
            under = os.path.join(self.rigs[0], "root")
            w = Watcher(overlay="/proc/%d/root%s" % (self.box_pid(), under), under=under, box=self.box_ns)
            open(mounted + ".ok", "w").close()
        else:
            w = Watcher(disk=self.root, inos=by_ino, box=self.box_ns)
            open(ready, "w").close()
        end = time.monotonic() + 900
        while not os.path.exists(rc):
            if time.monotonic() > end or not os.path.isdir(self.box):
                return 1
            time.sleep(0.05)
        if _text(rc).strip() != "0":
            return 1
        since = self.logs()
        log = os.path.join(self.box, "pack.log")
        end, n = time.monotonic() + SETTLE_S, 0
        while time.monotonic() < end and time.monotonic() - w.last < QUIET_S:
            time.sleep(0.1)
            if self.pack:
                now = len(pack_reads(log) or ())
                if now != n:
                    n, w.last = now, time.monotonic()
            if not self.alive():
                return 1
        if self.pressed(since):
            say("A game was started before this boot could be saved: the next start boots again.")
            return 1
        for again in range(SAVE_TRIES):
            got = subprocess.run(["bash", os.path.join(HERE, "boxsave.sh"), self.rig, "boot"],
                                 env=dict(os.environ, BOX_RAW=self.state), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if got.returncode == 0 or not self.alive():
                break
            time.sleep(1)
        if got.returncode:
            for line in got.stdout.decode("utf-8", "replace").splitlines()[-4:]:
                say("  " + line)
            say("This boot could not be saved: the next start boots again.")
            return 1
        w.drain()
        if w.lost:
            say("This boot could not be saved: the next start boots again.")
            return 1
        if self.pressed(since):
            shutil.rmtree(self.boot, ignore_errors=True)
            say("A game was started while this boot was being saved: the next start boots again.")
            return 1
        reads = sorted(w.seen) if self.overlay else sorted(p for i in w.seen for p in by_ino[i])
        w.stop = True
        packed = pack_reads(log) if self.pack else ()
        say("Saved this boot: the next start skips it if the edit allows.")
        # the rest is reading: beside the game
        _store(os.path.join(self.boot, "pending.json"), [facts, reads, None if packed is None else sorted(packed)])
        with open(os.path.join(self.box, "record.log"), "w") as f:
            subprocess.Popen(["nice", sys.executable, os.path.abspath(__file__), "record", self.rig, self.run, *self.args],
                             stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True)
        return 0

    def finish(self):
        pending = os.path.join(self.boot, "pending.json")
        facts, reads, packed = _load(pending)
        os.unlink(pending)
        self.write(facts, reads, None if packed is None else set(packed))
        return 0

    def write(self, facts, reads, packed):
        """The record of the boot just saved."""
        env = {k: v for k, _, v in (ln.partition(" ") for ln in _text(os.path.join(self.state, "restore.env")).splitlines())}
        read = set(reads)
        pairs = [ln.rstrip("\n").split("\t") for ln in _text(os.path.join(self.state, "links")).splitlines() if ln]
        by_ino, links = collections.defaultdict(list), []
        for place, path in [*self.build.at.items(), *self.build.own.items()]:
            by_ino[os.stat(path).st_ino].append(place)
        foreign = []
        for run, c in pairs:            # (two builds may share a file: its number tells, not its path)
            same = by_ino.get(os.stat(c).st_ino, ())
            same = [p for p in same if run.endswith("/" + p)] or same
            if same:
                links.append([run, same[0]])
            else:
                foreign.append((run, c))
        # (a maker with two rigs: the other one's folder may still hold the game played there before)
        mine = [r for r in self.rigs if any(run.startswith(r + "/") for run, _ in links)]
        for run, c in foreign:
            if not mine or not any(run.startswith(r + "/") and r not in mine for r in self.rigs):
                say("not kept: %s is another build's" % c)
                return
        linked = {place for _run, place in links}
        kinds = {place: box_warm.kind(place, place in read, self.overlay or place in linked) for place in self.build.at}
        rec_pack, places = {}, {}
        if self.pack:
            p = self.pack
            late = {n: e for n, e in p.at.items()
                    if packed is not None and e[0] not in packed and e[1] and box_warm.media(n)}
            starts = collections.Counter(e[0] for e in p.at.values())
            late = {n: e for n, e in late.items() if starts[e[0]] == 1}
            # the reads have to be this file's own places, or the log is no guide
            if packed is None or not any(e[0] in packed for e in p.at.values()):
                late = {}
            places = find_entries(os.path.join(self.state, "img"), late)
            for n in p.at:
                kinds["pack:" + n] = warm_start.LATE if n in places else warm_start.FROZEN
        bank = box_warm.BANKS.get(self.rig)
        if bank in kinds:
            kinds[bank] = warm_start.SWAP
        files = self.files(kinds)
        self.digests.save()
        folders = ["/" + d for d in _text(os.path.join(self.state, "dirs")).splitlines()]
        folders = [d for d in folders if d not in self.rigs and not (d + "/").startswith(self.box + "/")]
        store = self.kept_saved(folders)
        rec = warm_start.make_record(facts, files, {"store": _sha(json.dumps(sorted(store.items())).encode())})
        rec.update(kept=folders, store=store, links=links, build=env.get("build", ""))
        if bank in kinds:
            os.link(self.build.at[bank], self.bank_pin)
            rec["index"] = self.bank_look(self.build.at[bank])[1]
        if self.overlay:
            rec["reads"] = [r for r in reads if r.startswith("game/")]
            rec["lower"] = [ln for ln in _text(os.path.join(self.folder, "layers")).splitlines() if ln]
            rec["real"] = {k: [p, _mark(os.stat(p))] for k, p in self.build.at.items() if os.path.isfile(p)}
        if self.pack:
            p = self.pack
            os.link(p.path, self.pin)
            with open(p.path, "rb") as f:
                f.seek(p.end - 4)
                magic = f.read(4).decode("latin-1")
            for n in places:
                at, size, md5, _flags = p.at[n]
                rec_pack[n] = [at, size, md5.hex(), files["pack:" + n].stamp]
            rec.update(pack=rec_pack, places=places, program=p.path, pack_size=os.path.getsize(p.path),
                       pack_head=p.head, pack_magic=magic, appended={})
        _store(self.record, rec)

    def loaded(self):
        end = time.time() + STAYS_UP_S
        while time.time() < end:
            if not self.alive():
                return 1
            time.sleep(0.25)
        if os.path.exists(self.aside) and not os.path.exists(self.record):
            os.replace(self.aside, self.record)
        return 0


def main(argv):
    cmd = argv[0]
    try:
        r = Rig(argv[1], argv[2], argv[3:])
        if cmd != "loaded":
            r.look()
        return {"open": r.open, "watch": r.watch, "record": r.finish, "loaded": r.loaded}[cmd]()
    except Exception as e:                                         # noqa: BLE001
        if cmd == "record" or os.environ.get("BOXWARM_DEBUG"):
            import traceback
            traceback.print_exc()
        if cmd == "open":
            say("Booting: the saved boot was skipped (%s: %s)." % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
