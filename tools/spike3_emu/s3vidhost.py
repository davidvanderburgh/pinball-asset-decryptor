#!/usr/bin/env python3
"""s3vidhost.py - decodes the Spike 3 game's video on the host (PAD-1090,
stage 5). The other half of s3vid.c; s3vid.h has the why and the layout.

    s3vidhost.py FEED PADVID [LOG]

Creates both shared files (sparse), then serves: per channel, a new stream
(open) starts one native `ffmpeg` fed Annex B on stdin and read as raw I420 on
stdout; its frames go into the channel's padvid ring slots, each one only once
the game has released the frame that held it before (padvid read_idx).
A flush restarts the decoder and drops the frames the game has not taken; a
close kills it.

The game's packets are length-prefixed NAL units with hvcC/avcC extradata
(MP4 style); ffmpeg's raw demuxers want Annex B, so the parameter sets go in
first and every length prefix becomes a start code.
"""
import mmap
import os
import queue
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spike2_emu"))
import hdvideo                              # noqa: E402  (PAD-2532: the bigger copies)

# ---- s3vid.h ----
S3VID_MAGIC, S3VID_VERSION = 0x44495653, 1
CH, PKTS, DATA, EXTRA, HDR = 8, 256, 8 << 20, 4096, 1 << 20
S3VID_BYTES = HDR + CH * DATA
CHAN_SZ = 32 * 4 + EXTRA + PKTS * 24
(OPEN_GEN, OPEN_ACK, CODEC, WIDTH, HEIGHT, EXTRA_SIZE, FLUSH_GEN, FLUSH_ACK,
 FLUSH_BASE, CLOSED, PKT_W, PKT_R, DATA_W, DATA_R, FRAMES_OUT,
 CLIP_FRAMES, CLIP_RATE_NUM, CLIP_RATE_DEN) = range(18)
SLOTMAP_GUEST, SLOTMAP_HOST = 18, 19     # PAD-1213: s3vid.h slotmap_guest/host
SLOT_BUSY, SLOT_OF, SLOTMAP = 20 * 4, 24 * 4, 16   # byte offsets in the channel; S3VID_SLOTMAP
PATH = 256                              # S3VID_PATH: clip[c] after the channels
PKTS_WIDE = 1024                        # PAD-1884: S3VID_PKTS_WIDE, pkt_wide after clip[]
PKT_WIDE = 16 + CH * CHAN_SZ + CH * PATH
PKT_EOF = 0x80000000
PKT_KEY = 1
LEAD_MAX = 900                          # packets decoded to come in mid-clip: about 3 s of work
# ---- ../spike2_emu/padvid.h ----
PADVID_MAGIC, PADVID_VERSION = 0x56444150, 3
P_SLOTS, P_HDR = 16, 8192               # s3build.sh's -DPADVID_SLOTS
MAX_W, MAX_H = 2048, 1152               # s3build.sh's -DPADVID_MAX_W/H
P_SLOT_BYTES = MAX_W * MAX_H * 3 // 2
P_BYTES = P_HDR + CH * P_SLOTS * P_SLOT_BYTES
P_CHAN_SZ = 13 * 4 + 512
(P_REQ, P_ACK, P_STATUS, P_W, P_H, P_NFR, P_FPSN, P_FPSD, P_FB, P_WRITE, P_READ,
 P_PLAYING, P_EOS) = range(13)
HEVC, H264 = 173, 27


def make(path, size):
    with open(path, "wb") as f:
        f.truncate(size)
    f = open(path, "r+b")
    return mmap.mmap(f.fileno(), size)


