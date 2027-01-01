"""PAD-2651: the key frames of an MKV film, without reading the rest of the file.

ffmpeg's ``-skip_frame nokey`` only spares the decoding: every byte of the film still comes off the disk, 4 to 30 GB of
it.  An MKV names the place of each key frame in its index (the Cues), so :func:`load` reads that, and :meth:`Keys.feed`
writes a small MKV of nothing but the wanted frames, as they are in the film, for ffmpeg to read from a pipe.

Nothing in the file is taken on trust.  A film without a usable index gives None and is read whole, as before; a place
that turns out not to hold its frame raises :class:`BadIndex`.

A film with too few key frames has to be read whole.  :meth:`Keys.stretch` does that for one part of it, in large pieces
and one part at a time: four ffmpegs reading a hard disk by themselves get a fifth of its speed.
Reading the parts side by side gains nothing on an SSD either (PAD-2774: 262 seconds against 268 for 42 GB, a graphics
card playing it): there the decoding is what takes the time.
"""

import os
import threading

EBML, SEGMENT, SEEKHEAD, INFO, TRACKS, CLUSTER, CUES = (
    0x1A45DFA3, 0x18538067, 0x114D9B74, 0x1549A966, 0x1654AE6B, 0x1F43B675, 0x1C53BB6B)
VOID, CRC, TAGS, CHAPTERS, ATTACHMENTS = 0xEC, 0xBF, 0x1254C367, 0x1043A770, 0x1941A469
TOP = {SEEKHEAD, INFO, TRACKS, CLUSTER, CUES, VOID, CRC, TAGS, CHAPTERS, ATTACHMENTS}
TIMECODE, SIMPLE, GROUP, BLOCK = 0xE7, 0xA3, 0xA0, 0xA1
IN_CLUSTER = {TIMECODE, SIMPLE, GROUP, VOID, CRC, 0xA7, 0xAB, 0x5854}
HEAD_MOST = 16 << 20            # bytes of one element of the film's head
CUES_MOST = 64 << 20            # and of its index
FRAME_MOST = 64 << 20           # and of one frame
SLIP_MOST = 1 << 20             # bytes a film may be longer than it says
GAP = 30.0                      # seconds without a key frame in the index: it does not name them all
PIECE = 8 << 20                 # bytes read in one go when the film is read whole
BLOCKS = 5000                   # blocks of one cluster looked through for a frame the index gives no place in it


class BadIndex(Exception):
    """The film is not what its index says."""


def _number(buf, at, marked=False):
    """``(value, next place)`` of the EBML number at *at*; None for the size that means "not known"."""
    if at >= len(buf) or not buf[at]:
        raise BadIndex("no number at %d" % at)
    n = 9 - buf[at].bit_length()
    if at + n > len(buf):
        raise BadIndex("cut short")
    value = int.from_bytes(buf[at:at + n], "big")
    if not marked:
        value &= (1 << 7 * n) - 1
        if value == (1 << 7 * n) - 1:
            value = None
    return value, at + n


def _kids(buf, at=0, end=None):
    """``(id, start, end)`` of the elements in *buf*, which holds all of each."""
    end = len(buf) if end is None else end
    while at < end:
        ident, at = _number(buf, at, True)
        size, at = _number(buf, at)
        if size is None or at + size > end:
            raise BadIndex("an element is longer than what holds it")
        yield ident, at, at + size
        at += size


def _whole(buf, x, y):
    if y - x > 8:
        raise BadIndex("not a whole number")
    return int.from_bytes(buf[x:y], "big")


