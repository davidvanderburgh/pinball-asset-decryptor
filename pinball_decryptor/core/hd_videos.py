"""PAD-2526: bigger copies of a Stern game's videos, for the emulator (Spike 2
and, PAD-2532, Spike 3).

A Stern machine plays a clip only at its slot's own size, so a 1080p or 4K
copy can never go on a card.  The emulator has no such limit: its screen can
be drawn at 1080p or 4K (``tools/spike2_emu/padglhost.c``) with a bigger copy
of a clip in place of the original.  This module makes those copies, every
clip of a card in one go, with the upscaler "Sharpen with AI" ships
(:mod:`core.sharpen`).

They go in one store for all cards, each named after its ORIGINAL clip's
content (``hdvideo.key``): a clip two versions of a game share is made once,
a replaced clip gets its own, and a run that was stopped goes on where it was.

``tools/spike2_emu/hdvideo.py`` holds what the app and the emulator must agree
on (names, sizes, the settings file); it is loaded from the rig's folder.
"""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import struct
import tempfile
import threading
import time
from collections import namedtuple

from . import payloads, sharpen

#: Cheap to decode, so a 4K copy keeps up with a running game: fastdecode (no
#: CABAC, no deblocking) halves the decoder's work.
ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
          "-tune", "fastdecode", "-g", "60", "-movflags", "+faststart"]
#: megabytes a second of a full-screen clip, measured, for "about n GB"
MB_PER_SECOND = {1080: 0.7, 2160: 1.7}
#: the size a Spike 2 game draws its screen at, and a Spike 3 game's
FB = (1360, 768)
FB_SPIKE3 = (1920, 1080)
#: this many clips failing in a row is the computer, not the clips
GIVE_UP = 3
MIN_FREE = sharpen.MIN_FREE
INDEX = "cards"

#: one clip of a card: *where* is its path on the card, *src* its file on this
#: computer ("" = read it off the card), *key* its name in the store.  *src*
#: with RANGES before it: the card's clip with the changes in that file made
Clip = namedtuple("Clip", "where src key width height frames fps")

RANGES = "ranges:"

_RUNNING = threading.Lock()


class Stopped(Exception):
    """The whole run cannot go on; the message is for the user."""


class Locked(Stopped):
    """A Spike 3 card no key on this computer opens."""


_MODS = {}


def rules(rig_dir):
    """The rig's ``hdvideo`` module, or None where the rig has none."""
    path = os.path.join(rig_dir, "hdvideo.py")
    if path not in _MODS:
        mod = None
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("pad_hdvideo", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _MODS[path] = mod
    return _MODS[path]


def store():
    """The folder the copies are kept in.  Not %TEMP%: they are hours of the
    graphics card's work, and Windows empties %TEMP% by itself."""
    return os.environ.get("PAD_HD_VIDEOS") or os.path.join(
        os.path.dirname(payloads.cache_root()), "sharper_videos")


# -- what a card has --------------------------------------------------------
class _CardFile(io.RawIOBase):
    """A file on the card as an open file, read in the places asked for."""

    def __init__(self, reader, node):
        self.reader, self.node, self.at = reader, node, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, off, whence=0):
        self.at = max(0, off + (0, self.at, self.node["size"])[whence])
        return self.at

    def readinto(self, buf):
        got = self.reader.read_range(self.node, self.at, len(buf))
        buf[:len(got)] = got
        self.at += len(got)
        return len(got)


class _ChangedFile(_CardFile):
    """A file on the card with *runs* ``[(offset, bytes)]`` laid over it."""

    def __init__(self, reader, node, runs):
        super().__init__(reader, node)
        self.runs = runs

    def readinto(self, buf):
        at = self.at
        n = super().readinto(buf)
        for off, body in self.runs:
            a, b = max(at, off), min(at + n, off + len(body))
            if a < b:
                buf[a - at:b - at] = body[a - off:b - off]
        return n


def _runs(path):
    """The ``[(offset, bytes)]`` of a Spike 3 set's ranges file
    (``spike3_write.RANGE_REC``)."""
    from ..plugins.stern.spike3_write import RANGE_REC
    with open(path, "rb") as f:
        raw = f.read()
    out, at, head = [], 0, struct.calcsize(RANGE_REC)
    while at + head <= len(raw):
        off, n = struct.unpack_from(RANGE_REC, raw, at)
        at += head
        out.append((off, raw[at:at + n]))
        at += n
    return out


