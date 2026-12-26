"""The picture on a machine whose game draws straight to the display (KMS), read over remote access (PAD-2503).

A Stern Spike 3 game has no window system: it draws into buffers of the graphics chip and tells the kernel which one
the display shows.  ``/dev/fb0`` there is the boot console's.  The kernel lets root look up the buffer on show and
map it for reading, whoever made it, so a small Python program run on the machine does that.  It is sent as the
command itself: nothing is put on the card, and the machines that draw this way have a Python of their own (Spike 3:
3.12, without zlib; Chicago Gaming: 2.7, hence the old-fashioned code in it).

It only reads: it gives up at once the control of the display an open can hand it, and lets go of the buffer after
every picture so the game's memory is never held.  It runs at the lowest priority.
"""

#: The program, for Python 2.7 and 3.  Arguments: the longest side to send, pictures a second at most, seconds to run
#: (0: one picture).  It writes ``frame WIDTH HEIGHT BITS STRIDE ORDER`` and the pixels, or ``none WHY``.
READER = r'''
import array, fcntl, glob, mmap, os, struct, sys, time
side, rate, secs = int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
def io(fd, nr, data, way=3, base=0x64):
    b = bytearray(data)
    fcntl.ioctl(fd, (way << 30) | (len(b) << 16) | (base << 8) | nr, b, True)
    return b
def say(b):
    b = memoryview(b)
    while len(b):
        b = b[os.write(1, b):]
def stop(why):
    say(("none %s\n" % why).encode()); sys.exit(0)
def ids(fd, nr, fmt, nptr, at, ncount):
    b = io(fd, nr, bytearray(struct.calcsize(fmt)))
    n = struct.unpack_from("<I", b, nptr + 4 * at)[0]
    if not n:
        return []
    a = array.array("I", [0] * n)
    c = bytearray(len(b))
    struct.pack_into("<Q", c, 8 * at, a.buffer_info()[0])
    struct.pack_into("<I", c, nptr + 4 * at, n)
    io(fd, nr, c)
    return a.tolist()
def shown(fd):
    best = (0, 0)
    for c in ids(fd, 0xA0, "<4Q8I", 32, 1, 4):
        b = io(fd, 0xA1, struct.pack("<Q24I", 0, 0, c, *([0] * 22)))
        fb = struct.unpack_from("<I", b, 16)[0]
        if fb:
            best = max(best, (size(fd, fb), fb))
    try:
        io(fd, 0x0D, struct.pack("<2Q", 2, 1), 1)
        planes = ids(fd, 0xB5, "<Q2I", 8, 0, 1)
    except (IOError, OSError):
        planes = []
    for p in planes:
        fb, crtc = struct.unpack_from("<2I", io(fd, 0xB6, struct.pack("<6IQ", p, 0, 0, 0, 0, 0, 0)), 4)[::-1]
        if fb and crtc:
            best = max(best, (size(fd, fb), fb))
    return best[1]
def close(fd, handles):
    for h in set(handles):
        if h:
            io(fd, 0x09, struct.pack("<2I", h, 0), 1)
def info(fd, fb):
    try:
        b = io(fd, 0xCE, struct.pack("<18I4Q", fb, *([0] * 21)))
        v = struct.unpack("<18I4Q", bytes(b))
        return v[1], v[2], v[3], v[9], v[13], v[5:9], (v[18] if v[4] & 2 else 0)
    except (IOError, OSError):
        v = struct.unpack("<7I", bytes(io(fd, 0xAD, struct.pack("<7I", fb, 0, 0, 0, 0, 0, 0))))
        four = {(16, 16): 0x36314752, (32, 24): 0x34325258, (32, 32): 0x34325241}.get((v[4], v[5]), 0)
        return v[1], v[2], four, v[3], 0, (v[6],), 0
def size(fd, fb):
    v = info(fd, fb)
    close(fd, v[5])
    return v[0] * v[1]
def mapped(fd, h, n):
    try:
        p = struct.unpack("<3i", bytes(io(fd, 0x2D, struct.pack("<2Ii", h, os.O_CLOEXEC if hasattr(os, "O_CLOEXEC") else 0, -1))))[2]
        try:
            m = mmap.mmap(p, n, mmap.MAP_SHARED, mmap.PROT_READ)
        except Exception:
            os.close(p)
            raise
        return m, p
    except (IOError, OSError, ValueError):
        b = io(fd, 0xB3, struct.pack("<2IQ", h, 0, 0))
        return mmap.mmap(fd, n, mmap.MAP_SHARED, mmap.PROT_READ, offset=struct.unpack_from("<Q", b, 8)[0]), -1
def sync(p, flags):
    if p >= 0:
        try:
            io(p, 0, struct.pack("<Q", flags), 1, 0x62)
        except (IOError, OSError):
            pass
def frame(fd):
    fb = shown(fd)
    if not fb:
        return None
    w, h, four, pitch, at, handles, mod = info(fd, fb)
    try:
        if not handles[0]:
            stop("the display's picture can only be read by root")
        if mod not in (0, 0xffffffffffffff):
            stop("its picture is stored in tiles (%x)" % mod)
        kind = {0x36314752: (16, "bgr"), 0x34325258: (32, "bgr"), 0x34325241: (32, "bgr"),
                0x34324258: (32, "rgb"), 0x34324241: (32, "rgb")}.get(four)
        if not kind:
            stop("its colours are in a form this app does not read (%x)" % four)
        px = kind[0] // 8
        k = max(1, -(-max(w, h) // side))
        m, p = mapped(fd, handles[0], at + pitch * h)
        try:
            sync(p, 1)
            rows = []
            for y in range(0, h, k):
                r = m[at + y * pitch:at + y * pitch + w * px]
                if k > 1:
                    r = array.array("H" if px == 2 else "I", r)[::k]
                    r = r.tobytes() if hasattr(r, "tobytes") else r.tostring()
                rows.append(r)
            sync(p, 5)
        finally:
            m.close()
            if p >= 0:
                os.close(p)
    finally:
        close(fd, handles)
    return ("frame %d %d %d %d %s\n" % (len(rows[0]) // px, len(rows), kind[0], len(rows[0]), kind[1])).encode(), b"".join(rows)
try:
    os.nice(19)
except OSError:
    pass
why, fd = "nothing is on its display", -1
for name in sorted(glob.glob("/dev/dri/card*")):
    try:
        fd = os.open(name, os.O_RDWR)
    except OSError:
        why = "%s could not be opened" % name
        continue
    try:
        io(fd, 0x1F, b"", 0)
    except (IOError, OSError):
        pass
    try:
        if shown(fd):
            break
    except (IOError, OSError):
        pass
    os.close(fd)
    fd = -1
if fd < 0:
    stop(why)
until, blank = time.time() + secs, 0
while 1:
    t = time.time()
    try:
        got = frame(fd)
    except (IOError, OSError) as e:
        got, why = None, "its display could not be read (%s)" % e
    if got:
        blank = 0
        say(got[0]); say(got[1])
    else:
        blank += 1
        if not secs or blank > 50:
            stop(why)
    if time.time() >= until:
        break
    time.sleep(max(0.02, 1 / rate - (time.time() - t)))
'''

