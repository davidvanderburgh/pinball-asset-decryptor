#!/usr/bin/env python3
"""jjpaudiocap.py - what a MUTED JJP rig plays, measured, never heard (PAD-1352).

audio.sh with PAD_AUDIO=0 and JJP_AUDIO_CAPTURE=<path in the jail> points ALSA's
default PCM at the file plugin over the null device: the game stays silent and
everything it plays is written to that path as a WAV stream.  The null device
takes audio as fast as it is given, so a plain file grows hundreds of MB a
minute and its timing is meaningless.  Make the path a FIFO and run this on it
instead: it reads the stream at the stream's own byte rate, which paces the
game's mixer to the wall clock, and writes one line per 100 ms:

    <unix time> <rms> <level at each --tone Hz> ...

(levels: Goertzel magnitude, normalised to 0..1 of full scale).  So a proof run
can say "880 Hz rose when the mode started, 330 Hz while it ran, gone after".

    jjpaudiocap.py --fifo /var/tmp/jjp_run/jjpe/temp/pad_audio.fifo --out cap.txt --tone 330 --tone 880

--wav <prefix> also keeps what was played, still unheard: <prefix>.<n>.wav for the
n-th stream, one 100 ms piece per line of --out (line k of a stream is k/10 s into
its file).  A recording of a muted run gets its sound that way (PAD-1948).

Root, on the WSL host.  Make the FIFO (mkfifo) before the game starts; every
client that opens the default PCM (the game, a boot script's aplay) is a new
WAV stream on it, so this reopens it at each end.  Stops on SIGTERM.
"""
import argparse
import math
import os
import signal
import struct
import sys
import time


def goertzel(samples, rate, freq):
    """Magnitude of `freq` in `samples` (floats, -1..1), 0..1 of a full-scale sine."""
    n = len(samples)
    if not n:
        return 0.0
    k = 2.0 * math.cos(2.0 * math.pi * freq / rate)
    s1 = s2 = 0.0
    for x in samples:
        s0 = x + k * s1 - s2
        s2, s1 = s1, s0
    power = s1 * s1 + s2 * s2 - k * s1 * s2
    return 2.0 * math.sqrt(max(power, 0.0)) / n


def parse_header(fh):
    """A WAV header off a stream -> (format, channels, rate, bits) or None at EOF."""
    riff = fh.read(12)
    if len(riff) < 12 or riff[:4] != b"RIFF" or riff[8:12] != b"WAVE":
        return None
    fmt = None
    while True:
        hd = fh.read(8)
        if len(hd) < 8:
            return None
        cid, size = hd[:4], struct.unpack("<I", hd[4:])[0]
        if cid == b"fmt ":
            body = fh.read(size)
            tag, ch, rate, _br, _ba, bits = struct.unpack("<HHIIHH", body[:16])
            fmt = (tag, ch, rate, bits)
        elif cid == b"data":
            return fmt
        else:
            fh.read(size)