@contextlib.contextmanager
def _spike3_games(image):
    """The reader of a Spike 3 card's games volume.  :class:`Locked` without
    the card's key."""
    from ..plugins.stern import engine
    from ..plugins.stern.spike3_keys import Spike3KeyError
    try:
        f, reader = engine.open_card_reader(image)
    except Spike3KeyError as e:
        raise Locked("this card's key is missing") from e
    try:
        yield reader
    finally:
        f.close()


def _clip(mod, where, src, f, size):
    """The :class:`Clip` of the open file *f*, or None: not a clip the
    emulator would play a copy of."""
    info = mod.mp4_info(f)
    if info is None:
        return None
    w, h, frames, num, den = info
    return Clip(where, src, mod.key_of(f, size), w, h, frames,
                num / float(den))


def _card_clips(mod, image, cancel):
    from ..plugins.stern import engine
    out = []
    # parity: dispatch, a Spike 3 card's games are on one locked volume
    if engine._spike3_card(image):
        # what goes wrong here is raised: an empty list would be kept as the
        # card's for good
        with _spike3_games(image) as reader:
            vids, _r = engine.find_card_videos(reader, cancel)
            return _reader_clips(mod, reader, vids, cancel)
    with open(engine._lp(image), "rb") as f:
        for part in engine._linux_partitions(image):
            if cancel():
                return None
            try:
                reader = engine.part_reader(f, part)
                vids, _r = engine.find_card_videos(reader, cancel)
            except Exception:                           # noqa: BLE001
                continue                # not a file system we read: no clips
            got = _reader_clips(mod, reader, vids, cancel)
            if got is None:
                return None
            out += got
    return out


def _reader_clips(mod, reader, vids, cancel):
    out = []
    for where, node, _brand in vids:
        if cancel():
            return None
        try:
            clip = _clip(mod, where, "", io.BufferedReader(
                _CardFile(reader, node), 1 << 16), node["size"])
        except Exception:                               # noqa: BLE001
            clip = None
        if clip:
            out.append(clip)
    return None if cancel() else out


def _replaced_files(folder):
    """``[(path on the card, file)]`` of the files Start lays over a card:
    a folder of them (Spike 2), or a Spike 3 set, whose ``patches`` names each
    (``spike3_write.write_overrides``)."""
    try:
        with open(os.path.join(folder, "patches"), encoding="utf-8") as f:
            rows = [line.rstrip("\n").split("|") for line in f]
    except OSError:
        return [("/" + os.path.relpath(path, folder).replace(os.sep, "/"),
                 path) for root, _dirs, files in os.walk(folder)
                for path in (os.path.join(root, n) for n in files)]
    return [("/" + r[0].lstrip("/"), (RANGES if r[1] == "ranges" else "")
             + os.path.join(folder, r[2])) for r in rows
            if len(r) > 2 and r[1] in ("whole", "ranges")]


def _changed_clips(mod, image, changed):
    """The clips of *changed* ``{path on the card: ranges file}``."""
    out = {}
    with _spike3_games(image) as reader:
        for where, src in changed.items():
            node = _node(reader, where)
            clip = node and _clip(mod, where, src, io.BufferedReader(
                _ChangedFile(reader, node, _runs(src[len(RANGES):])),
                1 << 16), node["size"])
            if clip:
                out[where] = clip
    return out


def _index_path(mod, image):
    st = os.stat(image)
    blob = json.dumps([mod.REV, os.path.normcase(os.path.abspath(image)),
                       st.st_size, st.st_mtime_ns])
    return os.path.join(store(), INDEX, hashlib.sha1(
        blob.encode("utf-8")).hexdigest()[:20] + ".json")


