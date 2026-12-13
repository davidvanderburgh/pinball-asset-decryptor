"""jjpblock.py - the shared block (jjpshm.h) for Python, without tkinter.

The C header is the one definition of the block.  This module reads its sizes
out of jjpshm.h and derives every field offset from them, so a table-side
consumer, the recorder (jjprec.py) and the matrix UI (jjpsw.py) all agree with
the drivers.  tests/test_jjp_block.py compiles the header and checks every
offset here against offsetof().

What a consumer reads (PAD-1925; see DEVICES.md for the boards themselves):

  out_state(board, fb, mask)   one OUT bit decoded: off / pulse(ms) / on /
                               hold(duty), from the per-bit timing the drivers
                               publish - so a 32 ms trough kick and a 25 %
                               flipper hold are told apart without polling at
                               1 kHz
  out_timing(board, k)         the raw numbers behind that: last rise, last
                               fall, last pulse length, total high time
  unit_frame(kind, unit)       a LilyPad's or stepper board's own last OUT frame
  set_unit_in(kind, unit, f)   the IN frame the game reads back from one
  set_board_in(board, f)       the IN frame for ACC / TOP / TOP2 / LED

out_publish() is the Python twin of jjp_out_publish(): the replay uses it, so a
replayed session lands in the block exactly as the live game's writes did.
"""

import os
import jjpslot  # noqa: E402  this rig slot's own files (PAD-2071)
import re
import struct
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SHM = jjpslot.shm_name()   # a rig slot's own (PAD-2071)


def _parse(header=None):
    text = open(header or os.path.join(HERE, 'jjpshm.h'), encoding='utf-8').read()
    d = {}
    for m in re.finditer(r'^#define\s+(JJP_\w+)\s+(0x[0-9a-fA-F]+|\d+)u?\b',
                         text, re.M):
        d.setdefault(m.group(1), int(m.group(2), 0))
    boards = re.search(r'enum\s*\{(.*?)\}', text, re.S).group(1)
    names = [n.strip().split('=')[0].strip() for n in boards.split(',')
             if n.strip()]
    d['boards'] = {n: i for i, n in enumerate(names) if n != 'JJP_BOARD_COUNT'}
    d['JJP_BOARD_COUNT'] = names.index('JJP_BOARD_COUNT')
    units = re.search(r'enum\s*\{\s*(JJP_UNIT_LILY[^}]*)\}', text).group(1)
    unames = [n.strip().split('=')[0].strip() for n in units.split(',')
              if n.strip()]
    d['JJP_UNIT_KINDS'] = unames.index('JJP_UNIT_KINDS')
    return d


L = _parse()
MAGIC = L['JJP_SHM_MAGIC']
VERSION = L['JJP_SHM_VERSION']
FRAME_LEN = L['JJP_FRAME_LEN']
BOARD_COUNT = L['JJP_BOARD_COUNT']
BOARDS = L['boards']
BOARD_NAMES = {i: n[len('JJP_BOARD_'):].lower() for n, i in BOARDS.items()}
UNIT_KINDS = L['JJP_UNIT_KINDS']
UNIT_MAX = L['JJP_UNIT_MAX']
OUT_BITS = FRAME_LEN * 8
HIST_WRITES = L['JJP_HIST_WRITES']
REC_SLOTS = L['JJP_REC_SLOTS']
IOCTL_REVISION = L['JJP_IOCTL_REVISION']
LED_PAGES = L['JJP_LED_PAGES']
LED_PAGE_FLAG = L['JJP_LED_PAGE_FLAG']
LILY_PAGES = L['JJP_LILY_PAGES']
UNIT_LILY, UNIT_STEP = 0, 1
REC_OUT, REC_IN = 0, 1

BOARD_IO = BOARDS['JJP_BOARD_IO']
BOARD_CAB = BOARDS['JJP_BOARD_CAB']
BOARD_LILY = BOARDS['JJP_BOARD_LILY']
BOARD_STEP = BOARDS['JJP_BOARD_STEP']