def decode(buf, tag, ch, bits):
    """Interleaved frames -> mono floats."""
    if tag == 3 and bits == 32:
        vals = struct.unpack("<%df" % (len(buf) // 4), buf[:len(buf) // 4 * 4])
    elif bits == 16:
        vals = [v / 32768.0 for v in struct.unpack("<%dh" % (len(buf) // 2), buf[:len(buf) // 2 * 2])]
    elif bits == 32:
        vals = [v / 2147483648.0 for v in struct.unpack("<%di" % (len(buf) // 4), buf[:len(buf) // 4 * 4])]
    else:
        return []
    return [sum(vals[i:i + ch]) / ch for i in range(0, len(vals) - ch + 1, ch)]


def floats(buf):
    """Do these 32-bit samples read as floats?  Sound as floats sits within a few units of 0;
    integer samples read as floats are huge, not numbers, or vanishingly small."""
    vals = [v for v in struct.unpack("<%df" % (len(buf) // 4), buf[:len(buf) // 4 * 4]) if v != 0.0]
    good = sum(1 for v in vals if 1e-10 < abs(v) <= 16.0)        # a NaN compares false
    return bool(vals) and good >= 0.99 * len(vals)


def wav_open(path, ch, rate):
    """A 16-bit WAV being written; wav_close fills in its sizes."""
    fh = open(path, "wb", buffering=0)      # its length says how much has played (clipcap.py)
    fh.write(b"RIFF" + bytes(4) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ch * 2, ch * 2, 16)
             + b"data" + bytes(4))
    return fh


def wav_close(fh):
    size = fh.tell()
    fh.seek(4)
    fh.write(struct.pack("<I", size - 8))
    fh.seek(40)
    fh.write(struct.pack("<I", size - 44))
    fh.close()


def to_s16(buf, tag, bits):
    """Interleaved frames as they came -> 16-bit little-endian."""
    if bits == 16:
        return buf[:len(buf) // 2 * 2]
    n = len(buf) // 4
    if tag == 3:
        vals = [max(-32768, min(32767, int(v * 32767))) for v in struct.unpack("<%df" % n, buf[:n * 4])]
    else:
        vals = [v >> 16 for v in struct.unpack("<%di" % n, buf[:n * 4])]
    return struct.pack("<%dh" % n, *vals)


F_SETPIPE_SZ = 1031


def raw_format(path):
    """What a stream with no header is: *path* says "rate channels" once the game has opened its sound, and "f32" after
    them for floats. 44100 2 when it has not after 10 s."""
    for _ in range(100):
        try:
            with open(path) as f:
                said = f.read().split()
            rate, ch = (int(v) for v in said[:2])
            return (3, ch, rate, 32) if said[2:] == ["f32"] else (1, ch, rate, 16)
        except (OSError, ValueError):
            time.sleep(0.1)
    return 1, 2, 44100, 16


def game_speed(block):
    """What says the speed the game runs at, from its run's control block (../replay/replayclock.py). Held or without a
    block yet: 1, so its mixer is never kept waiting."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "replay"))
    import replayclock
    b = replayclock.Block(block)
    return lambda: b.speed() or 1.0


def run(fifo, out, tones, step=0.1, wav=None, live=False, raw=None, speed=None):
    """*live*: next to nothing waits in the pipe, so what is kept is what plays now, and <wav>.fmt says "rate channels".
    *speed*: says how fast the game runs now; its sound is taken that much faster (PAD-2803)."""
    step = 0.03 if live else step
    nstream = 0
    with open(out, "a", buffering=1) as log:
        while True:
            with (open_small(fifo) if live else open(fifo, "rb")) as fh:
                if live:
                    fh = Whole(fh)
                fmt = raw_format(raw) if raw else parse_header(fh)
                if not fmt:
                    continue
                tag, ch, rate, bits = fmt
                log.write("# stream %s: format %d, %d ch, %d Hz, %d bit\n" % (time.strftime("%H:%M:%S"), tag, ch, rate, bits))
                keep = None
                if wav and bits in (16, 32):
                    nstream += 1
                    keep = wav_open("%s.%d.wav" % (wav, nstream), ch, rate)
                    log.write("# wav %s.%d.wav\n" % (wav, nstream))
                    if live:
                        with open(wav + ".fmt", "w") as f:
                            f.write("%d %d\n" % (rate, ch))
                try:
                    stream(fh, log, tones, step, fmt, keep, speed)
                finally:
                    if keep:
                        wav_close(keep)


def open_small(fifo):
    """*fifo* open for reading with room for next to nothing in it, once a game writes to it. The room is set before the
    game's first write: Linux does not shrink a pipe that holds more than that already (PAD-2376: a game that writes
    its sound in one go ended the capture here)."""
    import fcntl
    import select
    fh = open(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK), "rb", buffering=0)
    try:
        fcntl.fcntl(fh, F_SETPIPE_SZ, 4096)
    except OSError:
        pass                    # it plays on through a bigger pipe
    poll = select.poll()
    poll.register(fh, select.POLLIN)
    poll.poll()
    os.set_blocking(fh.fileno(), True)
    return fh


class Whole:
    """Reads of a raw pipe that return all they were asked for, but at the end."""

    def __init__(self, fh):
        self.fh = fh

    def read(self, n):
        out = b""
        while len(out) < n:
            got = self.fh.read(n - len(out))
            if not got:
                break
            out += got
        return out


def stream(fh, log, tones, step, fmt, keep, speed=None):
    """One stream, at its own byte rate, times *speed*(): a piece of `keep` and a line of `log` per step. With *speed*
    the levels are left out: at 4x there is no time to spare for them."""
    tag, ch, rate, bits = fmt
    chunk = int(rate * step) * ch * bits // 8
    t_next = time.time()
    sure = not (tag == 1 and bits == 32)
    while True:
        buf = fh.read(chunk)
        if not buf:
            break
        if not sure and any(buf):
            # ALSA's file plugin heads float samples as plain PCM (PAD-1948: the game's mixer is
            # float, and read as integers it measured and sounded like noise)
            sure = True
            if floats(buf):
                tag = 3
                log.write("# its 32-bit samples are floats\n")
        if keep:
            keep.write(to_s16(buf, tag, bits))
        if speed:
            t_next += step / speed()
            delay = t_next - time.time()
            if delay > 0:
                time.sleep(delay)
            elif delay < -1:
                t_next = time.time()
            continue
        mono = decode(buf, tag, ch, bits)
        rms = math.sqrt(sum(x * x for x in mono) / len(mono)) if mono else 0.0
        lv = " ".join("%.4f" % goertzel(mono, rate, f) for f in tones)
        log.write("%.2f %.4f %s\n" % (time.time(), rms, lv))
        t_next += step
        delay = t_next - time.time()
        if delay > 0:
            time.sleep(delay)
        elif delay < -1:
            t_next = time.time()      # fell behind (a busy host): keep real time from here


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fifo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tone", type=float, action="append", default=[])
    ap.add_argument("--wav", help="keep each stream as <prefix>.<n>.wav (16-bit)")
    ap.add_argument("--live", action="store_true", help="keep the sound as it plays, for a video (PAD-2469)")
    ap.add_argument("--raw", metavar="FILE", help="the stream has no header; FILE says \"rate channels\" (16-bit) or \"rate channels f32\"")
    ap.add_argument("--clock", metavar="BLOCK", help="the game's speed (../replay/replayclock.py): its sound is taken as fast as it runs")
    a = ap.parse_args(argv)
    if not os.path.exists(a.fifo):
        os.mkfifo(a.fifo)

    def stop(*_):
        raise KeyboardInterrupt        # so a kept WAV is closed whole

    signal.signal(signal.SIGTERM, stop)
    try:
        run(a.fifo, a.out, a.tone, wav=a.wav, live=a.live, raw=a.raw,
            speed=game_speed(a.clock) if a.clock else None)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