class Shm:
    def __init__(self, feed_path, vid_path):
        self.f = make(feed_path, S3VID_BYTES)
        self.v = make(vid_path, P_BYTES)
        struct.pack_into("<II", self.f, 0, S3VID_MAGIC, S3VID_VERSION)
        # the run's session (s3vid.h): a restored guest re-opens on a new one
        struct.pack_into("<I", self.f, 12, (int.from_bytes(os.urandom(4), "little") | 1))
        struct.pack_into("<II", self.v, 0, PADVID_MAGIC, PADVID_VERSION)

    # feed channel fields
    def fget(self, c, i):
        return struct.unpack_from("<I", self.f, 16 + c * CHAN_SZ + i * 4)[0]

    def fset(self, c, i, val):
        struct.pack_into("<I", self.f, 16 + c * CHAN_SZ + i * 4, val & 0xFFFFFFFF)

    def clip(self, c):
        """(file, frames, fps) of channel c's clip as the guest named it
        (PAD-1183); file is "" when it could not tell."""
        o = 16 + CH * CHAN_SZ + c * PATH
        raw = bytes(self.f[o:o + PATH]).split(b"\0", 1)[0]
        num, den = self.fget(c, CLIP_RATE_NUM), self.fget(c, CLIP_RATE_DEN)
        return (raw.decode("utf-8", "replace"), self.fget(c, CLIP_FRAMES),
                num / den if num and den else 0.0)

    def extra(self, c):
        n = min(self.fget(c, EXTRA_SIZE), EXTRA)
        o = 16 + c * CHAN_SZ + 128
        return bytes(self.f[o:o + n])

    def pkt(self, c, k):
        if self.fget(c, SLOTMAP_HOST) == 2:     # PAD-1884: the wide ring
            o = PKT_WIDE + (c * PKTS_WIDE + k % PKTS_WIDE) * 24
        else:
            o = 16 + c * CHAN_SZ + 128 + EXTRA + (k % PKTS) * 24
        pos, size, lo, hi, flags, _ = struct.unpack_from("<6I", self.f, o)
        return pos, size, flags

    def data(self, c, pos, size):
        o = HDR + c * DATA + pos % DATA
        return bytes(self.f[o:o + size])

    # padvid channel fields
    def vget(self, c, i):
        return struct.unpack_from("<I", self.v, 12 + c * P_CHAN_SZ + i * 4)[0]

    def vset(self, c, i, val):
        struct.pack_into("<I", self.v, 12 + c * P_CHAN_SZ + i * 4, val & 0xFFFFFFFF)

    def slot(self, c, n):
        return P_HDR + (c * P_SLOTS + n % P_SLOTS) * P_SLOT_BYTES

    def slot_at(self, c, k):
        """Byte offset of channel c's ring slot k."""
        return P_HDR + (c * P_SLOTS + k) * P_SLOT_BYTES

    # PAD-1213: the slot map (s3vid.h) - one byte per slot / per frame
    def busy(self, c, k):
        return self.f[16 + c * CHAN_SZ + SLOT_BUSY + k]

    def set_busy(self, c, k, v):
        self.f[16 + c * CHAN_SZ + SLOT_BUSY + k] = v

    def slot_of(self, c, n):
        return self.f[16 + c * CHAN_SZ + SLOT_OF + n % SLOTMAP]

    def set_slot_of(self, c, n, k):
        self.f[16 + c * CHAN_SZ + SLOT_OF + n % SLOTMAP] = k

    def slotmap_reset(self, c):
        """At an open: every slot free, and the map on if the guest frees
        slots as it releases frames (else the in-order ring, as before)."""
        o = 16 + c * CHAN_SZ
        self.f[o + SLOT_BUSY:o + SLOT_BUSY + SLOTMAP] = bytes(SLOTMAP)
        self.f[o + SLOT_OF:o + SLOT_OF + SLOTMAP] = bytes(SLOTMAP)
        # PAD-1884: 2 = the wide packet ring too; a guest from an older save
        # state says 1 and keeps the 256 descriptors in its channel
        self.fset(c, SLOTMAP_HOST, min(self.fget(c, SLOTMAP_GUEST), 2))

    def next_free(self, c, after):
        """The first free slot after slot `after`, round robin, or None."""
        for i in range(1, P_SLOTS + 1):
            k = (after + i) % P_SLOTS
            if not self.busy(c, k):
                return k
        return None


def param_sets(codec, extra):
    """(Annex B parameter sets, NAL length size; 0 = packets are Annex B)."""
    sc = b"\0\0\0\1"
    if extra[:4] == sc or extra[:3] == b"\0\0\1":
        return extra, 0
    out = b""
    try:
        if codec == HEVC and len(extra) >= 23 and extra[0] == 1:
            nl = (extra[21] & 3) + 1
            i, narr = 23, extra[22]
            for _ in range(narr):
                n = struct.unpack_from(">H", extra, i + 1)[0]
                i += 3
                for _ in range(n):
                    ln = struct.unpack_from(">H", extra, i)[0]
                    out += sc + extra[i + 2:i + 2 + ln]
                    i += 2 + ln
            return out, nl
        if codec == H264 and len(extra) >= 7 and extra[0] == 1:
            nl = (extra[4] & 3) + 1
            i, nsps = 6, extra[5] & 0x1F
            for _ in range(nsps):
                ln = struct.unpack_from(">H", extra, i)[0]
                out += sc + extra[i + 2:i + 2 + ln]
                i += 2 + ln
            npps = extra[i]
            i += 1
            for _ in range(npps):
                ln = struct.unpack_from(">H", extra, i)[0]
                out += sc + extra[i + 2:i + 2 + ln]
                i += 2 + ln
            return out, nl
    except (struct.error, IndexError):
        pass
    return b"", 4


def annexb(pkt, nl):
    """A length-prefixed packet as Annex B. The extradata's framing is
    trusted first: a 4-byte length of 256..511 is `00 00 01 xx`, which looks
    like a start code - testing for start codes first passed every such NAL
    through unconverted and ffmpeg decoded garbage from the second frame on."""
    if nl:
        out, i = bytearray(), 0
        while i + nl <= len(pkt):
            ln = int.from_bytes(pkt[i:i + nl], "big")
            if ln == 0 or i + nl + ln > len(pkt):
                break
            out += b"\0\0\0\1" + pkt[i + nl:i + nl + ln]
            i += nl + ln
        if i == len(pkt):
            return bytes(out)
    return pkt                     # already Annex B (or not length-prefixed after all)


def decoder_threads():
    """SLICE threads, never frame threads (PAD-1213). ffmpeg's default for
    HEVC is frame threading, one thread per core, and a frame-threaded
    decoder hands back its first frame only once it holds that many packets:
    15 packets, 589 ms, on a 10-core PC for Transformers' 1080p clips fed at
    the game's pace, where the Pi's decoder answers in a couple. Stern's
    player waits about 70 ms for a clip's first frame
    ("SpiVideoStreamDecoderBase::Play while loop timeout"), then closes it
    and tries again - David's Transformers game start did that 99 times in a
    row, the screen black while the sound played on. Slice threads cost no
    latency and still decode those clips at ~330 fps."""
    env = os.environ.get("PAD_S3_VID_THREADS", "")
    if env.isdigit() and int(env) > 0:
        return int(env)
    return max(1, min(4, os.cpu_count() or 1))