# --- the layout, in struct order ------------------------------------------
OFF_MAGIC = 0
OFF_VERSION = 4
OFF_GAME_PID = 8
OFF_IN_FRAME = 12
OFF_OUT = OFF_IN_FRAME + FRAME_LEN
OFF_OUT_CHANGES = OFF_OUT + BOARD_COUNT * FRAME_LEN
OFF_OUT_RISE = OFF_OUT_CHANGES + BOARD_COUNT * 4
OFF_READ_COUNT = OFF_OUT_RISE + BOARD_COUNT * OUT_BITS
OFF_WRITE_COUNT = OFF_READ_COUNT + 4
# JJP4 (PAD-1925) from here on
OFF_OUT_WRITE_US = OFF_WRITE_COUNT + 4
OFF_OUT_RISE_US = OFF_OUT_WRITE_US + BOARD_COUNT * 4
OFF_OUT_FALL_US = OFF_OUT_RISE_US + BOARD_COUNT * OUT_BITS * 4
OFF_OUT_PULSE_US = OFF_OUT_FALL_US + BOARD_COUNT * OUT_BITS * 4
OFF_OUT_HIGH_US = OFF_OUT_PULSE_US + BOARD_COUNT * OUT_BITS * 4
OFF_OUT_RING_N = OFF_OUT_HIGH_US + BOARD_COUNT * OUT_BITS * 4
OFF_OUT_RING = OFF_OUT_RING_N + BOARD_COUNT * 4
OFF_UNIT_OUT = OFF_OUT_RING + BOARD_COUNT * HIST_WRITES * FRAME_LEN
OFF_UNIT_WRITES = OFF_UNIT_OUT + UNIT_KINDS * UNIT_MAX * FRAME_LEN
OFF_UNIT_WRITE_US = OFF_UNIT_WRITES + UNIT_KINDS * UNIT_MAX * 4
OFF_UNIT_IN = OFF_UNIT_WRITE_US + UNIT_KINDS * UNIT_MAX * 4
OFF_BOARD_IN = OFF_UNIT_IN + UNIT_KINDS * UNIT_MAX * FRAME_LEN
OFF_REC_ON = OFF_BOARD_IN + BOARD_COUNT * FRAME_LEN
OFF_REC_HEAD = OFF_REC_ON + 4
OFF_REC_RING = OFF_REC_HEAD + 4
REC = struct.Struct('<IIBBBB%ds' % FRAME_LEN)   # struct jjp_rec
# JJP5 (PAD-1924): per LED page a write counter, then its last frame.
OFF_LED_PAGE_COUNT = OFF_REC_RING + REC_SLOTS * REC.size
OFF_LED_PAGES = OFF_LED_PAGE_COUNT + BOARD_COUNT * LED_PAGES * 4
# JJP6 (PAD-1973): the same per page of every LilyPad unit.
OFF_LILY_PAGE_COUNT = OFF_LED_PAGES + BOARD_COUNT * LED_PAGES * FRAME_LEN
OFF_LILY_PAGES = OFF_LILY_PAGE_COUNT + UNIT_MAX * LILY_PAGES * 4
SHM_SIZE = OFF_LILY_PAGES + UNIT_MAX * LILY_PAGES * FRAME_LEN

U32 = struct.Struct('<I')
M32 = 0xffffffff

# The decoder's windows.  The game rewrites the IO frame about every 1 ms, so a
# board silent for STALE_US has stopped (the history no longer says anything
# about now); a pulse stays reported for PULSE_SHOW_US after it ends so a
# 20 Hz poller still sees a 30 ms kick.
STALE_US = 40_000
PULSE_SHOW_US = 250_000


def now_us():
    """jjp_now_us(): CLOCK_MONOTONIC microseconds, low 32 bits."""
    return int(time.clock_gettime(time.CLOCK_MONOTONIC) * 1_000_000) & M32 \
        if hasattr(time, 'clock_gettime') else int(time.monotonic() * 1e6) & M32


def unit_kind(board):
    return UNIT_LILY if board == BOARD_LILY else \
        UNIT_STEP if board == BOARD_STEP else -1


def unit_of(digits):
    """jjp_unit_of(): jjplp100..115 -> 0..15, jjplp0..15 -> 0..15."""
    n = int(digits, 10) if str(digits).isdigit() else 0
    if n >= 100:
        n -= 100
    return n & (UNIT_MAX - 1)


def rise_index(fb, bitno):
    return fb * 8 + bitno


def _bit_of(mask):
    return (mask & -mask).bit_length() - 1