def clips(mod, image, replaced="", cancel=None):
    """Every clip the emulator plays from *image*, one :class:`Clip` for each
    different one.  *replaced*: the folder "Apply my replaced assets" lays
    over the card; a clip in it takes the place of the card's own.  None when
    *cancel* said stop.  Reading a card takes a while, so its list is kept.
    :class:`Locked` for a Spike 3 card without its key."""
    cancel = cancel or (lambda: False)
    index = _index_path(mod, image)
    try:
        with open(index, encoding="utf-8") as f:
            found = [Clip(*row) for row in json.load(f)]
    except (OSError, ValueError, TypeError):
        found = _card_clips(mod, image, cancel)
        if found is None:
            return None
        with contextlib.suppress(OSError):
            os.makedirs(os.path.dirname(index), exist_ok=True)
            part = "%s.%d.part" % (index, threading.get_ident())
            with open(part, "w", encoding="utf-8") as f:
                json.dump(found, f)
            os.replace(part, index)
    mine = {}
    on_card, changed = {c.where for c in found}, {}
    for where, path in _replaced_files(replaced) if replaced else ():
        if path.startswith(RANGES):
            if where in on_card:
                changed[where] = path
            continue
        try:
            with open(path, "rb") as f:
                head = f.read(12)
                if head[4:8] != b"ftyp":
                    continue
                f.seek(0)
                clip = _clip(mod, where, path, f, os.path.getsize(path))
        except OSError:
            continue
        if clip:
            mine[where] = clip
    if changed:
        mine.update(_changed_clips(mod, image, changed))
    out, seen = [], set()
    for clip in [mine.pop(c.where, c) for c in found] + list(mine.values()):
        if clip.key not in seen:
            seen.add(clip.key)
            out.append(clip)
    return out


# -- what is made and what is not -------------------------------------------
def wanted(mod, found, size, fb=FB):
    """The clips worth a *size* copy: those smaller than it would be.  *fb*:
    the size the game itself draws its screen at."""
    return [c for c in found if sharpen.worth_it(
        (c.width, c.height), mod.target(c.width, c.height, size, fb[0]))
        and c.width < mod.SIZES[size]]


def made(mod, clip, size):
    return os.path.join(store(), mod.name(clip.key, size))


def missing(mod, found, size, fb=FB):
    return [c for c in wanted(mod, found, size, fb)
            if not os.path.isfile(made(mod, c, size))]


def seconds(found):
    return sum(c.frames / c.fps for c in found if c.fps)


def _bytes(clip, size, fb):
    share = clip.width * clip.height / float(fb[0] * fb[1])
    return int(clip.frames / (clip.fps or 30.0) * share
               * MB_PER_SECOND[size] * 1e6)


def space(found, size, fb=FB):
    """About how many bytes the copies of *found* take."""
    return sum(_bytes(c, size, fb) for c in found)


def usage():
    """``(bytes, copies)`` in the store."""
    total = n = 0
    for root, _dirs, files in os.walk(store()):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(root, name))
            n += name.endswith(".mp4")
    return total, n


def clear():
    """Delete every copy; the bytes that came free.  Nothing else is ever
    under the store, but only what this module writes is taken."""
    if not _RUNNING.acquire(blocking=False):
        return 0
    try:
        before, _n = usage()
        root = store()
        for name in (os.listdir(root) if os.path.isdir(root) else ()):
            if name == INDEX or len(name) == 2 or name.startswith("work-"):
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)
        return before - usage()[0]
    finally:
        _RUNNING.release()


# -- making them ------------------------------------------------------------
def _fetch(image, todo, work):
    """The clip as a file of its own."""
    if todo.src and not todo.src.startswith(RANGES):
        return todo.src
    from ..plugins.stern import engine
    path = os.path.join(work, "clip.mp4")
    # parity: dispatch, a Spike 3 card's games are on one locked volume
    if engine._spike3_card(image):
        with _spike3_games(image) as reader:
            node = _node(reader, todo.where)
            if node is None:
                raise sharpen.Failed("it is not on the card any more")
            src = _ChangedFile(reader, node, _runs(todo.src[len(RANGES):])
                               if todo.src else [])
            with open(path, "wb") as out:
                shutil.copyfileobj(io.BufferedReader(src, 1 << 20), out,
                                   1 << 20)
        return path
    with open(engine._lp(image), "rb") as f:
        for part in engine._linux_partitions(image):
            try:
                reader = engine.part_reader(f, part)
                node = _node(reader, todo.where)
            except Exception:                           # noqa: BLE001
                continue
            if node is not None:
                reader.extract_file(node, path)
                return path
    raise sharpen.Failed("it is not on the card any more")


