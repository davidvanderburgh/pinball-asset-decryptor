"""What a Stern SAM game plays, for the Emulate tab's Sound and video log (PAD-2754).

PinMAME doesn't say which sound a SAM game starts, but it hands over what the game sends out of its serial port. So the
temporary copy of the game file it plays gets a few instructions more: the step of the game's sound program that starts a
recording (PLAY: a voice and where the recording is) also sends those five bytes out of SERIAL A. That step is the same
code in every SAM game, found by what it does and not by its place. The user's own file is never changed, and the copy
is only ever played here: a machine's serial port would be far too slow for it.

The names are Extract's: ``idxNNNN`` is the recording's place in the file, and a song stored in pieces is one line with
the whole song's name.
"""
import bisect
import struct
import time

from . import sam_sound
from ..stern import sam_feed_patch as F

MARK = b"\xf8\x5a"
FRAME = len(MARK) + 6                           # then the voice, four bytes of address, and the five's sum
#: a recording this long that starts again as it ends is the same music going round
LOOP_SECS = 5.0

PUSH, MOV, LDR = 0xE92D4070, 0xE1A06000, 0xE5963000      # push {r4-r6, lr}; mov r6, r0; ldr r3, [r6, #place]
STUB = (
    0xE92D403F,                                 # push {r0-r5, lr}
    0xE5904000,                                 # ldr r4, [r0, #place]       the voice, then the recording's address
    0xE59F5084,                                 # ldr r5, [pc, #132]         SERIAL A
    0xE3A01D23,                                 # mov r1, #0x8c0             8 bits, no parity
    0xE5851004,                                 # str r1, [r5, #4]
    0xE3A01001,                                 # mov r1, #1                 as fast as it goes: nothing but PinMAME listens
    0xE5851020,                                 # str r1, [r5, #0x20]
    0xE3A01040,                                 # mov r1, #0x40              sending on
    0xE5851000,                                 # str r1, [r5]
    0xE3A010F8,                                 # mov r1, #0xf8
    0xEB00000F,                                 # bl put
    0xE3A0105A,                                 # mov r1, #0x5a
    0xEB00000D,                                 # bl put
    0xE3A03000,                                 # mov r3, #0
    0xE3A02000,                                 # mov r2, #0
    0xE7D41002,                                 # next: ldrb r1, [r4, r2]
    0xE0833001,                                 # add r3, r3, r1
    0xEB000008,                                 # bl put
    0xE2822001,                                 # add r2, r2, #1
    0xE3520005,                                 # cmp r2, #5
    0x1AFFFFF9,                                 # bne next
    0xE1A01003,                                 # mov r1, r3
    0xEB000003,                                 # bl put
    0xE8BD403F,                                 # pop {r0-r5, lr}
    PUSH, MOV,                                  # what the jump here replaced
    0xEA000007,                                 # b back
    0xE3A0CA01,                                 # put: mov ip, #0x1000       never waits for ever
    0xE5950014,                                 # ready: ldr r0, [r5, #0x14]
    0xE3100002,                                 # tst r0, #2
    0x1A000001,                                 # bne send
    0xE25CC001,                                 # subs ip, ip, #1
    0x1AFFFFFA,                                 # bne ready
    0xE5C5101C,                                 # send: strb r1, [r5, #0x1c]
    0xE1A0F00E,                                 # mov pc, lr
    F.JUMP, 0,                                  # back: to the game's own third instruction
    F.PORT_A,
)
BACK = len(STUB) - 2


def find(data):
    """The PLAY step's place in the file; :class:`..stern.sam_feed_patch.NotFound` when it is missing or not alone."""
    w = struct.unpack("<%dI" % (F.PROGRAM // 4), bytes(data[:F.PROGRAM]).ljust(F.PROGRAM, b"\xff"))
    got = []
    for i, x in enumerate(w):
        if x != PUSH or w[i + 1:i + 2] != (MOV,) or w[i + 2] & 0xFFFFF000 != LDR:
            continue
        body = w[i + 3:i + 45]
        # out of the address come the bank (its top byte) and the place in the bank the CPU sees; 8 voices
        if all(any(y & 0xFFF00FFF == want for y in body) for want in (0xE3C004FF, 0xE2800512, 0xE3500007)):
            got.append(i * 4)
    return F._one(got, "step that starts a sound")


def patch(image):
    """Put the listener into *image* (a bytearray of the whole game file) and make its checksums right again."""
    site = find(image)
    place = struct.unpack_from("<I", image, site + 8)[0] & 0xFFF
    code = list(STUB)
    code[1] |= place
    code[BACK] = site + 8
    code = struct.pack("<%dI" % len(code), *code)
    at = F._room(image, len(code))
    trailer, changed = sam_sound.has_trailer(image), []
    for where, new in ((at, code), (site, struct.pack("<II", F.JUMP, F.FLASH + at))):
        changed.append((where, where + len(new), sum(new) - sum(image[where:where + len(new)])))
        image[where:where + len(new)] = new
    sam_sound.fix_checksums(image, changed, trailer)


class Heard:
    """Makes the log's lines of what the game sends."""

    def __init__(self, data, now=time.monotonic):
        self._now, self._buf, self._last = now, b"", {}
        self.bank = sam_sound.read_bank(data)
        self._at = [s.offset for s in self.bank.samples]
        self._song = {}
        for n, song in enumerate(sam_sound.songs(data, self.bank)):
            for k in song.pieces:
                self._song.setdefault(k, (n, song.sound))

    def feed(self, data):
        """The lines in the bytes *data*, which may end in the middle of one."""
        self._buf += data
        out = []
        while True:
            at = self._buf.find(MARK)
            if at < 0:
                self._buf = self._buf[-1:]
                return out
            self._buf = self._buf[at:]
            if len(self._buf) < FRAME:
                return out
            got = self._buf[2:7]
            if sum(got) & 0xFF != self._buf[7]:             # something the game printed itself
                self._buf = self._buf[1:]
                continue
            self._buf = self._buf[FRAME:]
            ev = self._line(got[0], struct.unpack("<I", got[1:])[0])
            if ev:
                out.append(ev)

    def _line(self, voice, pointer):
        off = sam_sound.file_offset(pointer)
        i = bisect.bisect_left(self._at, off)
        if i == len(self._at) or self._at[i] != off:
            return None
        secs, now = self.bank.samples[i].seconds, self._now()
        what = ("song",) + self._song[i] if i in self._song else ("sound", i)
        key = what if what[0] == "song" else voice
        before, until = self._last.get(key, (None, 0.0))
        self._last[key] = (what, now + secs + 0.5)
        if before == what and now < until and (what[0] == "song" or secs >= LOOP_SECS):
            return None                                     # the song's next piece, or the music going round
        if what[0] == "song":
            return {"k": "music", "f": "song%02d - sound%04d" % what[1:], "ch": voice}
        return {"k": "sound", "id": i, "ch": voice}
