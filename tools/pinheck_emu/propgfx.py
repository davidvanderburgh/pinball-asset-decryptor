"""Jetsons' Propeller display, as its own firmware draws it (PAD-2242).

A port of what the A/V chip's program (PRP_V002.BIN, Spin) does with the
game's packets, read from its bytecode and checked pixel for pixel against
PinMAME's Propeller emulation (pinheck driver).  Everything is drawn on the
128x64 picture itself, as on the machine:

* A **text map** of 32 x 8 cells, 4 x 8 pixels each, drawn over the video
  with a 1-bit font page (``DMD/_DZ/ZZC.FNT`` at start-up; ``0x07`` picks
  another ``Z??.FNT`` and can animate its pages).  Cell code ``c`` is the
  4 x 8 block at column ``c & 31``, row ``c >> 5`` of the page.  The text
  is drawn in the colour table's colour for its 8-pixel row and screen.
* A **layout table**: 8 screens of 8 entries (``0x04``) that the chip
  redraws into the text map every video frame - scores (``0x03``) in three
  number styles, the CREDITS / BALL / PLAYER status line (``0x0c``),
  strings (``0x0f``), tile pictures, bar meters, the switch-test grid
  (``0x15``).  The screen shown is the slot of the video playing.
* **Videos** in 8 slots (``0x02``): name, priority, the slot to play next.
  A video is a raw stream of 128 x 64 RGB332 frames after a 512-byte
  header, one frame every 1/30 s; when it has played out the slot's next
  one starts (the attract loop chains so, with no packets).

Packets only change state; ``frame(millis)`` runs the chip's 30 Hz loop up
to ``millis`` and returns the picture (numpy, drawn only when it changed).
"""
import os

TICK = 3466666 * 1000.0 / 104000000      # ms: M8's frame period (cnt + 3466666 at 104 MHz)
SECTOR, FRAME = 512, 8192
CHAIN = 0.0                              # ms: a chained video's first frame takes the old one's last slot
OPEN = TICK + 6.0                        # ms from M6 to a video's first frame: the file search, then one wait

# hub RAM from the text map on (VAR 0x2588), so writes past one table land in
# the next as on the chip: map, colours, slots, video sounds, layouts, strings
MAP, COLOUR, SLOTS, VSOUND, LAYOUT, STRINGS = 0, 0x100, 0x140, 0x180, 0x1A0, 0x3A0
RAM = STRINGS + 256 * 15 + 64

STATUS = {(0, 0): b"FREEPLAY", (0, 1): b"FREEPLAY.", (1, 0): b"CREDITS", (1, 1): b"CREDITS.",
          (2, 0): b"BALL", (2, 1): b"BALL.", (3, 0): b"PLAYER", (3, 1): b"PLAYER."}
FMT_WIDTH = (1, 2, 2)                    # cells per digit, number styles 0..2 (OBJ+0x120)

_LUT = []