def _element(ident, body):
    return ident.to_bytes((ident.bit_length() + 7) // 8, "big") + (len(body) | 1 << 56).to_bytes(8, "big") + body


class _File:
    def __init__(self, path):
        self.f = open(path, "rb")
        self.size = os.fstat(self.f.fileno()).st_size

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.f.close()

    def read(self, at, n):
        self.f.seek(at)
        got = self.f.read(n)
        if len(got) < n:
            raise BadIndex("the file ends early")
        return got

    def element(self, at, known):
        """``(id, where its content starts, its size or None)`` of the element at *at*, one of *known*."""
        if not 0 <= at < self.size:
            raise BadIndex("a place outside the file")
        self.f.seek(at)
        head = self.f.read(12)
        ident, a = _number(head, 0, True)
        if ident not in known:
            raise BadIndex("not a known element at %d" % at)
        size, a = _number(head, a)
        if size is not None and at + a + size > self.size:
            raise BadIndex("an element is longer than the file")
        return ident, at + a, size

    def content(self, at, ident, most):
        _i, a, size = self.element(at, {ident})
        if size is None or size > most:
            raise BadIndex("an element is too long")
        return self.read(a, size)


class Keys:
    """Where a film's key frames are.  ``at``: ``[(time in ticks, cluster's place, place in it or None)]``, in order."""

    def __init__(self, path, head, tracks, track, scale, base, slip, at):
        self.path, self.head, self.tracks, self.track, self.scale = path, head, tracks, track, scale
        self.base, self.slip, self.at = base, slip, at
        self.disk = threading.Lock()                            # one part of the film is read at a time

    def seconds(self, ticks):
        return ticks * self.scale / 1e9

    def count(self, apart):
        """How many key frames there are, those nearer than *apart* seconds to the one before passed over."""
        n, last = 0, None
        for key in self.at:
            t = self.seconds(key[0])
            if last is None or t - last >= apart:
                n, last = n + 1, t
        return n

    def between(self, start, end):
        return [k for k in self.at if start <= self.seconds(k[0]) < end]

    def feed(self, out, start, end, stop=lambda: False):
        """Write the key frames from *start* to *end* (seconds, as the file counts them) to *out* as a small MKV."""
        with _File(self.path) as f:
            out.write(self.head)
            for key in self.between(start, end):
                if stop():
                    return
                out.write(self._cluster(f, *key))

    def stretch(self, out, start, end, stop=lambda: False):
        """Write all of the film from the key frame before *start* to one after *end* to *out*, as it is in the file."""
        before = [k for k in self.at if self.seconds(k[0]) <= start] or self.at[:1]
        after = [k for k in self.at if self.seconds(k[0]) >= end]
        with _File(self.path) as f:
            at = self._found(f, *before[-1])[0]
            # the frames shown just before a key frame may come after it in the file, so up to the key frame after that
            until = self._found(f, *after[1])[0] if len(after) > 1 else f.size
            out.write(self.tracks)
            while at < until and not stop():
                with self.disk:
                    piece = f.read(at, min(PIECE, until - at))
                out.write(piece)
                at += len(piece)

    def _found(self, f, ticks, place, inside):
        """``(the place of the cluster with the frame of *ticks*, that cluster with nothing else in it)``."""
        for slip in dict.fromkeys((0, self.slip)):
            try:
                return self.base + place + slip, self._cluster_at(f, self.base + place + slip, ticks, inside)
            except BadIndex as e:
                failed = e
        raise failed

    def _cluster(self, f, *key):
        return self._found(f, *key)[1]

    def _cluster_at(self, f, place, ticks, inside):
        _i, a, size = f.element(place, {CLUSTER})
        end = f.size if size is None else a + size
        at, began = a, None
        for _n in range(8):
            ident, x, n = f.element(at, IN_CLUSTER)
            if n is None:
                break
            if ident == TIMECODE:
                began = _whole(f.read(x, min(n, 9)), 0, n)
                break
            at = x + n
        if began is None:
            raise BadIndex("a cluster without its time")
        if inside is not None:
            block = self._block(f, a + inside, end, ticks - began)
        else:
            block = self._look(f, a, end, ticks - began)
        if block is None:
            raise BadIndex("the frame is not where the index says")
        return _element(CLUSTER, _element(TIMECODE, began.to_bytes(8, "big")) + block)

    def _look(self, f, at, end, late):
        for _n in range(BLOCKS):
            if at >= end:
                break
            ident, x, n = f.element(at, IN_CLUSTER)
            if n is None:
                break
            if ident in (SIMPLE, GROUP):
                block = self._block(f, at, end, late)
                if block is not None:
                    return block
            at = x + n
        return None

    def _block(self, f, at, end, late):
        """The block at *at* as it is in the film, or None when it is not the film's key frame *late* ticks into its
        cluster."""
        ident, x, n = f.element(at, {SIMPLE, GROUP})
        if n is None or n > FRAME_MOST or x + n > end:
            raise BadIndex("a frame is too long")
        first = f.read(x, min(n, 64))
        if ident == GROUP:
            kid, a = _number(first, 0, True)
            if kid != BLOCK:
                return None
            _size, a = _number(first, a)
            first = first[a:]
        track, a = _number(first, 0)
        if track != self.track or len(first) < a + 3:
            return None
        if int.from_bytes(first[a:a + 2], "big", signed=True) != late or ident == SIMPLE and not first[a + 2] & 0x80:
            return None
        return f.read(at, x + n - at)


def load(path, seconds):
    """The :class:`Keys` of the film *path*, which is *seconds* long; None when it has to be read whole."""
    try:
        with _File(path) as f:
            keys = _load(f, path, seconds)
            for key in (keys.at[0], keys.at[len(keys.at) // 2], keys.at[-1]):
                keys._cluster(f, *key)
            return keys
    except (BadIndex, OSError):
        return None


def _load(f, path, seconds):
    ebml = f.content(0, EBML, 4096)
    at = f.element(0, {EBML})[1] + len(ebml)
    base, size = _segment(f, at)
    # a film some program or disk put bytes into: its index is right for what comes before them, and that far off after
    slip = 0 if size is None else f.size - base - size
    slip = slip if 0 < slip <= SLIP_MOST else 0
    head, cues, at = {}, None, base
    while not (INFO in head and TRACKS in head):
        ident, a, n = f.element(at, TOP)
        if ident == CLUSTER or n is None:
            raise BadIndex("no tracks before the pictures")
        if ident in (INFO, TRACKS):
            head[ident] = f.content(at, ident, HEAD_MOST)
        elif ident == SEEKHEAD:
            cues = _cues_place(f.content(at, SEEKHEAD, HEAD_MOST)) or cues
        elif ident == CUES:
            cues = at - base
        at = a + n
    if cues is None:
        raise BadIndex("no index")
    scale = 1000000
    for ident, x, y in _kids(head[INFO]):
        if ident == 0x2AD7B1:
            scale = _whole(head[INFO], x, y)
    if not scale:
        raise BadIndex("no time scale")
    track, entry = _first_video(head[TRACKS])
    index = None
    for off in dict.fromkeys((0, slip)):
        try:
            index = f.content(base + cues + off, CUES, CUES_MOST)
            break
        except BadIndex:
            continue
    if index is None:
        raise BadIndex("the index is not where the film says")
    at = _key_places(index, track)
    times = [0.0] + [k[0] * scale / 1e9 for k in at] + [seconds]
    if not at or max(b - a for a, b in zip(times, times[1:])) > GAP:
        raise BadIndex("the index leaves some out")
    start = _element(EBML, ebml) + SEGMENT.to_bytes(4, "big") + b"\x01" + b"\xff" * 7
    start += _element(INFO, head[INFO])
    return Keys(path, start + _element(TRACKS, _element(0xAE, entry)), start + _element(TRACKS, head[TRACKS]), track, scale, base, slip, at)


def _segment(f, at):
    """``(where the film starts, its size or None)``.  A film cut short says more than there is."""
    head = f.read(at, 12)
    ident, a = _number(head, 0, True)
    if ident != SEGMENT:
        raise BadIndex("not a film")
    size, a = _number(head, a)
    return at + a, size


def _cues_place(buf):
    for ident, x, y in _kids(buf):
        if ident == 0x4DBB:
            seek = {i: _whole(buf, p, q) for i, p, q in _kids(buf, x, y) if i in (0x53AB, 0x53AC)}
            if seek.get(0x53AB) == CUES:
                return seek.get(0x53AC)
    return None


def _first_video(buf):
    """``(number, its entry)`` of the first video track, which is ffmpeg's ``0:V:0``."""
    for ident, x, y in _kids(buf):
        if ident == 0xAE:
            kids = {i: _whole(buf, p, q) for i, p, q in _kids(buf, x, y) if i in (0xD7, 0x83)}
            if kids.get(0x83) == 1:
                if not kids.get(0xD7):
                    break
                return kids[0xD7], buf[x:y]
    raise BadIndex("no video track")


def _key_places(buf, track):
    out = {}
    for ident, x, y in _kids(buf):
        if ident != 0xBB:
            continue
        ticks, places = None, []
        for i, p, q in _kids(buf, x, y):
            if i == 0xB3:
                ticks = _whole(buf, p, q)
            elif i == 0xB7:
                places.append({j: _whole(buf, r, s) for j, r, s in _kids(buf, p, q) if j in (0xF7, 0xF1, 0xF0)})
        for place in places:
            if place.get(0xF7) == track:
                if ticks is None or 0xF1 not in place:
                    raise BadIndex("an entry without its time or place")
                out.setdefault(ticks, (ticks, place[0xF1], place.get(0xF0)))
    return [out[t] for t in sorted(out)]