def decode(level, rise_us, fall_us, pulse_us, write_us, history, now):
    """One OUT bit, decoded.  HISTORY is the bit across the board's recent
    frames, oldest first (0 / 1).  Returns a dict:

      state   'off' | 'pulse' | 'on' | 'hold'
      ms      pulse: the last pulse's length; on: how long it has been high
      duty    hold: bits high over the history (the game's 32-step duty, as a
              fraction 0..1); on: 1.0
    """
    age = (now - write_us) & M32
    fresh = age < STALE_US and len(history) > 1
    if fresh:
        flips = sum(1 for a, b in zip(history, history[1:]) if a != b)
        if flips >= 3:
            return {'state': 'hold', 'ms': None,
                    'duty': round(sum(history) / len(history), 4)}
    if level:
        return {'state': 'on', 'ms': ((now - rise_us) & M32) / 1000.0,
                'duty': 1.0}
    if fall_us and ((now - fall_us) & M32) < PULSE_SHOW_US:
        return {'state': 'pulse', 'ms': pulse_us / 1000.0, 'duty': None}
    return {'state': 'off', 'ms': None, 'duty': 0.0}


class Block:
    """The block over any writable buffer: an mmap of /dev/shm/jjp_switches,
    or a bytearray in tests and in the recorder's snapshot."""

    def __init__(self, buf):
        if len(buf) < SHM_SIZE:
            raise ValueError('block is %d bytes, JJP%d needs %d - a driver older '
                             'than this tool made it; restart the drivers'
                             % (len(buf), VERSION, SHM_SIZE))
        self.buf = buf

    @classmethod
    def open(cls, name=DEFAULT_SHM, create=False):
        import mmap
        path = '/dev/shm' + name
        flags = os.O_RDWR | (os.O_CREAT if create else 0)
        fd = os.open(path, flags, 0o666)
        try:
            if os.fstat(fd).st_size < SHM_SIZE:
                if not create:
                    raise ValueError('%s is %d bytes, JJP%d needs %d - restart '
                                     'the drivers' % (path, os.fstat(fd).st_size,
                                                      VERSION, SHM_SIZE))
                os.ftruncate(fd, SHM_SIZE)
            m = mmap.mmap(fd, SHM_SIZE)
        finally:
            os.close(fd)
        return cls(m)

    # --- scalars ----------------------------------------------------------
    def u32(self, off):
        return U32.unpack_from(self.buf, off)[0]

    def put_u32(self, off, v):
        U32.pack_into(self.buf, off, v & M32)

    def magic_ok(self):
        return self.u32(OFF_MAGIC) == MAGIC

    def init(self):
        """What a driver does to a block with the wrong magic."""
        self.buf[0:SHM_SIZE] = bytes(SHM_SIZE)
        self.buf[OFF_IN_FRAME:OFF_IN_FRAME + L['JJP_DIRECT_BYTES']] = \
            bytes([L['JJP_DIRECT_IDLE']]) * L['JJP_DIRECT_BYTES']
        self.put_u32(OFF_MAGIC, MAGIC)
        self.put_u32(OFF_VERSION, VERSION)

    # --- frames -----------------------------------------------------------
    def out_frame(self, board):
        o = OFF_OUT + board * FRAME_LEN
        return bytes(self.buf[o:o + FRAME_LEN])

    def in_frame(self):
        return bytes(self.buf[OFF_IN_FRAME:OFF_IN_FRAME + FRAME_LEN])

    def unit_frame(self, kind, unit):
        o = OFF_UNIT_OUT + (kind * UNIT_MAX + unit) * FRAME_LEN
        return bytes(self.buf[o:o + FRAME_LEN])

    def unit_writes(self, kind, unit):
        return self.u32(OFF_UNIT_WRITES + (kind * UNIT_MAX + unit) * 4)

    def unit_write_us(self, kind, unit):
        return self.u32(OFF_UNIT_WRITE_US + (kind * UNIT_MAX + unit) * 4)

    def set_unit_in(self, kind, unit, frame):
        o = OFF_UNIT_IN + (kind * UNIT_MAX + unit) * FRAME_LEN
        self.buf[o:o + FRAME_LEN] = bytes(frame).ljust(FRAME_LEN, b'\0')[:FRAME_LEN]

    def set_board_in(self, board, frame):
        o = OFF_BOARD_IN + board * FRAME_LEN
        self.buf[o:o + FRAME_LEN] = bytes(frame).ljust(FRAME_LEN, b'\0')[:FRAME_LEN]

    def in_serve(self, board, unit):
        """jjp_in_serve(): the IN frame the game reads from BOARD / UNIT."""
        kind = unit_kind(board)
        if board in (BOARD_IO, BOARD_CAB):
            return self.in_frame()
        if kind >= 0 and 0 <= unit < UNIT_MAX:
            o = OFF_UNIT_IN + (kind * UNIT_MAX + unit) * FRAME_LEN
        elif 0 <= board < BOARD_COUNT:
            o = OFF_BOARD_IN + board * FRAME_LEN
        else:
            return bytes(FRAME_LEN)
        return bytes(self.buf[o:o + FRAME_LEN])

    def set_in_frame(self, frame):
        self.buf[OFF_IN_FRAME:OFF_IN_FRAME + FRAME_LEN] = bytes(frame)[:FRAME_LEN]

    # --- per-bit timing ---------------------------------------------------
    def out_timing(self, board, k):
        """(rise_us, fall_us, pulse_us, high_us, write_us) for bit K."""
        i = (board * OUT_BITS + k) * 4
        return (self.u32(OFF_OUT_RISE_US + i), self.u32(OFF_OUT_FALL_US + i),
                self.u32(OFF_OUT_PULSE_US + i), self.u32(OFF_OUT_HIGH_US + i),
                self.u32(OFF_OUT_WRITE_US + board * 4))

    def history(self, board, fb, bitno):
        """The bit across the board's last frames (up to HIST_WRITES), oldest
        first."""
        n = self.u32(OFF_OUT_RING_N + board * 4)
        have = min(n, HIST_WRITES)
        base = OFF_OUT_RING + board * HIST_WRITES * FRAME_LEN
        out = []
        for j in range(n - have, n):
            slot = j % HIST_WRITES
            out.append((self.buf[base + slot * FRAME_LEN + fb] >> bitno) & 1)
        return out

    def out_state(self, board, fb, mask, now=None):
        """Decode one OUT bit (frame byte FB, bit MASK): see decode()."""
        b = _bit_of(mask)
        rise, fall, pulse, high, wr = self.out_timing(board, rise_index(fb, b))
        level = (self.buf[OFF_OUT + board * FRAME_LEN + fb] >> b) & 1
        return decode(level, rise, fall, pulse, wr, self.history(board, fb, b),
                      now_us() if now is None else now)

    # --- the C publish, in Python -----------------------------------------
    def out_publish(self, board, unit, frame, now):
        """jjp_out_publish(), byte for byte (tests compare the two)."""
        if not (0 <= board < BOARD_COUNT):
            return
        frame = bytes(frame)[:FRAME_LEN]
        n = len(frame)
        dst = OFF_OUT + board * FRAME_LEN
        rise = OFF_OUT_RISE + board * OUT_BITS
        tb = board * OUT_BITS * 4
        for i in range(n):
            was, nb = self.buf[dst + i], frame[i]
            if was != nb:
                o = OFF_OUT_CHANGES + board * 4
                self.put_u32(o, self.u32(o) + 1)
                diff, b = was ^ nb, 0
                while diff:
                    if diff & 1:
                        k = rise_index(i, b)
                        if (nb >> b) & 1:
                            self.buf[rise + k] = (self.buf[rise + k] + 1) & 0xff
                            self.put_u32(OFF_OUT_RISE_US + tb + k * 4, now)
                        else:
                            run = (now - self.u32(OFF_OUT_RISE_US + tb + k * 4)) & M32
                            self.put_u32(OFF_OUT_FALL_US + tb + k * 4, now)
                            self.put_u32(OFF_OUT_PULSE_US + tb + k * 4, run)
                            ho = OFF_OUT_HIGH_US + tb + k * 4
                            self.put_u32(ho, self.u32(ho) + run)
                    diff >>= 1
                    b += 1
            self.buf[dst + i] = nb
        rn = OFF_OUT_RING_N + board * 4
        slot = self.u32(rn) % HIST_WRITES
        ro = OFF_OUT_RING + (board * HIST_WRITES + slot) * FRAME_LEN
        self.buf[ro:ro + FRAME_LEN] = self.buf[dst:dst + FRAME_LEN]
        self.put_u32(rn, self.u32(rn) + 1)
        self.put_u32(OFF_OUT_WRITE_US + board * 4, now)
        kind = unit_kind(board)
        if kind >= 0 and 0 <= unit < UNIT_MAX:
            uo = OFF_UNIT_OUT + (kind * UNIT_MAX + unit) * FRAME_LEN
            self.buf[uo:uo + n] = frame
            i = (kind * UNIT_MAX + unit) * 4
            self.put_u32(OFF_UNIT_WRITES + i, self.u32(OFF_UNIT_WRITES + i) + 1)
            self.put_u32(OFF_UNIT_WRITE_US + i, now)
        self.led_page_store(board, frame)
        if board == BOARD_LILY:
            self.lily_page_store(unit, frame)
        self.put_u32(OFF_WRITE_COUNT, self.u32(OFF_WRITE_COUNT) + 1)
        self.rec_push(REC_OUT, board, unit if kind >= 0 else 0, frame, now)

    def led_page_store(self, board, frame):
        """jjp_led_page_store(): keep an LED board's frame in its page slot."""
        if (board == BOARD_IO or not (0 <= board < BOARD_COUNT)
                or len(frame) < FRAME_LEN):
            return
        pid = frame[FRAME_LEN - 1]
        page = pid & ~LED_PAGE_FLAG & 0xff
        if not pid & LED_PAGE_FLAG or page >= LED_PAGES:
            return
        o = OFF_LED_PAGES + (board * LED_PAGES + page) * FRAME_LEN
        self.buf[o:o + FRAME_LEN] = frame[:FRAME_LEN]
        c = OFF_LED_PAGE_COUNT + (board * LED_PAGES + page) * 4
        self.put_u32(c, self.u32(c) + 1)

    def lily_page_store(self, unit, frame):
        """jjp_lily_page_store(): keep a LilyPad unit's frame in its page slot."""
        if not (0 <= unit < UNIT_MAX) or len(frame) < FRAME_LEN:
            return
        pid = frame[FRAME_LEN - 1]
        page = pid & ~LED_PAGE_FLAG & 0xff
        if not pid & LED_PAGE_FLAG or page >= LILY_PAGES:
            return
        o = OFF_LILY_PAGES + (unit * LILY_PAGES + page) * FRAME_LEN
        self.buf[o:o + FRAME_LEN] = frame[:FRAME_LEN]
        c = OFF_LILY_PAGE_COUNT + (unit * LILY_PAGES + page) * 4
        self.put_u32(c, self.u32(c) + 1)

    def lily_pages(self):
        """{(unit, page_id): 63-byte payload} for every LilyPad page written."""
        out = {}
        for u in range(UNIT_MAX):
            for p in range(LILY_PAGES):
                c = OFF_LILY_PAGE_COUNT + (u * LILY_PAGES + p) * 4
                if self.u32(c):
                    o = OFF_LILY_PAGES + (u * LILY_PAGES + p) * FRAME_LEN
                    out[(u, LED_PAGE_FLAG | p)] = bytes(self.buf[o:o + FRAME_LEN - 1])
        return out

    # --- the recording ring -----------------------------------------------
    def rec_push(self, kind, board, unit, data, now):
        """jjp_rec_push() (single writer: Python has no atomic add here, so
        only the replay and tests call it, never alongside live drivers)."""
        if not self.u32(OFF_REC_ON):
            return
        slot = self.u32(OFF_REC_HEAD)
        self.put_u32(OFF_REC_HEAD, slot + 1)
        o = OFF_REC_RING + (slot % REC_SLOTS) * REC.size
        self.put_u32(o, 0)
        data = bytes(data)[:FRAME_LEN]
        REC.pack_into(self.buf, o, 0, now & M32, kind, board, unit, len(data),
                      data)
        self.put_u32(o, slot + 1)

    def rec_read(self, slot):
        """The record in ring SLOT, or None when it has been overwritten or is
        still being written."""
        o = OFF_REC_RING + (slot % REC_SLOTS) * REC.size
        seq, t, kind, board, unit, n, data = REC.unpack_from(self.buf, o)
        if seq != ((slot + 1) & M32):
            return None
        if self.u32(o) != seq:                # torn while we copied it
            return None
        return (t, kind, board, unit, data[:n])