def lut332():
    """byte -> (r, g, b) for the RGB332 pixels (as av.py's)."""
    if not _LUT:
        import numpy as np
        v = np.arange(256)
        _LUT.append(np.stack((((v >> 5) & 7) * 255 // 7, ((v >> 2) & 7) * 255 // 7,
                              (v & 3) * 255 // 3), 1).astype(np.uint8))
    return _LUT[0]


def font_tiles(page):
    """A 1024-byte font page (128 x 64, 1 bit, MSB first) -> bool[256, 8, 4]:
    the 4 x 8 pixels of each cell code."""
    import numpy as np
    bits = np.unpackbits(np.frombuffer(bytes(page).ljust(1024, b"\0")[:1024], np.uint8))
    return bits.reshape(8, 8, 32, 4).transpose(0, 2, 1, 3).reshape(256, 8, 4).astype(bool)


def _le32(b):
    return int.from_bytes(bytes(b), "little")


class Layer:
    __slots__ = ("name", "data", "pos", "end", "flags")

    def __init__(self, name, data, flags):
        self.name, self.data, self.flags = name, data, flags
        self.pos = 1                          # sectors; frame 0 follows the header
        self.end = 1 + (len(data) >> 9) - 17  # start + M7's length


class Prop:
    """The Propeller's display state.  Not thread-safe: Av holds the lock."""

    def __init__(self, card, on_video=None):
        self.card = card
        self.on_video = on_video              # f(millis, name) when a video starts
        self.ram = bytearray(RAM)
        self.ram[COLOUR:COLOUR + 64] = b"\xff" * 64
        self.scores = {}                      # L1738[n]
        self.player = self.ball = self.players = self.credits = self.freeplay = 0
        self.blink = 4                        # B2bbd
        self.dots = 0                         # B2bb5 (0x25: the "." status words)
        self.width = 1                        # B2c1b (0x27)
        self.grid = bytearray(10)             # V2bdc (0x15)
        self.mode = 10                        # B2bc3: 3 video, 0 text only, 10 idle, 250 loading
        self.clear = 0                        # B2bc8: clear the map every frame
        self.flags = 0                        # B2bb4: bit 7 = no layouts
        self.count = 0                        # B2bbc: frames since the video started
        self.screen = self.next = self.prio = 0
        self.trail = 0                        # B2bc2: numbers get a trailing 0
        self.sync = 0                         # B2c33
        self.play = [133, 133]                # B2bb9: the next video's play flags
        self.layers = [None, None]
        self.slot = 0                         # B2bc9 >> 3: the slot being opened
        self.due = 0.0                        # L1694 in ms
        self.now = 0.0
        self.files = {}
        self.font_name = None
        self.font_data = b""
        self.font_page = 0                    # L16a0 - L169c, in sectors
        self.font_anim = 0                    # B2be8
        self.tiles = None
        self.shown = None                     # what the last frame drew
        self.version = 0                      # bumped when ``shown`` changes
        self._font(b"ZC", read=True)

    # --- card files ---------------------------------------------------------

    def _file(self, rel):
        if rel not in self.files:
            p = os.path.join(self.card, *rel.split("/"))
            try:
                with open(p, "rb") as f:
                    self.files[rel] = f.read()
            except OSError:
                self.files[rel] = None
        return self.files[rel]

    def _video(self, name):
        n = bytes(name).decode("latin1")
        if len(n) != 3 or not n.isalnum():
            return None
        return self._file("DMD/_D%s/%s.VID" % (n[0], n))

    def _font(self, two, read):
        """M35: open Z<two> in DMD/_DZ (the .FNT file); ``read`` loads page 0."""
        n = "Z" + bytes(two).decode("latin1")
        self.font_name = bytes(two)
        data = None
        if n.isalnum():
            for ext in ("FNT", "fnt"):
                data = self._file("DMD/_DZ/%s.%s" % (n, ext))
                if data:
                    break
        self.font_data = data or b""
        self.font_page = 0
        if read:
            self._read_font(0)

    def _read_font(self, sector):
        page = self.font_data[sector * SECTOR:sector * SECTOR + 1024]
        if self.tiles is None or page:
            self.tiles = font_tiles(page)

    def _prg_name(self):
        """M45: the card's program file name, 8.3, its 4th character a space."""
        try:
            names = sorted(f for f in os.listdir(self.card) if f.upper().endswith(".PRG"))
        except OSError:
            names = []
        if not names:
            return b"        "
        base = names[0][:-4].upper()
        if len(base) > 8:
            base = base[:6] + "~1"
        s = bytearray(base.encode("latin1", "replace").ljust(8))
        s[3] = 32
        return bytes(s)

    def boot(self, eeprom):
        """M36: the start-up title from the chip's EEPROM (the game keeps its
        name in longs 128-131 and its code version in long 0's top byte).
        A blank EEPROM - a new chip - shows nothing."""
        def long(a):
            return int.from_bytes(bytes(eeprom[a * 4:a * 4 + 4]).ljust(4, b"\xff"), "little")
        self.ram[MAP:MAP + 256] = bytes(256)
        head = long(0)
        if head & 0xFFFF != 0xBAFA:
            return
        self.scores[2] = head >> 24
        x, name = 0, bytearray()
        for a in range(128, 132):
            w = long(a)
            for _ in range(4):
                w = ((w << 8) | (w >> 24)) & 0xFFFFFFFF          # rol 8: top byte first
                c = (((w & 255) - 32) << 1) | 128                # M28, two cells a letter
                self._put(x, c)
                self._put(x + 1, c + 1)
                x += 2
                if a == 128:
                    name.append(w & 255)
        self.scores[4] = x
        self.text(b"CODE VERSION:\0", 0, 2)
        self.number(1, head >> 24, 15, 2)
        self.text(b" A/V VERSION:\0", 0, 3)
        self.number(1, 2, 15, 3)                                 # this firmware is PRP_V002
        self.text(bytes(name[:3]) + b"\0", 0, 7)
        self.clear = 1
        self._mode(0, self.now)

    # --- the text map (M27, M31, M32) ---------------------------------------

    def _put(self, i, v):
        if 0 <= i < RAM:
            self.ram[i] = v & 255

    def text(self, s, x, y):
        """M27: a 0-ended string at cell x, y in the current width."""
        i = x + (y << 5)
        for ch in s:
            if not ch:
                break
            if self.width == 1:
                self._put(i, ch - 32)
                i += 1
            elif self.width == 2:
                c = ((ch - 32) << 1) | 128
                self._put(i, c)
                self._put(i + 1, c + 1)
                i += 2
            else:
                break

    def number(self, fmt, value, x, y):
        """M31: ``value`` in style 0 (small, ``,``), 1 (wide) or 2 (two rows
        high); x bit 5 = right-aligned at x & 31, bit 6 = centred."""
        value &= 0xFFFFFFFF
        d = []                                # M32: least significant first
        if self.trail & 1:
            d.append(16)
        if value == 0:
            d.append(16)
        else:
            k = len(d)
            while value:
                if k == 3:
                    k = 0
                    d.append(12 if fmt == 0 else 26)
                d.append(16 + value % 10)
                k += 1
                value //= 10
        d = d[:14]
        if (self.trail & 128) and (self.count & self.blink):
            d[0:2] = [0] * min(2, len(d))
        n = len(d)
        align, x = x & 224, x & 31
        if align == 64:
            x = (32 - n * FMT_WIDTH[fmt]) >> 1
        elif align == 32:
            x -= n * FMT_WIDTH[fmt] - 1
        p = x + (y << 5)
        for c in reversed(d):
            if fmt == 0:
                self._put(p, c)
                p += 1
            elif fmt == 1:
                if c == 26:
                    self._put(p, 116)
                    p -= 1
                else:
                    self._put(p, 128 + (c << 1))
                    self._put(p + 1, 129 + (c << 1))
                p += 2
            else:
                e = (c - 16) << 1
                self._put(p, 64 + e)
                self._put(p + 1, 65 + e)
                self._put(p + 32, 96 + e)
                self._put(p + 33, 97 + e)
                p += 2
                if c - 16 == 10:
                    p -= 1
                    self._put(p - 1, 0)

    # --- the layout table (M26) ---------------------------------------------

    def layouts(self):
        ram = self.ram
        base = LAYOUT + (self.screen << 6)
        k = 0
        e = base
        while k <= 7:
            self.trail = 1                    # every entry: numbers get a trailing 0 ...
            b0, x, y = ram[e], ram[e + 1], ram[e + 2]
            v = _le32(ram[e + 4:e + 8])
            if (b0 & 32) and (self.count & self.blink):
                e += 8
                k += 1
                continue
            if b0 & 64:
                v = self.scores.get(v, 0)
            if b0 & 128:                      # ... unless its bit 7 says not
                self.trail = 0
            t = b0 & 31
            if t in (1, 2, 3):
                self.number(t - 1, v, x, y)
            elif t in (4, 5):
                self.number(t - 4, v, 0, y)
                self.number(t - 4, v, 32 | 31, y)
            elif t == 6:
                self.trail |= 128
                self.number(0, v, x, y)
                self.trail &= 127
            elif t == 7:
                self.trail = 0
                if ram[e + 5]:
                    ram[e + 6] = (ram[e + 6] + 1) & 255
                    if ram[e + 6] > ram[e + 7]:
                        ram[e + 6] = 0
                        ram[e + 4] = (ram[e + 4] + 1) & 255
                        if ram[e + 4] > (2 if self.players > 1 else 1):
                            ram[e + 4] = 0
                page, dot = ram[e + 4], self.dots & 1
                if page == 0:
                    if self.freeplay:
                        self.text(STATUS[0, dot], x + 1, y)
                    else:
                        self.text(STATUS[1, dot], x, y)
                        self.number(0, self.credits, 32 | (x + 9 + dot), y)
                elif page == 1:
                    self.text(STATUS[2, dot], x + 2, y)
                    self.number(0, self.ball, x + 7 + dot, y)
                elif page == 2:
                    self.text(STATUS[3, dot], x + 1, y)
                    self.number(0, self.player, x + 8 + dot, y)
            elif t == 8:
                h, w = ram[e + 6], ram[e + 5]
                if h:
                    i = x + (y << 5)
                    ram[e + 7] = ram[e + 4]
                    for _ in range(h):
                        cells = range(w) if w else (0, -1)     # Spin: repeat 0 to -1
                        for j in cells:
                            self._put(i + j, ram[e + 7] + j)
                        i += 32
                        ram[e + 7] = (ram[e + 7] + 32) & 255
                    k = w if w else 8                          # it shares the entry counter
            elif t == 9:
                s = STRINGS + ram[e + 4] * 15
                self.text(ram[s:s + 15], x, y)
            elif t == 10:
                val, i = ram[e + 4], x + (y << 5)
                if ram[e + 7] == 0:
                    for _ in range(val >> 2):
                        self._put(i, 159)
                        i += 1
                    if val & 3:
                        self._put(i, (val & 3) + 155)
                elif ram[e + 7] == 1:
                    for _ in range(val >> 3):
                        self._put(i, 155)
                        i -= 32
                    if val & 7:
                        self._put(i, (val & 7) + 147)
            elif t == 11:
                i = x + (y << 5)
                for r in range(4):
                    for j in range(9, -1, -1):
                        self._put(i + 9 - j, 130 + ((self.grid[j] >> (r << 1)) & 3) + ram[e + 4])
                    i += 32
            e += 8
            k += 1

    # --- videos (M6, M7, M8, M9) --------------------------------------------

    def _open(self, slot, t, delay=OPEN):
        """M6 + M7: start the video in ``slot``; a name not on the card
        leaves the chip searching, the picture held."""
        self.slot = slot & 31
        self.layers[1] = None
        self.mode = 250
        rec = self.ram[SLOTS + (self.slot << 3):SLOTS + (self.slot << 3) + 8]
        data = self._video(rec[0:3]) if rec[0] else None
        if not data:
            return
        new = [Layer(bytes(rec[0:3]), data, self.play[0]), None]
        self.play[0] = 133
        if rec[3]:
            data1 = self._video(rec[3:6])
            if not data1:
                self.layers[0] = new[0]
                return
            new[1] = Layer(bytes(rec[3:6]), data1, self.play[1])
            self.play[1] = 133
        self.layers = new
        self.prio, self.next = rec[6], rec[7]
        self.due = t + delay
        self.screen = self.slot
        self.count = 0
        self.mode = 3
        if self.on_video:
            self.on_video(t, new[0].name.decode("latin1"))

    def _tick(self, t):
        """M8: one video frame."""
        two = self.layers[1] is not None
        self.due = t + (2 * TICK if two else TICK)
        self.count = (self.count + 1) & 255
        if self.font_anim:
            self._read_font(self.font_page)
            self.font_page += 2
            if self.font_page > self.font_anim << 1:
                self.font_page = 0
        if self.clear:
            self.ram[MAP:MAP + 256] = bytes(256)
        if not self.flags & 128:
            self.layouts()
        lay = [l for l in self.layers if l is not None]
        self._show(tuple((l.data, l.pos) for l in lay))
        ended = None
        for l in lay:
            if not l.flags & 4:
                continue
            step = (l.flags & 3) << 4
            if l.flags & 128:
                l.pos += step
                if l.pos > l.end:
                    ended = 1
            else:
                l.pos -= step
                if l.pos < 1:
                    ended = l.end
            if l.flags & 8:
                l.flags &= 243
            if ended is not None:
                self.prio = 0
                if self.next == self.screen:
                    l.pos = ended
                    return
                self.mode = 255
        if self.mode == 255:
            self._open(self.next, t, CHAIN)

    def _show(self, video):
        s = (video, bytes(self.ram[MAP:MAP + 256]),
             bytes(self.ram[COLOUR + ((self.screen & 15) << 3):COLOUR + ((self.screen & 15) << 3) + 8]),
             id(self.tiles))
        if self.shown is None or s[1:] != self.shown[1:] or \
                [(id(d), p) for d, p in video] != [(id(d), p) for d, p in self.shown[0]]:
            self.shown = s
            self.version += 1

    def advance(self, ms):
        """Run the chip's loop up to ``ms``."""
        if ms < self.now:
            return
        self.now = ms
        for _ in range(100000):
            if self.mode not in (0, 3) or self.due > ms:
                break
            t = self.due
            if self.mode == 3:
                self._tick(t)
            else:                                 # M9: the text on colour 0
                self.due = t + TICK
                self._show(())

    def _mode(self, m, t):
        self.mode = m
        if m in (0, 3):
            self.due = max(self.due, t)
        elif m == 255:
            self._open(self.next, t)
        elif m == 250:
            self._open(self.slot, t)

    # --- packets (M2) -------------------------------------------------------

    def packet(self, p, ms):
        self.advance(ms)
        ms = max(ms, self.now)
        cmd, ram = p[15], self.ram
        if cmd == 0x02:
            rec = SLOTS + ((p[0] & 31) << 3)
            if (p[14] & 64) and self.screen == p[0] and bytes(p[1:4]) == bytes(ram[rec:rec + 3]):
                return
            ram[rec:rec + 8] = bytes(p[1:9])
            act = p[14] & 15
            if act == 1:
                self._open(p[0], ms)
            elif act == 2 and p[7] >= self.prio:
                ram[rec + 7] = self.next
                self._open(p[0], ms)
        elif cmd == 0x03:
            self.scores[p[0]] = _le32(p[1:5])
        elif cmd == 0x04:
            n = p[0]
            if n & 128:
                n &= 127
                c = LAYOUT + ((n & 7) << 6)
                ram[c:c + 64] = bytes(64)
            c = LAYOUT + (n << 3)
            ram[c:c + 8] = bytes(p[1:9])[:max(0, RAM - c)]
        elif cmd == 0x05:
            layer = p[0] & 1
            lay = self.layers[layer]
            if lay is None:
                return
            kind = p[0] & 240
            if kind == 128:
                lay.pos = 1 + (_le32(p[2:6]) << 4)
                lay.flags = p[1]
            elif kind == 64:
                self.play[layer] = p[1]
            elif kind == 32:
                self.prio = p[1]
            elif kind == 0:
                lay.flags = p[1]
        elif cmd == 0x06:
            if p[0] & 128:
                self._put(COLOUR + ((p[0] & 7) << 3) + p[1], p[2])
            else:
                c = COLOUR + (p[0] << 3)
                ram[c:c + 8] = bytes(p[1:9])[:max(0, RAM - c)]
        elif cmd == 0x07:
            self.font_anim = p[2]
            cur = self.font_name or b"\0\0"
            if p[0] != cur[0] and p[1] != cur[1]:
                self._font(bytes(p[0:2]), read=False)
            if p[3]:
                self.font_page = p[3] << 1
            if not self.font_anim:
                self._read_font(0)
        elif cmd == 0x0A:
            self.flags = p[0]
        elif cmd == 0x0B:
            ram[VSOUND + (p[0] << 2):VSOUND + (p[0] << 2) + 4] = bytes(p[1:5])
        elif cmd == 0x0C:
            self.player, self.ball, self.players, self.credits, self.freeplay, self.blink = p[0:6]
        elif cmd == 0x0F:
            c = STRINGS + p[0] * 15
            ram[c:c + 14] = bytes(p[1:15])
        elif cmd == 0x12:
            col, line = p[0] >> 3, p[0] & 7
            if p[1] == 255:
                self.text(self._prg_name(), col, line)
            else:
                self.text(bytes(p[1:15]) + b"\0", col, line)
        elif cmd == 0x13:
            self.clear = 0 if p[1] & 1 else 1
            if p[1] & 16:
                ram[MAP:MAP + 256] = bytes(256)
            self._mode(p[0], ms)
        elif cmd == 0x15:
            self.grid[:] = bytes(p[0:10])
        elif cmd == 0x23:
            self.number(1, p[0], 1, 5)
            self.text(b"MCU:SYNC\0", 1, 6)
            x = 10
            old, self.sync = self.sync, (self.sync + 1) & 255
            for _ in range(old):
                self.text(b".\0", x, 6)
                x += 1
            if self.sync > 14:
                self.mode, self.clear = 10, 0      # M33
                self.due = max(self.due, ms)
                ram[MAP:MAP + 256] = bytes(256)
                self.sync = 0
            if p[0] == 255:
                self.text(b"MCU:SYNC\0", x, 6)
                self.sync = 255
                self._mode(0, ms)                  # M34
        elif cmd == 0x25:
            self.dots |= 1
        elif cmd == 0x27:
            self.width = p[0]                  # as the chip: both bytes, the second wins
            self.width = p[1]

    # --- the picture --------------------------------------------------------

    def pixels(self):
        """uint8[64, 128] RGB332 of the last frame drawn, or None."""
        import numpy as np
        if self.shown is None:
            return None
        video, cells, colours, _ = self.shown
        px = np.zeros((64, 128), np.uint8)
        for k, (data, pos) in enumerate(video):
            raw = data[pos * SECTOR:pos * SECTOR + FRAME]
            if len(raw) < FRAME:
                raw = raw.ljust(FRAME, b"\0")
            f = np.frombuffer(raw, np.uint8).reshape(64, 128)
            px = f.copy() if k == 0 else np.where(f != 0, f, px)
        mask = self.tiles[np.frombuffer(cells, np.uint8).reshape(8, 32)]       # 8, 32, 8, 4
        mask = mask.transpose(0, 2, 1, 3).reshape(64, 128)
        col = np.repeat(np.frombuffer(colours, np.uint8), 8)[:, None]
        return np.where(mask, col, px).astype(np.uint8)

    def text_lines(self):
        """The text map as 8 strings (width-1 cells only), for logs and tests."""
        out = []
        for r in range(8):
            row = self.ram[MAP + r * 32:MAP + r * 32 + 32]
            out.append("".join(chr(c + 32) if c < 64 else "?" for c in row).rstrip())
        return out
