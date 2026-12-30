"""The drop targets a mode can put up or knock down, read off a Stern game's own program (PAD-2681).

Every drop target or bank is an object of a class of its own (``LeftDropTargetBank``), and two of that class's
methods are what the game itself uses: one resets it, one knocks it down. They check the operator's "disabled"
setting and the state of the targets, and fire the coil at the operator's power with the game's own retries. So a mode
asks the object, and never names a coil.

One line a bank goes in the port, with no address in it::

    text drop_banks left right
    text drop_left 4 28/29/1a2b3c4d - 18LeftDropTargetBank left drop targets

the targets, the reset method and the knock-down method (or ``-``: no knock-down coil fitted) as
``slot/words/fingerprint``, the class and the name shown. The runtime finds the class, its methods and the object by
itself and fires nothing unless the method's fingerprint is the one in the line (pad_mode_runtime.c, ``drops_arm``).

A bank has ONE reset coil for all of its targets, and one knock-down coil where it has any.

PAD-2739: whether each target is down is its own switch, active = down, as the games' own checks read it. The object holds
the switches' ids, one a target; a second line says where, and names the targets in that order::

    text drop_left_sw p12/2 bottom,middle,top
    text drop_left_sw n 3_BANK_BOT,3_BANK_MID,3_BANK_TOP bottom,middle,top

``p12/2`` = at byte 12 of the object a pointer to the list, 2 bytes an id; ``o22/2`` = the id itself at byte 22, 2 bytes;
``n`` = the switches by the names the game gives them (``_`` for a space), for the classes that keep no such list;
``b 9:0,9:1`` = the switches by node board and input (Spike 3, whose names the runtime cannot read).
"""
import re
import struct

#: title -> its banks: class, targets, a knock-down coil fitted, id, name shown. From each program's constructors
#: (the coil numbers they set) on the newest build. Titles that are not here have no drop targets the game resets.


def _b(cls, n, knock, ident, label):
    return (cls, n, knock, ident, label)


_CENTER = "CenterDropTargetBank"
_LEFT = "LeftDropTargetBank"
_RIGHT = "RightDropTargetBank"
_ONE = _b("CenterDropTarget", 1, True, "center", "center drop target")
_BASH = _b("BashpoolDropTargetBank", 3, True, "bashpool", "Bashpool drop targets")
_THINGS = _b(_CENTER, 4, True, "center", "center drop targets")
_CRUMB = _b("SalaciousCrumbTarget", 1, True, "crumb", "Salacious Crumb drop target")


def _c(n):
    return _b(_CENTER, n, False, "center", "center drop targets")


def _l(n):
    return _b(_LEFT, n, False, "left", "left drop targets")


def _r(n):
    return _b(_RIGHT, n, False, "right", "right drop targets")


BANKS = {
    "aerosmith_le": (_ONE,),
    "avengers_infinity_le": (_l(3),),
    "avengers_infinity_pro": (_l(3),),
    "beatles": (_l(3), _c(4), _r(4)),
    "deadpool_le": (_BASH, _l(4), _r(4)),
    "deadpool_pro": (_BASH,),
    "elvira3": (_b("HouseDropTarget", 1, False, "house", "House drop target"),),
    "foo_fighters_le": (_c(3),),
    "foo_fighters_pro": (_c(3),),
    "guardians": (_ONE,),
    "guardians_le": (_ONE,),
    "iron_maiden_le": (_r(3),),
    "iron_maiden_pro": (_r(3),),
    "james_bond_60th_le": (_b("DropTargetsLeft", 4, False, "left", "left drop targets"),
                           _b("DropTargetsCenter", 3, False, "center", "center drop targets"),
                           _b("DropTargetsInline", 3, True, "inline", "inline drop targets")),
    "james_bond_le": (_c(3),),
    "james_bond_pro": (_c(3),),
    "jaws_le": (_l(3),),
    "john_wick_le": (_b("DanceFloorDropTarget", 1, True, "dance_floor", "dance floor drop target"),),
    "jurassic_park_the_pin": (_b("TRexDropTargetBank", 3, False, "trex", "T. rex drop targets"),),
    "king_kong_le": (_l(4),),
    "king_kong_pro": (_l(4),),
    "led_zeppelin_le": (_c(3),),
    "led_zeppelin_pro": (_c(3),),
    "metallica_spike": (_b("InlineDropTargetBank", 3, False, "inline", "inline drop targets"),),
    "rush_le": (_b("InstrumentDropTargetBank", 3, False, "instrument", "instrument drop targets"),),
    "rush_pro": (_b("InstrumentDropTargetBank", 3, False, "instrument", "instrument drop targets"),),
    "star_wars_elg": (_b("GameDropTargetBank", 3, False, "bank", "drop targets"),),
    "star_wars_le": (_l(5),),
    "star_wars_pro": (_l(5),),
    "stranger_things": (_THINGS,),
    "stranger_things_le": (_THINGS,),
    "sword_of_rage_le": (_r(3), _b("InlineDropTargetBank", 1, False, "inline", "inline drop target")),
    "sword_of_rage_pro": (_r(3),),
    # Spike 3
    "ac_dc_remastered": (_l(5), _c(3)),
    "star_wars_2025_le": (_CRUMB,),
    "star_wars_2025_pro": (_CRUMB,),
    "transformers_mtmte_le": (_b("TopDropTargetBank", 3, False, "top", "top drop targets"),),
    "walking_dead_remastered_le": (_b("LeftBankDrop", 3, False, "left", "left drop targets"),
                                   _b("RightSingleDrop", 1, True, "right", "right drop target")),
}

