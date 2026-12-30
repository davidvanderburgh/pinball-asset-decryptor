#!/usr/bin/env python3
"""recover.py - `extract` for the multi-boot builders (PAD-2699): the games of a finished multi-boot written back out
as files of their own, the way mkmulticard.py, mks3multi.py and mkjjpmulti.py do it (PAD-2148, PAD-2698).

A builder says which games it can write (`Game`, whose `why` is the reason it can't) and hands over a function that
writes one.  Here is what is the same for all of them: the names, the room, nothing ever written over, no half file left
behind, and the lines the Multi-boot tab reads:

    [extract] image N: PATH        one for each game
    [extract] media: DIR           the menu's own pictures and sounds
    [extract] done: N image(s)
"""
import collections
import contextlib
import gzip
import os
import re
import shutil
import signal
import sys
import tarfile
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import mkmulticard as mkc                                           # noqa: E402
from mkmulticard import PROGRESS, Refused, say                      # noqa: E402

ROOM_SLACK = 64 << 20
BROKEN = (EOFError, zlib.error, zipfile.BadZipFile, gzip.BadGzipFile, tarfile.TarError)     # what a damaged file raises

#: one game of the multi-boot.  *name*: the file it was built from; *size*: about what it takes; *why*: why it can't be
#: written out, None when it can
Game = collections.namedtuple("Game", "index name size why")


def add_flags(s):
    s.add_argument("--out-dir", required=True, help="the folder the games are written into")
    s.add_argument("--image", action="append", type=int, default=[], metavar="N",
                   help="only game N, counted from 0 (default: every game that can be written)")
    s.add_argument("--media-out", help="a folder for the menu's own pictures and sounds")


def name_from(source, ext, other):
    """The name a game's file had, from the path its build recorded (a Windows one may be read on Linux); *other*
    when there is none, or it isn't a plain *ext* file's name.  *ext*: ".pkg", or several with the usual one first"""
    exts = (ext,) if isinstance(ext, str) else tuple(ext)
    base = re.split(r"[\\/]", source or "")[-1].strip()
    if base.lower().endswith(exts) and base[0] != "." and not re.search(r'[\x00-\x1f<>:"|?*]', base):
        return base
    return re.sub(r"[^A-Za-z0-9._-]+", "-", other).strip("-") + exts[0]


def places(out_dir, games):
    """{index: path}.  A maker's machine goes by the file's exact name, so a name is never changed: when two games had
    the same one, or a file has it already, the game goes into a folder of its own."""
    names = collections.Counter(g.name.lower() for g in games)
    out = {}
    for g in games:
        p, n = os.path.join(out_dir, g.name), 1
        if names[g.name.lower()] > 1:
            p = os.path.join(out_dir, "Game %d" % (g.index + 1), g.name)
        while os.path.exists(p):
            n += 1
            p = os.path.join(out_dir, "Game %d%s" % (g.index + 1, "" if n == 2 else " (%d)" % (n - 1)), g.name)
        out[g.index] = p
    return out


@contextlib.contextmanager
def interruptible():
    """SIGTERM, SIGINT and SIGHUP raised as KeyboardInterrupt, so a cancelled run cleans up after itself"""
    def interrupt(signum, _frame):
        raise KeyboardInterrupt("signal %d" % signum)
    old = {}
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            with contextlib.suppress(ValueError, OSError):
                old[sig] = signal.signal(sig, interrupt)
    try:
        yield
    finally:
        for sig, was in old.items():
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, was)


def wanted(a, games):
    by_index = {g.index: g for g in games}
    for i in a.image:
        if i not in by_index:
            raise Refused("there is no game %d in this file: it holds %d" % (i + 1, len(games)))
        if by_index[i].why:
            raise Refused("game %d can't be recovered: %s" % (i + 1, by_index[i].why))
    want = [by_index[i] for i in sorted(set(a.image))] if a.image else [g for g in games if not g.why]
    if not want:
        raise Refused("no game can be recovered: %s" % (games[0].why if games else "this file holds none"))
    return want


def run(a, path, games, write_one, media=None):
    """`extract` of the multi-boot *path*.  *write_one*(index, part) writes that game into the new file *part* and
    raises Refused when it isn't what the build recorded; *media*: {file name: bytes} of the menu's own."""
    out_dir = os.path.abspath(mkc.check_library_path(a.out_dir))
    want = wanted(a, games)
    os.makedirs(out_dir, exist_ok=True)
    need, free = sum(g.size for g in want) + ROOM_SLACK, shutil.disk_usage(out_dir).free
    if need > free:
        raise Refused("the games need %.2f GB and %s has %.2f GB free: pick a folder on another drive"
                      % (need / 1e9, out_dir, free / 1e9))
    PROGRESS.start(sum(g.size for g in want), "read the game")
    done = 0
    with interruptible():
        for g, to in zip(want, places(out_dir, want).values()):
            t0, part = time.time(), to + ".part"
            own_folder = not os.path.isdir(os.path.dirname(to))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            PROGRESS.step("write game %d (%s)" % (g.index + 1, g.name))
            try:
                try:
                    write_one(g.index, part)
                except BROKEN as err:
                    raise Refused("game %d can't be recovered, because the file is damaged (%s)" % (g.index + 1, err))
                if os.path.exists(to):
                    raise Refused("%s appeared while the game was written: it was left alone" % to)
                os.replace(part, to)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(part)
                if own_folder:
                    with contextlib.suppress(OSError):
                        os.rmdir(os.path.dirname(to))
                raise
            say("image %d: %s, %.2f GB in %d s" % (g.index, to, os.path.getsize(to) / 1e9, time.time() - t0))
            print("[extract] image %d: %s" % (g.index, to), flush=True)
            done += 1
        PROGRESS.finish()
    if a.media_out and media:
        os.makedirs(a.media_out, exist_ok=True)
        for n, data in media.items():
            with open(os.path.join(a.media_out, os.path.basename(n)), "wb") as f:
                f.write(data)
        say("media: %d file(s) into %s" % (len(media), a.media_out))
        print("[extract] media: %s" % os.path.abspath(a.media_out), flush=True)
    print("[extract] done: %d image(s)" % done, flush=True)
    return 0


def media_of(got):
    """The menu's own pictures and sounds, out of the {name in the menu's folder: bytes} a builder reads"""
    return {n.split("/", 1)[-1]: data for n, data in got.items()
            if n.startswith("media/") or n == mkc.MEDIA_MANIFEST}