def decoder_cmd(codec, w, h, threads=None):
    """The native ffmpeg one stream is decoded by: Annex B in, I420 out."""
    fmt = "hevc" if codec == HEVC else "h264"
    # NOT -fflags nobuffer: on a piped raw stream it drops frames - the IDR
    # first among them (71 of a 121-frame clip came out, every one grey for
    # want of its references). The small probe is fine: byte-identical to a
    # plain decode, and the first frame comes out without ffmpeg reading
    # seconds of stream ahead.
    return ["ffmpeg", "-hide_banner", "-loglevel", "error",
            "-threads", str(threads or decoder_threads()), "-thread_type", "slice",
            "-probesize", "32", "-analyzeduration", "0", "-f", fmt, "-i", "pipe:0",
            "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "%dx%d" % (w, h), "pipe:1"]


class Decoder:
    """One ffmpeg for one stream of one channel.

    Made in two steps (PAD-1213): the process is started first - possibly
    well before the game asks, as a Spares warm spare - and bound to its
    channel and the clip's extradata when the stream opens. Starting ffmpeg
    is most of a cold first frame (65-115 ms of it), longer than the game
    waits; a warm one answers in ~50 ms."""

    def __init__(self, shm, codec, w, h, log, c=None, extra=None):
        self.shm, self.codec, self.w, self.h, self.log = shm, codec, w, h, log
        self.fb = w * h + 2 * ((w + 1) // 2) * ((h + 1) // 2)
        self.c, self.extra, self.ps, self.nl = None, b"", b"", 4
        self.bound = threading.Event()
        self.last_slot = P_SLOTS - 1           # round robin from slot 0 (PAD-1213)
        self.q = queue.Queue(maxsize=48)
        self.skip = 0                          # frames the game had before this run (lead_in)
        self.stop = False
        self.hd = None                         # this stream's bigger frames (HdRun), or None
        self.p = subprocess.Popen(decoder_cmd(codec, w, h), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=log, bufsize=0)
        self.first = True
        threading.Thread(target=self.writer, daemon=True).start()
        self.rt = threading.Thread(target=self.reader, daemon=True)
        self.rt.start()
        if c is not None:
            self.bind(c, extra or b"")

    def bind(self, c, extra):
        """This decoder is channel c's stream now, with that clip's extradata."""
        self.c, self.extra = c, extra
        self.ps, self.nl = param_sets(self.codec, extra)
        self.bound.set()
        return self

    def alive(self):
        return not self.stop and self.p.poll() is None

    def put(self, data):
        """False when the queue is full (try again later)."""
        try:
            self.q.put_nowait(data)
            return True
        except queue.Full:
            return False

    def writer(self):
        dump = None
        self.bound.wait()
        if self.stop:
            return
        if os.environ.get("PAD_S3_VID_DUMP"):
            # PAD_S3_VID_DUMP=DIR: what ffmpeg is fed, as a file ffmpeg can
            # read back offline (DIR/ch<c>-<n>.hevc), and the raw extradata
            Decoder.dumps = getattr(Decoder, "dumps", 0) + 1
            base = os.path.join(os.environ["PAD_S3_VID_DUMP"], "ch%d-%d" % (self.c, Decoder.dumps))
            dump = open(base + ".es", "wb")
            open(base + ".extra", "wb").write(self.extra)
        try:
            while not self.stop:
                d = self.q.get()
                if d is None:
                    self.p.stdin.close()
                    return
                if self.first and self.ps:
                    d = self.ps + d
                self.first = False
                if dump:
                    dump.write(d)
                self.p.stdin.write(d)
        except (BrokenPipeError, ValueError, OSError):
            pass

    def reader(self):
        self.bound.wait()
        if self.stop:
            return
        s, c = self.shm, self.c
        try:
            while not self.stop:
                # an unbuffered pipe read returns what is there (a pipe's
                # worth), not a frame: gather a whole frame, or end of stream
                buf = bytearray()
                while len(buf) < self.fb:
                    part = self.p.stdout.read(self.fb - len(buf))
                    if not part:
                        break
                    buf += part
                if len(buf) < self.fb:
                    break
                if self.skip:
                    self.skip -= 1
                    continue
                if s.fget(c, SLOTMAP_HOST):
                    # any slot whose frame the game has released (PAD-1213)
                    k = None
                    while not self.stop:
                        k = s.next_free(c, self.last_slot)
                        if k is not None:
                            break
                        time.sleep(0.002)      # every slot held by the game
                    if self.stop:
                        return
                    n = s.vget(c, P_WRITE)
                    s.set_busy(c, k, 1)
                    s.set_slot_of(c, n, k)
                    self.last_slot = k
                    o = s.slot_at(c, k)
                else:
                    while not self.stop and s.vget(c, P_WRITE) - s.vget(c, P_READ) >= P_SLOTS:
                        time.sleep(0.002)      # the game still holds that slot
                    if self.stop:
                        return
                    n = s.vget(c, P_WRITE)
                    k = n % P_SLOTS
                    o = s.slot(c, n)
                hd = self.hd
                if hd:
                    hd.filling(k)
                s.v[o:o + self.fb] = buf
                if hd:
                    hd.filled(n, k)            # before the game can take the frame
                s.vset(c, P_WRITE, n + 1)
                s.fset(c, FRAMES_OUT, s.fget(c, FRAMES_OUT) + 1)
        except (ValueError, OSError):
            pass
        if not self.stop:
            s.vset(c, P_EOS, 1)

    def kill(self):
        self.stop = True
        if self.hd:
            self.hd.cancel()
        self.bound.set()                   # an unbound spare's threads end too
        try:
            self.p.kill()
        except OSError:
            pass
        try:
            self.q.put_nowait(None)
        except queue.Full:
            pass
        try:
            self.p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        # its last frame lands (or not) before the caller rewrites the ring
        if self.rt is not threading.current_thread():
            self.rt.join(timeout=1)


class Spares:
    """Warm decoders (PAD-1213): one ffmpeg, already started and waiting on
    its stdin, for each of the last KEEP (codec, width, height) the game
    opened. An open or a flush (a seek, a loop) takes the spare and a new one
    is started behind it, so the game's ~70 ms wait for a first frame is
    spent decoding, not starting a process. A title's clips come in a few
    sizes (Transformers: 1920x1080 and 1360x768), so a few spares cover it;
    an idle spare costs no CPU. PAD_S3_VID_WARM=0 turns them off."""
    KEEP = 3

    def __init__(self, shm, log, make=None):
        self.shm, self.log = shm, log
        self.make = make or (lambda key: Decoder(shm, key[0], key[1], key[2], log))
        self.on = os.environ.get("PAD_S3_VID_WARM", "1") != "0"
        self.spare = {}                    # key -> Decoder, oldest use first
        self.lock = threading.Lock()

    def take(self, c, codec, w, h, extra):
        """Channel c's decoder for a stream of this kind, bound to it."""
        key = (codec, w, h)
        with self.lock:
            d = self.spare.pop(key, None)
        if d is not None and not d.alive():
            d.kill()
            d = None
        if d is None:
            d = self.make(key)
        if self.on:
            threading.Thread(target=self.refill, args=(key,), daemon=True).start()
        return d.bind(c, extra)

    def refill(self, key):
        d = self.make(key)
        old = []
        with self.lock:
            if key in self.spare:
                old.append(self.spare.pop(key))
            self.spare[key] = d
            while len(self.spare) > self.KEEP:
                old.append(self.spare.pop(next(iter(self.spare))))
        for o in old:
            o.kill()

    def close(self):
        with self.lock:
            old, self.spare = list(self.spare.values()), {}
        for o in old:
            o.kill()


def new_session(path):
    """A save state is being loaded into this run (PAD-1147, s3restore.sh):
    every channel closed (the host ends the old game's decoders) and a new
    session, so the restored game's s3vid.so re-opens each of its streams."""
    with open(path, "r+b") as f:
        m = mmap.mmap(f.fileno(), 0)
        try:
            if struct.unpack_from("<I", m, 0)[0] != S3VID_MAGIC:
                return 1
            for c in range(CH):
                struct.pack_into("<I", m, 16 + c * CHAN_SZ + CLOSED * 4, 1)
            struct.pack_into("<I", m, 12, int.from_bytes(os.urandom(4), "little") | 1)
        finally:
            m.close()
    return 0


def _boxes(f, start, end):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        hdr = f.read(16)
        if len(hdr) < 8:
            return
        size, kind = struct.unpack(">I4s", hdr[:8])
        head = 8
        if size == 1 and len(hdr) >= 16:
            size, head = struct.unpack(">Q", hdr[8:16])[0], 16
        elif size == 0:
            size = end - pos
        if size < head:
            return
        yield kind, pos + head, min(pos + size, end)
        pos += size


def _child(f, start, end, kind):
    return next(((s, e) for k, s, e in _boxes(f, start, end) if k == kind), None)


def qt_length(path):
    """(frames, fps) of a QuickTime / MP4 file's first video track, off its
    moov box (stsz sample count over mdhd duration / timescale), or (0, 0.0).
    The clips are the card's `.asset` files (`ftyp qt`); reading the header
    is a few small reads, once per clip start."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            moov = _child(f, 0, f.tell(), b"moov")
            for k, s, e in _boxes(f, *moov) if moov else ():
                if k != b"trak":
                    continue
                mdia = _child(f, s, e, b"mdia")
                hdlr = mdia and _child(f, *mdia, b"hdlr")
                if not hdlr:
                    continue
                f.seek(hdlr[0] + 8)
                if f.read(4) != b"vide":
                    continue
                mdhd = _child(f, *mdia, b"mdhd")
                minf = _child(f, *mdia, b"minf")
                stbl = minf and _child(f, *minf, b"stbl")
                stsz = stbl and _child(f, *stbl, b"stsz")
                if not (mdhd and stsz):
                    continue
                f.seek(mdhd[0])
                ver = f.read(1)[0]
                if ver == 1:
                    f.seek(mdhd[0] + 20)
                    scale, dur = struct.unpack(">IQ", f.read(12))
                else:
                    f.seek(mdhd[0] + 12)
                    scale, dur = struct.unpack(">II", f.read(8))
                f.seek(stsz[0] + 8)
                n = struct.unpack(">I", f.read(4))[0]
                return n, (n * scale / float(dur) if dur and scale else 0.0)
    except (OSError, struct.error, TypeError, IndexError):
        pass
    return 0, 0.0


def qt_samples(path):
    """(where the first one starts, [size], [index of each key frame]) of the
    packets of an MP4 file's first video track, or None. For a clip whose
    packets lie one after another, as the cards' do."""
    def table(f, box, width, head):
        f.seek(box[0])
        data = f.read(box[1] - box[0])
        n = struct.unpack_from(">I", data, head - 4)[0]
        return data, list(struct.unpack_from(">%d%s" % (n, width), data, head))

    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            moov = _child(f, 0, f.tell(), b"moov")
            for k, s, e in _boxes(f, *moov) if moov else ():
                at = (s, e)
                for kind in (b"mdia", b"minf", b"stbl"):
                    at = at and _child(f, at[0], at[1], kind)
                if k != b"trak" or not at or not _child(f, *_child(f, *_child(f, s, e, b"mdia"), b"minf"), b"vmhd"):
                    continue
                box = {kind: (a, z) for kind, a, z in _boxes(f, *at)}
                data, sizes = table(f, box[b"stsz"], "I", 12) if struct.unpack(
                    ">I", _peek(f, box[b"stsz"][0] + 4, 4))[0] == 0 else (b"", [])
                wide = b"co64" in box
                first = struct.unpack(">Q" if wide else ">I", _peek(
                    f, box[b"co64" if wide else b"stco"][0] + 8, 8 if wide else 4))[0]
                keys = [n - 1 for n in table(f, box[b"stss"], "I", 8)[1]] if b"stss" in box else [0]
                return (first, sizes, keys) if sizes else None
    except (OSError, struct.error, KeyError, TypeError):
        pass
    return None


def _peek(f, at, n):
    f.seek(at)
    return f.read(n)


def lead_in(path, packet):
    """The packets of the clip *path* from the last key frame up to *packet*,
    which is one of its own: [bytes], or [] when it cannot be told. A stream
    that is opened again in the middle (a save state loaded) decodes to grey
    until the clip's next key frame, and most clips have only the first."""
    got = qt_samples(path) if path and packet else None
    if not got:
        return []
    at, sizes, keys = got
    try:
        with open(path, "rb") as f:
            for n, size in enumerate(sizes):
                if size == len(packet) and _peek(f, at, size) == packet:
                    break
                at += size
            else:
                return []
            start = max((k for k in keys if k <= n), default=n)
            if n - start > LEAD_MAX:
                return []
            at -= sum(sizes[start:n])
            out = []
            for size in sizes[start:n]:
                out.append(_peek(f, at, size))
                at += size
            return out
    except OSError:
        return []


class Hd:
    """The bigger copies of the clips (PAD-2532): Spike 2's PAD-2526, beside
    this ring. A clip with a copy in the store is decoded twice, the game's
    own packets into the ring exactly as before and the copy into the block of
    ../spike2_emu/padvidhd.h by a thread of its own (HdRun). The ring never
    waits for the bigger one: a frame whose copy is late, or whose place in
    the clip cannot be told, is shown at its own size.

    What differs from Spike 2: the game sends packets, not a file name and a
    time, and a frame sits in whichever slot was free (PAD-1213). So a run is
    placed by finding its first packet in the clip's file, and the ring's
    writer notes which slot each frame went to."""
    HEAD_N = 6                             # first frames of a clip kept, for a loop

    def __init__(self, path, size, store, say):
        self.size, self.store, self.say = size, store, say
        self.lay = hdvideo.layout(P_SLOTS)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
        try:
            os.ftruncate(fd, self.lay.total)
            self.m = mmap.mmap(fd, self.lay.total)
        finally:
            os.close(fd)
        os.chmod(path, 0o666)              # the renderer may be the desktop user
        self.m[:hdvideo.HDR] = bytes(hdvideo.HDR)
        struct.pack_into("<4I", self.m, 0, hdvideo.MAGIC, hdvideo.VERSION, hdvideo.SLOT_BYTES, 0)
        self.serial = 0
        self.lock = threading.Lock()
        self.copies, self.samples = {}, {}
        self.heads, self.budget = {}, 768 << 20
        try:
            self.budget = int(os.environ["PAD_VID_HDCACHE_MB"]) << 20
        except (KeyError, ValueError):
            pass

    def put(self, table, c, k, v):
        struct.pack_into("<I", self.m, self.lay.cell(table, c, k), v & 0xFFFFFFFF)

    def get(self, table, c, k):
        return struct.unpack_from("<I", self.m, self.lay.cell(table, c, k))[0]

    def begin(self, c, path, base):
        """The run of channel c that starts at ring frame *base*."""
        with self.lock:
            self.serial = self.serial % 4095 + 1
            return HdRun(self, c, path, base, self.serial)

    @staticmethod
    def _stamp(path):
        st = os.stat(path)
        return path, st.st_size, st.st_mtime_ns

    def copy_of(self, path):
        """The bigger copy of the clip *path*, or None."""
        k = self._stamp(path)
        if k not in self.copies:
            self.copies[k] = hdvideo.key(path)
        f = os.path.join(self.store, hdvideo.name(self.copies[k], self.size))
        return f if os.path.isfile(f) else None

    def samples_of(self, path):
        k = self._stamp(path)
        if k not in self.samples:
            self.samples[k] = qt_samples(path)
        return self.samples[k]

    def head(self, path):
        with self.lock:
            e = self.heads.get(self._stamp(path))
            if e:
                e[1] = time.monotonic()
            return e[0] if e else None

    def keep(self, path, frames):
        total = sum(map(len, frames))
        if total > self.budget:
            return
        with self.lock:
            while self.heads and total + sum(
                    len(f) for e in self.heads.values() for f in e[0]) > self.budget:
                del self.heads[min(self.heads, key=lambda k: self.heads[k][1])]
            self.heads[self._stamp(path)] = [frames, time.monotonic()]


def place(path, samples, packet):
    """Which packet of the clip *path* this one is, or None when it is none of
    them or could be more than one."""
    at, sizes, _keys = samples
    found = None
    with open(path, "rb") as f:
        for n, size in enumerate(sizes):
            if size == len(packet) and _peek(f, at, size) == packet:
                if found is not None:
                    return None
                found = n
            at += size
    return found


class HdRun(threading.Thread):
    """The bigger frames of one stream of one channel, from its open or flush
    to the next. `sent` holds the size of every packet the game sent, so a
    frame is only shown while the game is still playing the clip in order."""

    def __init__(self, hd, c, path, base, serial):
        super().__init__(daemon=True)
        self.hd, self.c, self.path, self.base, self.serial = hd, c, path, base, serial
        self.sent, self.first, self.lead = [], None, 0
        self.where = {}                    # ring frame -> its slot, by the ring's writer
        self.cond = threading.Condition()
        self.over = False
        self.p = None
        self.shown = self.late = 0

    # ---- the ring's side: none of these wait for the decoder
    def id(self, n):
        return (self.serial << 20) | (n & 0xFFFFF)          # never 0

    def packet(self, raw, key, lead):
        """The game sent *raw*; the run's first packet starts the thread."""
        with self.cond:
            self.sent.append(len(raw))
            self.cond.notify()
        if self.first is None:
            self.first, self.lead = raw, lead
            if self.path and (key or lead):
                self.start()

    def filling(self, k):
        self.hd.put(self.hd.lay.nat, self.c, k, 0)

    def filled(self, n, k):
        self.hd.put(self.hd.lay.nat, self.c, k, self.id(n))
        with self.cond:
            self.where[n] = k
            self.where.pop(n - 4 * P_SLOTS, None)
            self.cond.notify()

    def cancel(self):
        with self.cond:
            self.over = True
            self.cond.notify()
        p = self.p
        if p is not None:
            try:
                p.kill()
            except OSError:
                pass

    # ---- the decoder's side
    def slot(self, i):
        """The slot of this run's frame i once the ring has it; None = over."""
        n = self.base + i
        with self.cond:
            while not self.over and n not in self.where and max(self.where, default=-1) < n:
                self.cond.wait(0.5)
            return None if self.over else self.where.get(n, -1)

    def in_order(self, i, start, sizes):
        """Was the packet of this run's frame i the clip's next one?"""
        with self.cond:
            return i < len(self.sent) and start + i < len(sizes) and self.sent[i] == sizes[start + i]

    def holds(self, i, k):
        return k >= 0 and self.hd.get(self.hd.lay.nat, self.c, k) == self.id(self.base + i)

    def publish(self, i, k, w, h):
        hd, lay = self.hd, self.hd.lay
        hd.put(lay.w, self.c, k, w)
        hd.put(lay.h, self.c, k, h)
        hd.put(lay.hd, self.c, k, self.id(self.base + i))
        self.shown += 1

    def run(self):
        try:
            self.serve()
        except Exception as e:                              # noqa: BLE001
            if not self.over:
                self.hd.say("ch%d: sharper copy failed: %s" % (self.c, e))
        finally:
            if self.p is not None:
                try:
                    self.p.kill()
                    self.p.wait()
                    self.p.stdout.close()
                except OSError:
                    pass
            if self.shown or self.late:
                self.hd.say("ch%d: sharper copy: %d frames ready, %d late" % (self.c, self.shown, self.late))

    def serve(self):
        hd, lay = self.hd, self.hd.lay
        copy = hd.copy_of(self.path)
        got = copy and hd.samples_of(self.path)
        if not got:
            return
        sizes = got[1]
        start = place(self.path, got, self.first)
        if start is None:
            hd.say("ch%d: no sharper copy: cannot tell where in the clip the game is" % self.c)
            return
        with open(copy, "rb") as f:
            info = hdvideo.mp4_info(f)
        if not info:
            return
        w, h, frames, num, den = info
        size = w * h * 3 // 2
        # one frame more or less is what making a copy lets through (core/hd_videos.py)
        if abs(frames - len(sizes)) > 1 or w & 1 or h & 1 or size > hdvideo.SLOT_BYTES:
            hd.say("ch%d: no sharper copy: it has %d frames, the clip %d" % (self.c, frames, len(sizes)))
            return
        head = (hd.head(copy) or []) if not start else []
        keep = [] if not start and not head else None
        # to the middle of the frame before, so rounding cannot take the wrong one
        seek = ["-ss", "%.6f" % ((start - 0.5) * den / num)] if start else []
        if self.over:
            return
        self.p = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error"] + seek
            + ["-i", copy, "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo",
               "-pix_fmt", "yuv420p", "pipe:1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0)
        try:                                # the game and its own clip come first
            os.setpriority(os.PRIO_PROCESS, self.p.pid, 5)
            import fcntl
            fcntl.fcntl(self.p.stdout, 1031, 1 << 20)       # F_SETPIPE_SZ
        except (ImportError, AttributeError, OSError):
            pass
        for i, frame in enumerate(head):
            k = self.slot(i)
            if k is None or not self.in_order(i, start, sizes):
                return
            if self.holds(i, k):
                hd.put(lay.hd, self.c, k, 0)
                at = lay.frame(self.c, k)
                hd.m[at:at + size] = frame
                self.publish(i, k, w, h)
        buf = bytearray(size)
        view = memoryview(buf)
        for i in range(len(sizes) - start):
            got = 0
            while got < size:
                part = self.p.stdout.readinto(view[got:])
                if not part:
                    return
                got += part
            if keep is not None:
                keep.append(bytes(buf))
                if len(keep) >= min(hd.HEAD_N, len(sizes)):
                    hd.keep(copy, keep)
                    keep = None
            if i < len(head):
                continue
            k = self.slot(i)
            if k is None or not self.in_order(i, start, sizes):
                return
            if not self.holds(i, k):
                self.late += 1              # shown and gone already
                continue
            hd.put(lay.hd, self.c, k, 0)
            at = lay.frame(self.c, k)
            hd.m[at:at + size] = buf
            self.publish(i, k, w, h)


class ClipLog:
    """padvid.log in Spike 2's words, for clipwatch.py (PAD-1183):
        [padvid 12.34] ch1 serving 1920x1080 121 frames <file> (30.00 fps)
    Its first line carries the time it was started to the hundredth, which is
    how the reader tells this run's log from the last one's. `tree` is the
    card's tree the game's /games is mounted from (s3run.sh's TREE): a clip's
    length is read off its own file there when the guest could not say."""

    def __init__(self, path, tree=None):
        self.path = path
        self.tree = tree
        self.edits = os.path.join(os.path.dirname(path), "games.up")
        self.lengths = {}
        self.t0 = time.time()
        try:
            self.f = open(path, "w", buffering=1)
            self.f.write("[padvid 0.00] s3vidhost started %.2f\n" % self.t0)
            os.chmod(path, 0o644)
        except OSError:
            self.f = None

    def length(self, path):
        if path not in self.lengths:
            self.lengths[path] = qt_length(self.file(path)) if self.file(path) else (0, 0.0)
        return self.lengths[path]

    def file(self, path):
        """The clip the game knows as *path*: the changed one, else the card's."""
        if not self.tree or not path.startswith("/games/"):
            return None
        edit = os.path.join(self.edits, path[len("/games/"):])
        return edit if os.path.isfile(edit) else os.path.join(self.tree, path.lstrip("/"))

    def serving(self, c, w, h, path, frames, fps):
        if self.f is None or not path:
            return
        if not frames or not fps:
            frames, fps = self.length(path)
        try:
            self.f.write("[padvid %.2f] ch%d serving %dx%d %d frames %s%s\n" % (
                time.time() - self.t0, c, w, h, frames, path,
                " (%.2f fps)" % fps if fps else ""))
        except OSError:
            pass


def main():
    if sys.argv[1] == "--new-session":
        sys.exit(new_session(sys.argv[2]))
    feed, vid = sys.argv[1], sys.argv[2]
    log = open(sys.argv[3], "a", buffering=1) if len(sys.argv) > 3 else sys.stderr
    s = Shm(feed, vid)
    say = lambda m: log.write("%8.3f %s\n" % (time.time() - t0, m))
    t0 = time.time()
    say("s3vidhost: feed %s, frames %s" % (feed, vid))
    # PAD-1183: the virtual playfield's CLIPS list reads Spike 2's padvid.log
    # (tools/spike2_emu/clipwatch.py): one `serving` line per clip start,
    # beside the feed in the slot's directory (the window's PAD_LOGDIR)
    clips = ClipLog(os.path.join(os.path.dirname(os.path.abspath(feed)), "padvid.log"),
                    sys.argv[4] if len(sys.argv) > 4 else None)
    dec = [None] * CH
    spares = Spares(s, log)
    # PAD-2532: "Sharper picture" on the Emulate tab. s3run.sh passes the size,
    # the store and the block the renderer reads the bigger frames from
    hd = None
    if os.environ.get("PAD_VID_HD_SHM") and os.environ.get("PAD_VID_HD_STORE"):
        try:
            hd = Hd(os.environ["PAD_VID_HD_SHM"], int(os.environ.get("PAD_VID_HD_SIZE") or 2160),
                    os.environ["PAD_VID_HD_STORE"], say)
            say("sharper videos: %dp copies from %s" % (hd.size, hd.store))
        except (OSError, ValueError) as e:
            say("sharper videos: no memory for them (%s) - showing the originals" % e)
    seen = [0] * CH
    # PAD-1213: when each stream was opened (or flushed) and its first frame
    # not yet seen - "first frame N ms after open" is what the game's own
    # ~70 ms wait is measured against
    asked = [None] * CH
    opened = [False] * CH                   # no packet since the open yet
    alive = 0
    while True:
        busy = False
        for c in range(CH):
            if s.fget(c, OPEN_GEN) != s.fget(c, OPEN_ACK):
                if dec[c]:
                    dec[c].kill()
                    dec[c] = None
                codec, w, h = s.fget(c, CODEC), s.fget(c, WIDTH), s.fget(c, HEIGHT)
                s.fset(c, PKT_R, s.fget(c, PKT_W))
                s.fset(c, DATA_R, s.fget(c, DATA_W))
                s.fset(c, FRAMES_OUT, 0)
                s.vset(c, P_WRITE, 0)
                s.vset(c, P_EOS, 0)
                s.slotmap_reset(c)
                ok = codec in (HEVC, H264) and 0 < w <= MAX_W and 0 < h <= MAX_H
                if ok:
                    s.vset(c, P_W, w)
                    s.vset(c, P_H, h)
                    s.vset(c, P_FB, w * h + 2 * ((w + 1) // 2) * ((h + 1) // 2))
                    dec[c] = spares.take(c, codec, w, h, s.extra(c))
                    if hd:
                        dec[c].hd = hd.begin(c, clips.file(s.clip(c)[0]), 0)
                    asked[c] = (time.time(), 0, "open")
                    say("ch%d: open %s %dx%d, %d bytes of extradata (NAL length %d)" % (
                        c, "hevc" if codec == HEVC else "h264", w, h, len(s.extra(c)), dec[c].nl))
                    clips.serving(c, w, h, *s.clip(c))
                else:
                    say("ch%d: open REFUSED codec %d %dx%d (beyond the %dx%d ring slot)" % (
                        c, codec, w, h, MAX_W, MAX_H))
                s.fset(c, FLUSH_ACK, s.fget(c, FLUSH_GEN))
                s.fset(c, OPEN_ACK, s.fget(c, OPEN_GEN))
                opened[c] = True
                busy = True
            if s.fget(c, FLUSH_GEN) != s.fget(c, FLUSH_ACK):
                d = dec[c]
                if d:
                    d.kill()
                    dec[c] = spares.take(c, s.fget(c, CODEC), d.w, d.h, s.extra(c))
                    asked[c] = (time.time(), s.fget(c, FRAMES_OUT), "seek")
                base, wrote = s.fget(c, FLUSH_BASE), s.vget(c, P_WRITE)
                if s.fget(c, SLOTMAP_HOST):
                    # the frames the game never took are dropped: their slots
                    # are free again (the ones it holds stay busy until released)
                    for n in range(base, wrote):
                        s.set_busy(c, s.slot_of(c, n), 0)
                s.vset(c, P_WRITE, base)
                s.vset(c, P_EOS, 0)
                if hd and d:
                    dec[c].hd = hd.begin(c, clips.file(s.clip(c)[0]), base)
                s.fset(c, FLUSH_ACK, s.fget(c, FLUSH_GEN))
                busy = True
            if s.fget(c, CLOSED) and dec[c]:
                dec[c].kill()
                dec[c] = None
                asked[c] = None
                say("ch%d: closed after %d frames" % (c, s.fget(c, FRAMES_OUT)))
            d = dec[c]
            while d and s.fget(c, PKT_R) != s.fget(c, PKT_W):
                k = s.fget(c, PKT_R)
                pos, size, flags = s.pkt(c, k)
                raw = s.data(c, pos, size) if not flags & PKT_EOF else b""
                if os.environ.get("PAD_S3_VID_DUMP"):
                    with open(os.path.join(os.environ["PAD_S3_VID_DUMP"], "ch%d.raw" % c), "ab") as rf:
                        rf.write(struct.pack("<IIII", k, pos, size, flags) + raw)
                item = None if flags & PKT_EOF else annexb(raw, d.nl)
                if opened[c]:
                    opened[c] = False
                    lead = [] if flags & (PKT_EOF | PKT_KEY) else lead_in(clips.file(s.clip(c)[0]), raw)
                    if lead:
                        d.skip = len(lead)
                        d.put(b"".join(annexb(p, d.nl) for p in lead))
                        say("ch%d: opened mid-clip, %d packets in" % (c, len(lead)))
                if not d.put(item):
                    break
                if d.hd and item is not None:
                    d.hd.packet(raw, flags & PKT_KEY, d.skip)
                s.fset(c, PKT_R, k + 1)
                if size:
                    s.fset(c, DATA_R, pos + size)
                busy = True
            fo = s.fget(c, FRAMES_OUT)
            if asked[c] is not None and fo > asked[c][1]:
                say("ch%d: first frame %d ms after %s" % (c, (time.time() - asked[c][0]) * 1000, asked[c][2]))
                asked[c] = None
            if d and fo and fo // 900 != seen[c] // 900:
                say("ch%d: %d frames decoded" % (c, fo))
            seen[c] = fo
        alive += 1
        struct.pack_into("<I", s.f, 8, alive)
        struct.pack_into("<I", s.v, 8, alive)
        if not busy:
            time.sleep(0.002)


if __name__ == "__main__":
    main()