_LCR = "left,center,right"
_BMT = "bottom,middle,top"
_FOUR = "left,left center,right center,right"
_FORCE = "F,O,R,C,E"
_ZEP = "Z,E,P"
_KONG = "top,second,third,bottom"
_ONLY = "target"
_FORCE_SW = ("n " + ",".join(c + "_DROP_TARGET" for c in ("(F)ORCE", "F(O)RCE", "FO(R)CE", "FOR(C)E", "FORC(E)")), _FORCE)

#: PAD-2739: title -> bank -> where its object keeps the targets' switch ids, and the targets' names in that order (the
#: games' own switch names, shortened). A pointer's place is the same for every class of one reset method.
SWITCHES = {
    "aerosmith_le": {"center": ("n CENTER_DROP_TARGET", _ONLY)},
    "avengers_infinity_le": {"left": ("n 3_BANK_DROP-BOTTOM,3_BANK_DROP-MID,3_BANK_DROP-TOP", _BMT)},
    "avengers_infinity_pro": {"left": ("n 3_BANK_DROP-BOTTOM,3_BANK_DROP-MID,3_BANK_DROP-TOP", _BMT)},
    "beatles": {"left": ("p8/2", _LCR), "center": ("p8/2", _FOUR), "right": ("p8/2", _FOUR)},
    "deadpool_le": {"bashpool": ("p12/2", "left,middle,right"), "left": ("p12/2", "first D,E,A,last D"),
                    "right": ("p12/2", "P,first O,second O,L")},
    "deadpool_pro": {"bashpool": ("p12/2", "left,middle,right")},
    "elvira3": {"house": ("o22/2", _ONLY)},
    "foo_fighters_le": {"center": ("n 3_DROP_LEFT_OPTO,3_DROP_CENTER_OPTO,3_DROP_RIGHT_OPTO", _LCR)},
    "foo_fighters_pro": {"center": ("n 3_DROP_LEFT_OPTO,3_DROP_CENTER_OPTO,3_DROP_RIGHT_OPTO", _LCR)},
    "guardians": {"center": ("n CENTER_DROP_TARGET", _ONLY)},
    "guardians_le": {"center": ("n CENTER_DROP_TARGET", _ONLY)},
    "iron_maiden_le": {"right": ("n 3_BANK_DROP_BOT,3_BANK_DROP_MID,3_BANK_DROP_TOP", _BMT)},
    "iron_maiden_pro": {"right": ("n 3_BANK_DROP_BOT,3_BANK_DROP_MID,3_BANK_DROP_TOP", _BMT)},
    "james_bond_60th_le": {"left": ("n " + ",".join("LEFT_4_BANK_'%s'" % c for c in "BOND"), "B,O,N,D"),
                           "center": ("n CENTER_3_BANK_LEFT,CENTER_3_BANK_CENTER,CENTER_3_BANK_RIGHT", _LCR),
                           "inline": ("n INLINE_DROP_1,INLINE_DROP_2,INLINE_DROP_3", "first,second,third")},
    "james_bond_le": {"center": ("p8/2", _LCR)},
    "james_bond_pro": {"center": ("p8/2", _LCR)},
    "jaws_le": {"left": ("n 3_BANK_BOT,3_BANK_MID,3_BANK_TOP", _BMT)},
    "john_wick_le": {"dance_floor": ("p16/2", _ONLY)},
    "jurassic_park_the_pin": {"trex": ("n 3-BANK_DROP_TGT_LEFT,3-BANK_DROP_TGT_CENTER,3-BANK_DROP_TGT_RIGHT", _LCR)},
    "king_kong_le": {"left": ("p12/2", _KONG)},
    "king_kong_pro": {"left": ("p12/2", _KONG)},
    "led_zeppelin_le": {"center": ("p8/2", _ZEP)},
    "led_zeppelin_pro": {"center": ("p8/2", _ZEP)},
    "metallica_spike": {"inline": ("p12/2", _BMT)},
    "rush_le": {"instrument": ("p8/2", _LCR)},
    "rush_pro": {"instrument": ("p8/2", _LCR)},
    "star_wars_elg": {"bank": ("p8/2", _LCR)},              # Spike 2; Spike 3's is in SWITCHES3
    "star_wars_le": {"left": _FORCE_SW},
    "star_wars_pro": {"left": _FORCE_SW},
    "stranger_things": {"center": ("p12/2", "left,second,third,right")},
    "stranger_things_le": {"center": ("p12/2", "left,second,third,right")},
    "sword_of_rage_le": {"right": ("p8/2", "top,middle,bottom"), "inline": ("p8/2", _ONLY)},
    "sword_of_rage_pro": {"right": ("p8/2", "top,middle,bottom")},
}
#: the same on Spike 3, whose classes keep no list of switch ids the runtime can read: by node board and input, from each game's own switch list
SWITCHES3 = {
    "ac_dc_remastered": {"left": ("b 9:8,9:9,9:10,9:11,9:12", "A,first C,slash,D,last C"),
                         "center": ("b 9:13,9:14,9:15", "first T,N,last T")},
    "star_wars_2025_le": {"crumb": ("b 9:0", _ONLY)},
    "star_wars_2025_pro": {"crumb": ("b 9:0", _ONLY)},
    "star_wars_elg": {"bank": ("b 8:21,8:22,8:23", _LCR)},
    "transformers_mtmte_le": {"top": ("b 9:11,9:12,9:13", _LCR)},
    "walking_dead_remastered_le": {"left": ("b 9:0,9:1,9:2", _BMT),
                                   "right": ("b 9:27", _ONLY)},
}