#: Shell words that print ``drm`` when the machine has a display of the kernel's own.  A Spike 2's graphics chip has
#: no such display (its game draws into /dev/fb0), whatever its kernel lists.
PROBE = ('if [ ! -e /dev/galcore ] && ls -d /sys/class/drm/card*-* >/dev/null 2>&1; then echo drm; fi\n')


class DrmError(Exception):
    """The machine gave no picture; the text says why."""


def command(side, rate=1, seconds=0):
    """The shell words that run :data:`READER`; ``none no-python`` where the machine has no Python."""
    script = "'" + READER.strip().replace("'", "'\"'\"'") + "'"
    return ('export PATH=/usr/local/bin:/usr/bin:/bin:$PATH; for p in python3 python2 python2.7 python; do '
            'command -v $p >/dev/null 2>&1 && exec $p -c %s %d %s %s 2>/dev/null; done; echo none no-python'
            % (script, side, rate, seconds))


def read_frame(read):
    """``(raw, geo)`` of the next picture, *read* being a function of a byte count that answers that many bytes or
    fewer at the end; ``None`` at the end.  :class:`DrmError` with the machine's own reason."""
    line = b''
    while not line.endswith(b'\n'):
        got = read(1)
        if not got:
            if line:
                raise DrmError('it stopped sending')
            return None
        line += got
        if len(line) > 400:
            raise DrmError('it sent something else than a picture')
    words = line.decode('utf-8', 'replace').split()
    if words[:1] == ['none']:
        why = line.decode('utf-8', 'replace')[5:].strip()
        raise DrmError('it has no Python to read its display with' if why == 'no-python' else why)
    if len(words) != 6 or words[0] != 'frame':
        raise DrmError('it sent something else than a picture')
    w, h, bpp, stride = map(int, words[1:5])
    raw = read(stride * h)
    if len(raw) < stride * h:
        return None
    return raw, dict(width=w, height=h, bpp=bpp, stride=stride, pan_y=0, order=words[5])