def _node(reader, where):
    ino = 2
    for name in where.strip("/").split("/"):
        ino = next((child for n, child, _t in reader._iter_dir(
            reader.read_inode(ino)) if n == name), None)
        if ino is None:
            return None
    return reader.read_inode(ino)


def _enlarge(src, target, out, work, cancel, progress, fps, peek=None):
    sharpen._sharpen_clip(src, target, out, work, cancel, progress, fps=fps,
                          encode=ENCODE, peek=peek)


def _make(mod, image, clip, size, fb, cancel, progress, peek=None):
    path = made(mod, clip, size)
    root = store()
    work = tempfile.mkdtemp(prefix="work-", dir=root)
    try:
        src = _fetch(image, clip, work)
        if mod.key(src) != clip.key:
            raise sharpen.Failed("the clip changed while this ran")
        out = os.path.join(work, "made.mp4")
        _enlarge(src, mod.target(clip.width, clip.height, size, fb[0]), out,
                 work, cancel, progress, clip.fps, peek)
        with open(out, "rb") as f:
            info = mod.mp4_info(f)
        # the emulator plays the two in step, frame for frame
        if info is None or abs(info[2] - clip.frames) > 1:
            raise sharpen.Failed(
                "its bigger copy has %s frames, not %d"
                % (info[2] if info else "no", clip.frames))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.replace(out, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _sweep(root):
    """Drop what a killed run left.  A second PAD window may be making videos
    too, so a folder anything was written to in the last hour stays."""
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if not name.startswith("work-"):
            continue
        with contextlib.suppress(OSError):
            newest = max([os.path.getmtime(path)] + [
                os.path.getmtime(os.path.join(d, n))
                for d, _s, files in os.walk(path) for n in files])
            if time.time() - newest > 3600:
                shutil.rmtree(path, ignore_errors=True)


def making():
    """True while this app makes copies."""
    return _RUNNING.locked()


def make(mod, image, found, size, fb=FB, log=None, progress=None,
         cancel=None, film=None):
    """Make every copy of *found* the store lacks.  ``(made, failed)``.

    *progress(done, total, part, left)*: whole clips, how far the one being
    made is (0..1), and the seconds left or None.  A clip that fails is logged
    and left out: the emulator shows the original.  *film*
    (:class:`sharpen_peek.Film`) is told of each clip begun and made, and gets
    its frames.  :class:`Stopped` when the
    run cannot go on, :class:`sharpen.Cancelled` when *cancel* said stop;
    everything finished stays."""
    log = log or (lambda *_a: None)
    progress = progress or (lambda *_a: None)
    cancel = cancel or (lambda: False)
    if not _RUNNING.acquire(blocking=False):
        raise Stopped("the videos are already being made")
    try:
        todo = missing(mod, found, size, fb)
        # short clips first: most of what a game shows is ready early
        todo.sort(key=lambda c: c.frames * c.width * c.height)
        root = store()
        os.makedirs(root, exist_ok=True)
        _sweep(root)
        work = float(sum(c.frames * c.width * c.height for c in todo)) or 1.0
        done = failed = row = 0
        behind = 0.0
        began = time.monotonic()
        for i, clip in enumerate(todo):
            mine = clip.frames * clip.width * clip.height

            def step(part, i=i, mine=mine, behind=behind):
                share = (behind + part * mine) / work
                gone = time.monotonic() - began
                progress(i, len(todo), part, gone / share - gone
                         if share > 0.002 and gone > 20 else None)
            if cancel():
                raise sharpen.Cancelled()
            if shutil.disk_usage(root).free < MIN_FREE + _bytes(
                    clip, size, fb):
                raise Stopped("the drive the bigger videos are kept on is "
                              "nearly full")
            peek = film.begin(clip) if film is not None else None
            step(0.0)
            try:
                _make(mod, image, clip, size, fb, cancel, step, peek)
                done, row = done + 1, 0
                if film is not None:
                    film.made()
            except sharpen.Cancelled:
                raise
            except (sharpen.Failed, OSError) as e:
                failed, row = failed + 1, row + 1
                log("%s was left as it is: %s" % (clip.where, e))
                if row >= GIVE_UP:
                    raise Stopped("%d videos in a row could not be made (%s)"
                                  % (row, e)) from e
            behind += mine
        progress(len(todo), len(todo), 0.0, 0)
        return done, failed
    finally:
        _RUNNING.release()