#: (instructions, fingerprint) of the methods that reset and that knock down, per kind of drop target class: a class's method is
#: the only one of its table with one of these
RAISE = frozenset((
    (39, 0xadcaf2eb),   # aerosmith_le, guardians, guardians_le
    (29, 0x4737534b),   # avengers_infinity_le, avengers_infinity_pro, foo_fighters_le ...
    (29, 0xb8cb9aeb),   # beatles, led_zeppelin_le, led_zeppelin_pro ...
    (29, 0x952e174f),   # deadpool_le, deadpool_pro, stranger_things ...
    (39, 0x5fe655ca),   # elvira3
    (14, 0x415b81f6),   # james_bond_60th_le
    (4, 0x6fd2532b),   # james_bond_60th_le
    (29, 0x0b747323),   # james_bond_le, james_bond_pro
    (30, 0xaafba1db),   # jaws_le
    (29, 0xaee0cc33),   # john_wick_le
    (29, 0x2666001f),   # king_kong_le, king_kong_pro
    (65, 0x1a0c32ad),   # ac_dc_remastered, walking_dead_remastered_le
    (63, 0xf269e11c),   # star_wars_2025_le, star_wars_2025_pro, walking_dead_remastered_le
    (74, 0xe640db29),   # star_wars_elg (Spike 3)
    (92, 0x3a7b4ac6),   # transformers_mtmte_le
))
KNOCK = frozenset((
    (38, 0xd64c6d19),   # aerosmith_le, guardians, guardians_le
    (29, 0x59f1a541),   # deadpool_le, deadpool_pro, stranger_things ...
    (3, 0x7bf58446),   # james_bond_60th_le
    (29, 0xade8539d),   # john_wick_le
    (65, 0x8fa6f8e4),   # star_wars_2025_le, star_wars_2025_pro, walking_dead_remastered_le
))