# A stepper driven straight off four IO bits (Wonka: coil_motor_stepper_1..4 =
# IO byte 5 bits 0-3).  Measured on the rig (PAD-1925): the game walks this
# 8-phase half-step sequence, bit i = Stepper Motor Drive #(i+1), about one
# phase every 2 ms while it moves, and leaves the last phase energised when it
# stops.  The board has no stepper logic; the game does it all.
STEPPER_PHASES = (0b0001, 0b0101, 0b0100, 0b0110, 0b0010, 0b1010, 0b1000, 0b1001)
STEPPER_IO = ((BOARD_IO, 5, 0),)          # (board, frame byte, first bit)
STEPPER_STOPPED_US = 250000


def stepper_state(block, board, fb, shift=0, now=None):
    """Decode an IO-driven stepper from its four bits.

    Returns {'nibble', 'phase' (index into STEPPER_PHASES or None), 'moving',
    'direction' ('+' = the order of STEPPER_PHASES, '-' = reverse, None),
    'steps_per_s' (half-steps, None when stopped), 'energised'}."""
    now = now_us() if now is None else now
    nib = (block.buf[OFF_OUT + board * FRAME_LEN + fb] >> shift) & 0xf
    phase = STEPPER_PHASES.index(nib) if nib in STEPPER_PHASES else None
    hist = [block.history(board, fb, shift + i) for i in range(4)]
    seq = [sum(hist[i][j] << i for i in range(4)) for j in range(len(hist[0]))]
    steps = 0
    prev = None
    for v in seq:
        if v not in STEPPER_PHASES:
            prev = None
            continue
        p = STEPPER_PHASES.index(v)
        if prev is not None and p != prev:
            d = (p - prev) % 8
            steps += {1: 1, 2: 1, 6: -1, 7: -1}.get(d, 0)
        prev = p
    ages = [(now - block.out_timing(board, rise_index(fb, shift + i))[0]) & M32
            for i in range(4)]
    moving = bool(steps) and max(ages) < STEPPER_STOPPED_US
    rate = None
    if moving and max(ages) > min(ages):
        # each bit rises once per 8 half-steps, two half-steps apart
        rate = 6e6 / (max(ages) - min(ages))
    return {'nibble': nib, 'phase': phase, 'moving': moving,
            'direction': ('+' if steps > 0 else '-') if moving else None,
            'steps_per_s': rate, 'energised': nib != 0}


def state_lines(block, now=None):
    """Every OUT bit that is not off, decoded, and each mechanism unit's last
    frame: what `jjpblock.py state` prints."""
    now = now_us() if now is None else now
    lines = []
    for b in range(BOARD_COUNT):
        if not block.u32(OFF_OUT_WRITE_US + b * 4):
            continue
        for fb in range(FRAME_LEN):
            for bit in range(8):
                st = block.out_state(b, fb, 1 << bit, now)
                if st['state'] == 'off':
                    continue
                extra = ('%.1f ms' % st['ms']) if st['ms'] is not None else \
                    ('duty %.0f%%' % (st['duty'] * 100))
                lines.append('%-5s byte %2d bit %d  %-5s %s'
                             % (BOARD_NAMES[b], fb, bit, st['state'], extra))
    for b, fb, shift in STEPPER_IO:
        if not any(block.buf[OFF_OUT_RISE + b * OUT_BITS + rise_index(fb, shift + i)]
                   for i in range(4)):
            continue
        s = stepper_state(block, b, fb, shift, now)
        if s['moving']:
            what = 'moving %s  %.0f half-steps/s' % (s['direction'],
                                                    s['steps_per_s'] or 0)
        else:
            what = 'stopped, ' + ('held at phase %s' % s['phase']
                                  if s['energised'] else 'off')
        lines.append('%-5s byte %2d bits %d-%d  stepper %s'
                     % (BOARD_NAMES[b], fb, shift, shift + 3, what))
    for kind, name in ((UNIT_LILY, 'lily'), (UNIT_STEP, 'step')):
        for u in range(UNIT_MAX):
            n = block.unit_writes(kind, u)
            if n:
                lines.append('%s%d  %d writes  last %s'
                             % (name, u, n, block.unit_frame(kind, u).hex()))
    return lines


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Print the block: decoded OUT '
                                 'bits and mechanism unit frames.')
    ap.add_argument('cmd', choices=['state', 'layout'])
    ap.add_argument('--shm', default=DEFAULT_SHM)
    a = ap.parse_args()
    if a.cmd == 'layout':
        offs = {k: v for k, v in globals().items()
                if k.startswith('OFF_') or k == 'SHM_SIZE'}
        for k, v in sorted(offs.items(), key=lambda kv: kv[1]):
            print('%-20s %d' % (k, v))
    else:
        print('\n'.join(state_lines(Block.open(a.shm))) or '(all off)')