class Program:
    """An ELF's words, classes and methods: 32-bit ARM (Spike 2) or 64-bit (Spike 3)."""

    def __init__(self, blob):
        self.b = blob
        self.wide = blob[4] == 2
        self.w = 8 if self.wide else 4
        if self.wide:
            phoff, = struct.unpack_from("<Q", blob, 0x20)
            size, n = struct.unpack_from("<HH", blob, 0x36)
        else:
            phoff, = struct.unpack_from("<I", blob, 0x1c)
            size, n = struct.unpack_from("<HH", blob, 0x2a)
        self.segs, dyn = [], None
        for i in range(n):
            at = phoff + i * size
            if self.wide:
                kind, flags, off, va, _pa, fs, ms = struct.unpack_from("<IIQQQQQ", blob, at)
            else:
                kind, off, va, _pa, fs, ms, flags = struct.unpack_from("<IIIIIII", blob, at)
            if kind == 1:
                self.segs.append((va, off, fs, ms, flags))
            elif kind == 2:
                dyn = (off, fs)
        self.rel = self._relative(dyn) if self.wide and dyn else {}
        self.back = {}
        for at, val in self.rel.items():
            self.back.setdefault(val, []).append(at)

    def _relative(self, dyn):
        """a 64-bit program's pointers: where -> what (R_AARCH64_RELATIVE)"""
        tags = {}
        for i in range(0, dyn[1], 16):
            tag, val = struct.unpack_from("<QQ", self.b, dyn[0] + i)
            tags.setdefault(tag, val)
        out, at, size = {}, self.off(tags.get(7, 0)), tags.get(8, 0)
        if at is None:
            return out
        for r_off, info, add in struct.iter_unpack("<QQq", self.b[at:at + size // 24 * 24]):
            if info & 0xffffffff == 1027:
                out[r_off] = add
        return out

    def off(self, va):
        return next((o + va - v for v, o, fs, _ms, _f in self.segs if v <= va < v + fs), None)

    def va(self, off):
        return next((v + off - o for v, o, fs, _ms, _f in self.segs if o <= off < o + fs), None)

    def code(self, va):
        return any(v <= va < v + fs and f & 1 for v, _o, fs, _ms, f in self.segs)

    def word(self, va):
        if va in self.rel:
            return self.rel[va]
        at = self.off(va)
        return None if at is None or at + self.w > len(self.b) else \
            struct.unpack_from("<Q" if self.wide else "<I", self.b, at)[0]

    def pointers(self, val):
        if self.wide:
            return self.back.get(val, [])
        out, pat, i = [], struct.pack("<I", val), self.b.find(struct.pack("<I", val))
        while i >= 0:
            va = self.va(i)
            if va is not None and va % 4 == 0:
                out.append(va)
            i = self.b.find(pat, i + 1)
        return out

    def methods(self, cls):
        """the class's virtual methods, in order ([] = no such class)"""
        name = b"\0" + mangled(cls).encode() + b"\0"
        i = self.b.find(name)
        while i >= 0:
            va = self.va(i + 1)
            for at in self.pointers(va) if va is not None else ():
                for vt in self.pointers(at - self.w):
                    if self.word(vt - self.w) == 0 and self.code((self.word(vt + self.w) or 0) & ~1):
                        out, k = [], vt + self.w
                        while self.word(k) and self.code(self.word(k)):
                            out.append(self.word(k))
                            k += self.w
                        return out
            i = self.b.find(name, i + 1)
        return []

    def words(self, va, n):
        at = self.off(va)
        return struct.unpack_from("<%dI" % n, self.b, at) if at is not None and at + 4 * n <= len(self.b) else ()

    def length(self, va, most=120):
        """the instructions of a method: to the return no branch before it passes (0 = none found)"""
        far = 0
        for i, x in enumerate(self.words(va, most)):
            to = _branch64(x) if self.wide else _branch32(x)
            if to is not None and far < i + to < most:
                far = i + to
            if (_leaves64(x) if self.wide else _leaves32(x)) and i >= far:
                return i + 1
        return 0

    def print_of(self, va):
        """(instructions, fingerprint) of a method"""
        n = self.length(va)
        return n, fingerprint(self.words(va, n), self.wide)


def mangled(cls):
    return "%d%s" % (len(cls), cls)


def _signed(v, bits):
    return v - (1 << bits) if v >> (bits - 1) & 1 else v


def _branch32(x):
    return _signed(x & 0xffffff, 24) + 2 if x >> 28 != 15 and x >> 24 & 15 == 10 else None


def _leaves32(x):
    return x & 0xfffffff0 == 0xe12fff10 or x & 0xff000000 == 0xea000000 or x & 0xffff8000 == 0xe8bd8000


def _branch64(x):
    if x & 0xfc000000 == 0x14000000:
        return _signed(x & 0x3ffffff, 26)
    if x & 0xff000010 == 0x54000000 or x & 0x7e000000 == 0x34000000:
        return _signed(x >> 5 & 0x7ffff, 19)
    return _signed(x >> 5 & 0x3fff, 14) if x & 0x7e000000 == 0x36000000 else None


def _leaves64(x):
    return x == 0xd65f03c0 or x & 0xfffffc1f == 0xd61f0000 or x & 0xfc000000 == 0x14000000


def masked(x, wide):
    """an instruction without the addresses in it, which move from build to build (the runtime's drop_masked)"""
    if wide:
        if x & 0x7c000000 == 0x14000000:                    # b, bl
            return x & 0xfc000000
        if x & 0x9f000000 == 0x90000000:                    # adrp
            return x & 0x9f00001f
        if x & 0x7f800000 == 0x11000000:                    # add, an immediate
            return x & 0xffc003ff
        return x
    if x & 0x0e000000 == 0x0a000000:                        # b, bl
        return x & 0xff000000
    if x & 0x0fb00000 == 0x03000000:                        # movw, movt
        return x & 0xfff0f000
    return x


def fingerprint(words, wide):
    h = 0x811c9dc5
    for x in words:
        h = ((h ^ masked(x, wide)) * 0x01000193) & 0xffffffff
    return h


def _pick(program, methods, known):
    hits = []
    for slot, va in enumerate(methods):
        found = program.print_of(va)
        if found in known:
            hits.append("%d/%d/%08x" % ((slot,) + found))
    return hits[0] if len(hits) == 1 else None


def title_of(game):
    return (game or "").split("-", 1)[0]


def lines(blob, game):
    """The port lines for one build's drop targets, off its own program; [] when it has none a mode can use."""
    banks = BANKS.get(title_of(game), ())
    if not banks:
        return []
    program, out, names = Program(blob), [], []
    for cls, targets, fitted, ident, label in banks:
        methods = program.methods(cls)
        up = _pick(program, methods, RAISE)
        down = _pick(program, methods, KNOCK) if fitted else None
        if up:
            names.append(ident)
            out.append("text drop_%s %d %s %s %s %s" % (ident, targets, up, down or "-", mangled(cls), label))
            where = (SWITCHES3 if program.wide else SWITCHES).get(title_of(game), {}).get(ident)
            if where:
                out.append("text drop_%s_sw %s %s" % ((ident,) + where))
    if not names:
        return []
    return ["# the drop targets a mode can reset (dropbanks.py)", "text drop_banks " + " ".join(names)] + out


def read(value):
    """One bank's line taken apart: {targets, knock, label}, or None when it is not one."""
    parts = (value or "").split(None, 4)
    if len(parts) < 5 or not parts[0].isdigit():
        return None
    return {"targets": int(parts[0]), "knock": parts[2] != "-", "label": parts[4].strip()}


def read_switches(value, targets):
    """The targets' names of a bank's `_sw` line (PAD-2739), one a target; () when a mode cannot read their state."""
    m = re.match(r"(?:[op]\d+/[12]|[nb] (\S+)) (.+)$", (value or "").strip())
    names = tuple(n.strip() for n in m[2].split(",")) if m else ()
    if m and m[1] and len(m[1].split(",")) != targets:
        return ()
    return names if len(names) == targets and all(names) and len(set(names)) == targets else ()
