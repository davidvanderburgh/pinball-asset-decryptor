"""Which Spike 2 adjustments the machine's operator menu can actually show.

A tester asked why settings that read fine in the firmware never appear in the
game menu on a real machine (Mandalorian's ``ALLOW TOPPER CHEATS`` and
``THIS IS THE WAY DEBUG``).  The RE answer, written up in
the old spike2 hidden adjustments re notes, is that **nothing marks the
adjustment**: a hidden entry and a visible one are byte-for-byte alike in every
descriptor field (same type, same flags, same label struct).  Visibility is
decided by the MENU.

One firmware routine draws one PAGE of adjustments.  Its loop reaches the
descriptor through a small bounds-checked accessor::

    r0 = section pointer     # [+0]=table  [+4]=count  [+8]=elem
    r1 = id                  # list[i], or first+i when the list arg is NULL
    bl  accessor             # rec = table + elem*id

and its callers describe a page as either a NUL-terminated ``u16`` id list in
``.rodata`` or, when that argument is NULL, the inclusive id range ``r1..r2``.
Every title examined has exactly two adjustment pages — "Standard Adjustments"
(an explicit list of ~100 ids) and "Feature Adjustments" (one contiguous
range).  An adjustment in neither page cannot be reached from the menu.

This module finds those pages generically (no per-title addresses): locate the
section pointer, find the accessor by how often it is called right after the
section pointer is materialised, take the functions that call it as the
adjustment walkers, then recover each caller's arguments by a small backward
constant propagation.

**Refusing to guess** matters more than coverage here: a wrong "Debug" badge on
a real operator setting is worse than no badge.  James Bond 60th (of 14 titles
tested) exposes only its Standard page to this analysis, so :func:`statuses`
requires at least one list page AND at least one range page and returns ``None``
otherwise.

Reading the pages is also what makes it possible to CHANGE them.  The debug
tail always sits immediately above the feature page's last id, so raising that
one id exposes it — see :func:`widen_plan` and :func:`widened_bytes`, which
rewrite the single immediate the caller uses to set it (a tester: "it would be
cool to be able to write and activate these").

SPIKE 3 (PAD-2154).  A Spike 3 (64-bit) program draws its pages the same way:
one routine takes ``(x0 = id list or NULL, w1 = first, w2 = last, ...)``.  The
Standard page passes a NUL-terminated ``u16`` list a one-line getter returns
(``adrp x0 ; add x0 ; ret``), the Feature page ``mov x0, #0`` and the range as
two ``mov wN, #imm`` (Star Wars ELG 1.10: 159..193, so ``AD_PHOTO_SHOOT``, 194,
is above the end exactly as on its Spike 2 build).  :class:`MenuVisibility64`
reads them; the widening rewrites the ``mov w2, #last`` the same way.
"""
import collections
import struct

# Unreachable adjustments come in two very different flavours and must not be
# conflated.  These families are genuine operator settings that simply live on
# another service screen — Guided Setup, the audio page, the volume screen, the
# redemption and tournament menus — rather than in Adjustments.  The names are
# system-side and identical across every title, so recognising them by name is
# safe in a way that guessing at game-specific names would not be.
_SERVICE_PREFIXES = (
    "AD_SOUND_", "AD_SOFTWARE_UPDATE_", "AD_TOURNAMENT_", "AD_REDEMPTION_",
    "AD_TICKET_",
)
_SERVICE_NAMES = frozenset((
    "AD_MUSIC_VOLUME", "AD_SPEAKER_BALANCE", "AD_BACKBOX_SPEAKER_TYPE",
    "AD_CABINET_SPEAKER_TYPE", "AD_COIN_DOOR", "AD_COIN_ACCEPTOR",
    "AD_COIN_DOOR_INTERLOCK_SWITCH_PRESENT", "AD_BILL_VALIDATOR",
    "AD_FAST_SETUP", "AD_HOW_TO_CONNECT_MESSAGE", "AD_KNOCKER_STYLE",
    "AD_COIL_PULSE_POWER", "AD_FLASH_LAMP_POWER", "AD_GAME_ID",
    "AD_LOCATION_ID", "AD_CUSTOM_MESSAGE",
))

VISIBLE, SERVICE, DEBUG = "", "service", "debug"

# ARM encodings the argument recovery understands.
_MOVW = 0x03000000
_MOVT = 0x03400000
_MOV_IMM = 0x03A00000
_LDR_PC = 0x059F0000
_MOV_REG = 0x01A00000
_BL = 0x0B000000
_PUSH_LR = 0xE92D4000
_STR_LR = 0xE52DE004
_BX_LR = 0x012FFF1E

_MAX_LIST = 600            # a page id list longer than this is not a page
_MIN_LIST = 5              # ...and a shorter one is some other small array
_MIN_RANGE = 4

# A recovered argument, with where it came from: ``off`` is the file offset of
# the instruction that last wrote the register and ``form`` names its encoding.
# Only "mov" and "movw" can be rewritten in place — a value that arrived
# through another register or a literal pool has no single immediate to edit,
# and the literal could be shared with code we haven't read.
_Arg = collections.namedtuple("_Arg", "value off form")
_PATCHABLE_FORMS = ("mov", "movw", "movz64", "movk64")
_S3_NO_PAGE = (0, 0x17)       # Spike 3 row categories with no page a stock machine draws (PAD-2154)


def _kind(name):
    if name in _SERVICE_NAMES or name.startswith(_SERVICE_PREFIXES):
        return SERVICE
    return DEBUG


class MenuVisibility(object):
    """Operator-menu pages of an :class:`~.adjustments.AdjustmentTable`."""

    def __init__(self, table):
        self.t = table
        self.data = table.data
        self.text = table._loads[0]          # (file_off, vaddr, filesz)
        self._consts = None                  # {address: [(off, rd), ...]}
        self._bls = None                     # {target va: [file offs]}

    # ---- one pass over .text -------------------------------------------
    def _scan(self):
        """Materialised ``movw``/``movt`` addresses and every ``bl`` target.

        Both are needed for the whole hunt, and the text segment is up to
        ~190 MB on the biggest titles, so they are collected in a single pass
        over a cast memoryview rather than a ``struct.unpack_from`` per word.
        """
        if self._consts is not None:
            return
        po, _pv, fsz = self.text
        base = (po + 3) & ~3
        n = (po + fsz - base) // 4
        words = memoryview(self.data)[base:base + n * 4].cast("I")
        consts, bls, last = {}, {}, {}
        for j in range(n):
            w = words[j]
            op = w & 0x0FF00000
            if op == _MOVW:
                last[(w >> 12) & 0xF] = (j, ((w >> 16) & 0xF) << 12 | (w & 0xFFF))
            elif op == _MOVT:
                rd = (w >> 12) & 0xF
                prev = last.get(rd)
                if prev is not None and j - prev[0] <= 16:
                    hi = ((w >> 16) & 0xF) << 12 | (w & 0xFFF)
                    consts.setdefault((hi << 16) | prev[1], []).append(
                        (base + 4 * j, rd))
            elif (w & 0x0F000000) == _BL:
                imm = w & 0xFFFFFF
                if imm & 0x800000:
                    imm -= 0x1000000
                off = base + 4 * j
                bls.setdefault(self.t._va(off) + 8 + imm * 4, []).append(off)
        self._consts, self._bls = consts, bls

    # ---- small helpers --------------------------------------------------
    def _bl_target(self, off):
        w = struct.unpack_from("<I", self.data, off)[0]
        if (w & 0x0F000000) != _BL:
            return None
        imm = w & 0xFFFFFF
        if imm & 0x800000:
            imm -= 0x1000000
        return self.t._va(off) + 8 + imm * 4

    def _func_start(self, off, limit=4000):
        """Walk back to the enclosing prologue."""
        for k in range(limit):
            w = struct.unpack_from("<I", self.data, off - 4 * k)[0]
            if (w & 0xFFFF4000) == _PUSH_LR and (w & 0x0FFF0000) == 0x092D0000:
                return self.t._va(off - 4 * k)
            if w == _STR_LR:
                return self.t._va(off - 4 * k)
        return None

    def _trivial_getter(self, va):
        """``movw r0 / movt r0 / bx lr`` -> the constant it returns, else None.

        The Standard page's id list reaches its call site through exactly such
        a getter on several titles, so the argument recovery has to see through
        one level of call.
        """
        if va is None:
            return None
        off = self.t._off(va)
        if off is None or off + 12 > len(self.data):
            return None
        w0, w1, w2 = struct.unpack_from("<3I", self.data, off)
        if (w0 & 0x0FF0F000) != _MOVW or (w1 & 0x0FF0F000) != _MOVT:
            return None
        if (w2 & 0x0FFFFFFF) != _BX_LR:
            return None
        lo = ((w0 >> 16) & 0xF) << 12 | (w0 & 0xFFF)
        hi = ((w1 >> 16) & 0xF) << 12 | (w1 & 0xFFF)
        return (hi << 16) | lo

    def _args(self, call_off, back=40):
        """``{reg: _Arg}`` for r0..r3 at a call site, best effort.

        Only the forms the compiler actually uses to set up a page call are
        modelled; anything else drops the register so an unknown value can
        never be mistaken for a real argument.  Each surviving value carries
        the instruction it came from, which is what lets :func:`widen_plan`
        offer to rewrite one of them.
        """
        r = {}
        for k in range(back, 0, -1):
            off = call_off - 4 * k
            if off < 0:
                continue
            w = struct.unpack_from("<I", self.data, off)[0]
            if w >> 28 != 0xE:                     # conditional -> ignore
                continue
            op = w & 0x0FF00000
            rd = (w >> 12) & 0xF
            if op == _MOVW:
                r[rd] = _Arg(((w >> 16) & 0xF) << 12 | (w & 0xFFF), off, "movw")
            elif op == _MOVT:
                imm = ((w >> 16) & 0xF) << 12 | (w & 0xFFF)
                prev = r.get(rd)
                r[rd] = _Arg(((prev.value if prev else 0) & 0xFFFF)
                             | (imm << 16), off, "movt")
            elif op == _MOV_IMM:
                imm, rot = w & 0xFF, ((w >> 8) & 0xF) * 2
                r[rd] = _Arg((((imm >> rot) | (imm << (32 - rot)))
                              & 0xFFFFFFFF if rot else imm), off, "mov")
            elif (w & 0x0FFF0000) == _LDR_PC:
                lit = self.t._off(self.t._va(off) + 8 + (w & 0xFFF))
                if lit is None:
                    r.pop(rd, None)
                else:
                    r[rd] = _Arg(struct.unpack_from("<I", self.data, lit)[0],
                                 lit, "literal")
            elif (w & 0x0FEF0FF0) == _MOV_REG:
                rm = w & 0xF
                if rm in r:
                    # The value is real but its immediate is somewhere else,
                    # in a register that may have other readers — keep the
                    # value, refuse to call it a patch site.
                    r[rd] = _Arg(r[rm].value, r[rm].off, "reg")
                else:
                    r.pop(rd, None)
            elif (w & 0x0F000000) == _BL:
                got = self._trivial_getter(self._bl_target(off))
                if got is None:
                    r.pop(0, None)
                else:
                    r[0] = _Arg(got, off, "getter")
                for scratch in (1, 2, 3, 12):
                    r.pop(scratch, None)
            elif (w & 0x0C000000) == 0x00000000:
                # Some other data-processing form.  TST/TEQ/CMP/CMN write no
                # register; everything else makes rd unknown.  (Getting this
                # wrong the other way matters: the stores that spill the stack
                # arguments of a page call sit between the ``mov``s and the
                # ``bl``, and treating their source register as a destination
                # threw away the r0 = 0 that marks a range page.)
                if (w >> 21) & 0xF not in (0x8, 0x9, 0xA, 0xB):
                    r.pop(rd, None)
            elif (w & 0x0C100000) == 0x04100000:        # ldr/ldrb rd, [...]
                r.pop(rd, None)
            elif (w & 0x0E100000) == 0x08100000:        # ldm {...}
                for reg in (0, 1, 2, 3):
                    if w >> reg & 1:
                        r.pop(reg, None)
        return r

    def _id_list(self, va):
        """A NUL-terminated ``u16`` list of valid adjustment ids, or None."""
        off = self.t._off(va)
        if off is None:
            return None
        ids = []
        while len(ids) < _MAX_LIST:
            if off + 2 > len(self.data):
                return None
            v = struct.unpack_from("<H", self.data, off)[0]
            if v == 0:
                break
            if not 0 < v < self.t.count:
                return None
            ids.append(v)
            off += 2
        return ids or None

    # ---- the hunt -------------------------------------------------------
    def _pages_raw(self):
        """``[(kind, [ids], call_off, {reg: _Arg})]`` for every page found."""
        rec = getattr(self.t, "record_va", None)
        if rec is None:
            return []
        self._scan()
        sites = [o for o, rd in self._consts.get(rec + 4, []) if rd == 0]
        if not sites:
            return []
        # The accessor is whatever those sites call immediately afterwards.
        calls = {}
        for off in sites:
            for k in (1, 2, 3):
                tgt = self._bl_target(off + 4 * k)
                if tgt is not None:
                    calls[tgt] = calls.get(tgt, 0) + 1
                    break
        if not calls:
            return []
        accessor = max(calls, key=calls.get)
        walkers = set()
        for off in sites:
            for k in (1, 2, 3):
                if self._bl_target(off + 4 * k) == accessor:
                    start = self._func_start(off)
                    if start is not None:
                        walkers.add(start)
                    break
        out = []
        for fn in walkers:
            for call in self._bls.get(fn, ()):
                a = self._args(call)
                r0, r1, r2 = a.get(0), a.get(1), a.get(2)
                if r0 and r0.value:
                    ids = self._id_list(r0.value)
                    if ids and len(ids) >= _MIN_LIST:
                        out.append(("list", ids, call, a))
                elif r0 is not None and r0.value == 0 \
                        and r1 is not None and r2 is not None \
                        and 0 < r1.value <= r2.value < self.t.count \
                        and r2.value - r1.value >= _MIN_RANGE:
                    out.append(("range",
                                list(range(r1.value, r2.value + 1)), call, a))
        return out

    def pages(self):
        """``[(kind, [ids])]`` for every adjustment page the menu can draw."""
        return [(kind, ids) for kind, ids, _call, _a in self._pages_raw()]

    def visible(self):
        """The set of menu-reachable ids, or ``None`` if it can't be trusted.

        Both page shapes must be present.  A title that yields only one of them
        (James Bond 60th) has not been fully read, and its complement would
        wrongly condemn most of the game's own settings.
        """
        pages = self.pages()
        kinds = {k for k, _ids in pages}
        if not {"list", "range"} <= kinds:
            return None
        ids = set()
        for _kind, page in pages:
            ids |= set(page)
        return ids

    def range_page(self):
        """``(first, last, call_off, end_arg)`` for the ONE contiguous-range
        page, or ``None``.

        Everything the widening depends on is checked here: both page shapes
        have to have been found (the :meth:`visible` gate), and there has to be
        exactly one range page — a build with two would leave "which one is
        Feature Adjustments?" to a guess, and the wrong guess rewrites a page
        the operator uses every day.
        """
        raw = self._pages_raw()
        kinds = {k for k, _ids, _c, _a in raw}
        if not {"list", "range"} <= kinds:
            return None
        ranges = [(ids, call, a) for k, ids, call, a in raw if k == "range"]
        if len(ranges) != 1:
            return None
        ids, call, args = ranges[0]
        end = args.get(2)
        if end is None or end.value != ids[-1]:
            return None
        return ids[0], ids[-1], call, end


class MenuVisibility64(MenuVisibility):
    """:class:`MenuVisibility` for a Spike 3 (AArch64) program (PAD-2154).

    The pages (which ids the menu can reach, for :func:`statuses`) are read
    from the page builder: every ``b``/``bl`` whose ``x0`` is ``mov x0, #0`` and
    whose ``w1``/``w2`` are ``mov`` immediates making a range of setting ids is a
    range page; the routine they call is the page routine only when it also has
    a caller handing it an id list, and it loads the settings table's pointer
    itself (the audits pages have a routine of the very same shape, which does
    not).  Exactly one such routine, or nothing.

    Widening does NOT patch that builder: the game pages read their range from
    the getter :meth:`range_getter` finds, and only rewriting that getter put
    hidden rows on the machine's menu (rig, Pokemon LE 0.88).  See
    docs/plans/pad2154_spike3_menu_patches.md."""

    _BACK = 12

    def __init__(self, table):
        self.t = table
        self.data = table.data
        from .stock_scan64 import Program64
        self.p = Program64(table.data)

    def _word(self, va):
        off = self.p.va2off(va)
        return struct.unpack_from("<I", self.data, off)[0] if off is not None else None

    def _args(self, call_va, back=None):
        """``{reg: _Arg}`` of ``x0``..``x2`` set in the run of code before the call at
        *call_va* (stopping at another call, branch or return): a ``mov`` immediate
        (``movz64``), or for ``x0`` an ``adrp``/``add`` address or a call of a getter
        that returns one (``getter``)."""
        out, pages = {}, {}
        seq = []
        for k in range(1, (back or self._BACK) + 1):
            w = self._word(call_va - 4 * k)
            if w is None or (w & 0x7C000000) == 0x14000000 or w == 0xD65F03C0 \
                    or (w & 0xFF000010) == 0x54000000 or (w & 0x7E000000) == 0x34000000:
                if w is not None and (w & 0xFC000000) == 0x94000000 and 0 not in out:
                    # x0 is the result of the call just before: a getter of a list?
                    tgt = call_va - 4 * k + 4 * _sext26(w)
                    got = self._getter(tgt)
                    if got is not None:
                        out[0] = _Arg(got, None, "getter")
                break
            seq.append((call_va - 4 * k, w))
        for va, w in reversed(seq):              # forwards, so adrp precedes its add
            rd = w & 31
            if (w & 0x7F800000) == 0x52800000 and not (w >> 21) & 3:      # movz w/x, #imm16
                out[rd] = _Arg((w >> 5) & 0xFFFF, self.p.va2off(va), "movz64")
            elif (w & 0x9F000000) == 0x90000000:
                pages[rd] = _adrp_target(w, va)
                out.pop(rd, None)
            elif (w & 0xFFC00000) == 0x91000000 and ((w >> 5) & 31) in pages:
                out[rd] = _Arg(pages[(w >> 5) & 31] + ((w >> 10) & 0xFFF), None, "addr")
            elif rd in out and not (w & 0xFF000000) in (0xF9000000, 0xB9000000, 0x79000000,
                                                       0x39000000, 0xA9000000, 0x29000000):
                out.pop(rd, None)                # overwritten some other way (stores write no reg)
        return out

    def _getter(self, va):
        w0, w1, w2 = (self._word(va + 4 * k) for k in range(3))
        if None in (w0, w1, w2) or w2 != 0xD65F03C0:
            return None
        if (w0 & 0x9F00001F) != 0x90000000 or (w1 & 0xFFC003FF) != 0x91000000:
            return None
        return _adrp_target(w0, va) + ((w1 >> 10) & 0xFFF)

    def _pages_raw(self):
        import numpy as np
        p, count = self.p, self.t.count
        w = p.tw
        calls = np.nonzero((w & 0x7C000000) == 0x14000000)[0]          # b and bl
        near = np.zeros(len(w), dtype=bool)
        zero_x0 = np.nonzero(w == 0xD2800000)[0]                        # mov x0, #0
        for k in range(1, self._BACK + 1):
            j = zero_x0 + k
            near[j[j < len(w)]] = True
        by_target = {}
        for i in calls[near[calls]].tolist():
            va = p.tlo + 4 * i
            a = self._args(va)
            x0, f, l = a.get(0), a.get(1), a.get(2)
            if x0 is None or x0.form != "movz64" or x0.value != 0 or f is None or l is None:
                continue
            if not (0 < f.value < l.value < count and l.value - f.value >= _MIN_RANGE):
                continue
            tgt = va + 4 * _sext26(int(w[i]))
            by_target.setdefault(tgt, []).append(
                ("range", list(range(f.value, l.value + 1)), va, a))
        found = []
        slots = self._table_slots()
        for tgt, ranges in by_target.items():
            if not self._loads_any(tgt, slots):
                continue
            lists = []
            ii = np.nonzero(((w & 0x7C000000) == 0x14000000)
                            & ((p.tlo + 4 * (np.arange(len(w)) + _sext26_np(w))) == tgt))[0]
            for i in ii.tolist():
                va = p.tlo + 4 * i
                a = self._args(va)
                x0 = a.get(0)
                if x0 is None or x0.form not in ("getter", "addr"):
                    continue
                ids = self._id_list(x0.value)
                if ids and len(ids) >= _MIN_LIST:
                    lists.append(("list", ids, va, a))
            if lists:
                found.append(lists + ranges)
        return found[0] if len(found) == 1 else []

    def pages(self):
        return [(k, ids) for k, ids, _c, _a in self._pages_raw()]

    def visible(self):
        """As :meth:`MenuVisibility.visible`, less the rows the game's own
        per-row filter keeps off the pages (:meth:`hidden_rows`)."""
        ids = MenuVisibility.visible(self)
        return None if ids is None else ids - self.hidden_rows()

    def range_getter(self):
        """``(first, last, getter_va, movk_off)`` of the game's settings range, or None.

        On Spike 3 the operator menu's game pages (Game Settings, Game Types,
        Device Enables, Coil Settings ...) each list the rows of one category
        out of ONE range of ids, and the game hands that range over through a
        five-instruction getter::

            mov x1, x0 ; mov w2, #first ; movk w2, #last, lsl #16 ; mov w0, #1 ; str w2, [x1]

        Every one of the nine titles surveyed has it.  Some have a second,
        narrower one (Game Settings' own); the game range is the one reaching
        furthest, and it must be the only one that does.  Rows above ``last``
        are on no page at all, whatever their category.  Rewriting the movk
        (rig-proven on Pokemon LE 0.88) is what puts them on the menu; the
        builder call :meth:`_pages_raw` finds is not used by those pages.
        """
        import numpy as np
        w, count = self.p.tw, self.t.count
        hits = []
        for i in np.nonzero(w[:-4] == 0xAA0003E1)[0].tolist():            # mov x1, x0
            a, b, c, e = (int(x) for x in w[i + 1:i + 5])
            if (a & 0xFFE0001F) == 0x52800002 and (b & 0xFFE0001F) == 0x72A00002 \
                    and c == 0x52800020 and e == 0xB9000022:
                lo, hi = (a >> 5) & 0xFFFF, (b >> 5) & 0xFFFF
                if 0 < lo < hi < count and hi - lo >= _MIN_RANGE:
                    va = self.p.tlo + 4 * i
                    hits.append((lo, hi, va, self.p.va2off(va + 8)))
        if not hits:
            return None
        top = max(h[1] for h in hits)
        best = [h for h in hits if h[1] == top]
        return best[0] if len(best) == 1 else None

    def hidden_rows(self):
        """Ids the game keeps off its menu pages even inside the range.

        Pokemon and Fallout check each row against a 64-bit mask next to the
        range getter (``sub wB, wB, #base ; ... lsr x0, xMask, xB ; cmp wB, #n``):
        a set bit hides the row.  Pokemon LE 0.88 hides 282/283 (the two Light
        Pokemon Master rows) this way, which the rig shows.  Empty when there
        is no such filter."""
        got = self.range_getter()
        if got is None:
            return set()
        w, tlo = self.p.tw, self.p.tlo
        gi = (got[2] - tlo) // 4
        found = []
        for i in range(max(12, gi - 64), min(len(w) - 4, gi + 64)):
            x = int(w[i])
            if (x & 0xFFE0FC1F) != 0x9AC02400:                  # lsr x0, xn, xm
                continue
            rn, rm = (x >> 5) & 31, (x >> 16) & 31
            mask, base, top = None, None, 64
            for k in range(1, 12):
                y = int(w[i - k])
                if (y & 0x7F80001F) == (0x51000000 | rm) and ((y >> 5) & 31) == rm:
                    base = (y >> 10) & 0xFFF                    # sub wB, wB, #base
                elif (y & 0xFF80001F) in (0xD2800000 | rn, 0xF2800000 | rn):
                    mask = (mask or 0) | (((y >> 5) & 0xFFFF) << (16 * ((y >> 21) & 3)))
            for k in range(1, 4):
                y = int(w[i + k])
                if (y & 0xFF80001F) == 0x7100001F:
                    top = min(64, (y >> 10) & 0xFFF)
            if mask is not None and base is not None:
                found.append({base + b for b in range(top) if mask >> b & 1})
        return found[0] if len(found) == 1 else set()

    def category(self, i):
        """Row *i*'s menu page number (the halfword at +0x3a of its record)."""
        off = self.p.va2off(self.t.table_va + 64 * i + 0x3A)
        return struct.unpack_from("<H", self.data, off)[0]

    def offerable(self, plan_first, plan_last):
        """A test ``f(i)`` for whether widening up to row *i* really shows it.

        Spike 3 menu pages each list ONE category out of the game range, so a
        row only shows when its category has a page.  Categories 0 and 0x17
        have none: they hold the rows a title keeps in its range yet off every
        page (Transformers' Debug Menu Show and fixture tests, Pokemon's Photo
        Shoot rows; 0x17 is Pokemon's Magikarp topper page, drawn only with that
        topper fitted), so rows in them are never offered.  Any other
        category counts as a page when more than one stock row in the range
        already sits in it (Pokemon's Game Types, rig-proven).  Rows
        :meth:`hidden_rows` names stay hidden whatever the range."""
        hidden = self.hidden_rows()
        count = {}
        for i in range(plan_first, plan_last + 1):
            if i not in hidden:
                c = self.category(i)
                count[c] = count.get(c, 0) + 1

        def shows(i):
            c = self.category(i)
            return i not in hidden and c not in _S3_NO_PAGE and count.get(c, 0) > 1
        return shows

    def range_page(self):
        """The game range from :meth:`range_getter`, as ``(first, last, getter_va,
        end_arg)`` with *end_arg* the ``movk`` holding ``last``; or None."""
        got = self.range_getter()
        if got is None:
            return None
        lo, hi, va, off = got
        return lo, hi, va, _Arg(hi, off, "movk64")

    def _table_slots(self):
        """The addresses holding a pointer to the settings table's record (or to the table)."""
        import numpy as np
        rt, ra = self.p.rel_to, self.p.rel_at
        sections = ra[rt == self.t.table_va]
        return set(ra[np.isin(rt, sections)].tolist()) | set(sections.tolist())

    def _loads_any(self, fn, slots):
        """Whether the function at *fn* builds one of *slots* (``adrp`` + ``ldr``/``add``)."""
        from .stock_scan64 import function_extent
        end = function_extent(self.p, fn)[0]
        pages = {}
        for va in range(fn, end, 4):
            w = self._word(va)
            if w is None:
                return False
            if (w & 0x9F000000) == 0x90000000:
                pages[w & 31] = _adrp_target(w, va)
            elif (w & 0xFFC00000) in (0xF9400000, 0x91000000) and ((w >> 5) & 31) in pages:
                scale = 8 if (w & 0xFFC00000) == 0xF9400000 else 1
                if pages[(w >> 5) & 31] + ((w >> 10) & 0xFFF) * scale in slots:
                    return True
        return False


def _sext26(w):
    o = w & 0x3FFFFFF
    return o - (1 << 26) if o & 0x2000000 else o


def _sext26_np(w):
    import numpy as np
    o = (w & 0x3FFFFFF).astype(np.int64)
    return np.where(o & 0x2000000, o - (1 << 26), o)


def _adrp_target(w, va):
    imm = (((w >> 5) & 0x7FFFF) << 2) | ((w >> 29) & 3)
    if imm & (1 << 20):
        imm -= 1 << 21
    return (va & ~0xFFF) + (imm << 12)


def _visibility(table):
    """The page reader for *table*'s program: 32-bit Spike 2 or 64-bit Spike 3."""
    if getattr(table, "wide", False):
        return MenuVisibility64(table)
    return MenuVisibility(table)


def statuses(table):
    """``{id: VISIBLE | SERVICE | DEBUG}``, or ``None`` if unreadable.

    ``SERVICE`` is an adjustment the operator can still change, just from
    another service-menu screen; ``DEBUG`` is one no menu reaches at all.
    """
    try:
        vis = _visibility(table).visible()
    except Exception:
        return None
    if vis is None:
        return None
    out = {}
    for i in range(table.count):
        name = table.names[i] or ""
        out[i] = VISIBLE if i in vis else _kind(name)
    return out


# ---------------------------------------------------------------------------
# Widening the Feature Adjustments page — showing the debug tail on the machine
#
# The tail is unreachable because it sits ABOVE the feature page's last id, and
# that id is one immediate in the page's caller.  Raising it is therefore a
# size-neutral single-instruction patch (13 of the 14 titles surveyed set it
# with a plain ``mov``/``movw``), which keeps the existing exact-size ELF
# write + .sidx refresh applicable unchanged.
#
# Only the END moves.  The settings the operator edits on other service screens
# sit in the gaps BELOW the range, mixed in with ids the Standard page already
# lists, so there is no contiguous way to reach them and no attempt is made to.
# ---------------------------------------------------------------------------

def _enc_mov_imm(word, value):
    """``mov rd, #value`` reusing *word*'s condition/rd, or None if the
    8-bit-rotated immediate can't express *value*."""
    for rot in range(16):
        imm = ((value << (2 * rot)) | (value >> (32 - 2 * rot))) & 0xFFFFFFFF
        if imm <= 0xFF:
            return (word & ~0xFFF) | (rot << 8) | imm
    return None


def _enc_movw(word, value):
    """``movw rd, #value`` reusing *word*'s condition/rd, or None."""
    if not 0 <= value <= 0xFFFF:
        return None
    return (word & ~0x000F0FFF) | ((value & 0xF000) << 4) | (value & 0xFFF)


def _enc_movz64(word, value):
    """AArch64 ``mov wN, #value`` (movz) reusing *word*'s register, or None."""
    if not 0 <= value <= 0xFFFF:
        return None
    return (word & ~(0xFFFF << 5)) | (value << 5)


_ENCODERS = {"mov": _enc_mov_imm, "movw": _enc_movw, "movz64": _enc_movz64,
             "movk64": _enc_movz64}     # same imm16 field, at lsl #16


def widen_plan(table):
    """What raising the Feature Adjustments page's last id could expose.

    Returns ``None`` when this build must not be touched — its menu couldn't be
    fully read, it has no single range page, the end id doesn't come from an
    immediate we can rewrite, or there is nothing above the range anyway.
    Otherwise::

        {"first": int, "last": int, "call": int, "off": int, "form": str,
         "candidates": [{"id", "name"}, ...]}

    ``candidates`` are the ids above the current end, in menu order and each
    individually reachable — pick one and everything up to it becomes visible,
    because the page is a range and cannot skip.
    """
    try:
        page = _visibility(table).range_page()
    except Exception:
        return None
    if page is None:
        return None
    first, last, call, end = page
    if end.form not in _PATCHABLE_FORMS:
        return None
    word = struct.unpack_from("<I", table.data, end.off)[0]
    enc = _ENCODERS[end.form]
    try:
        vis = _visibility(table)
        shows = vis.offerable(first, last) if hasattr(vis, "offerable") else None
    except Exception:
        return None
    cands = []
    for i in range(last + 1, table.count):
        name = table.names[i] or ""
        if not name.startswith("AD_"):
            continue
        if enc(word, i) is None:
            break                      # no further id is reachable either
        if shows is not None and not shows(i):
            continue                   # in range, yet on no page (Spike 3)
        cands.append({"id": i, "name": name})
    if not cands:
        return None
    return {"first": first, "last": last, "call": call, "off": end.off,
            "form": end.form, "candidates": cands}


def widened_bytes(table, buf, last_id, plan=None):
    """*buf* (this build's ELF bytes) with the feature page ending at *last_id*.

    Exact-size — one instruction is rewritten in place.  The result is read
    back through the same analysis that found the page before it is returned,
    so a patch that didn't land the way it was meant to raises instead of
    shipping: this edits executable code, and a menu that walks the wrong ids
    is not something the user could be expected to notice until the machine
    was in front of them.

    Pass the *plan* a caller already has (locating the page means scanning the
    whole text segment, which is seconds on the biggest titles).
    """
    if plan is None:
        plan = widen_plan(table)
    if plan is None:
        raise ValueError("this build's Adjustments menu can't be widened")
    if not plan["last"] < last_id <= plan["candidates"][-1]["id"]:
        raise ValueError("id 0x%02X is not one of this menu's hidden settings"
                         % last_id)
    if len(buf) != len(table.data):
        raise ValueError("the firmware changed size — refusing to patch it")
    out = bytearray(buf)
    word = struct.unpack_from("<I", out, plan["off"])[0]
    new = _ENCODERS[plan["form"]](word, last_id)
    if new is None:
        raise ValueError("0x%02X doesn't fit this build's instruction" % last_id)
    struct.pack_into("<I", out, plan["off"], new)
    out = bytes(out)
    check = _visibility(table)
    check.data = out
    if plan["form"] == "movk64":
        from .stock_scan64 import Program64
        check.p = Program64(out)
        got = check.range_getter()
        if got is None or got[0] != plan["first"] or got[1] != last_id:
            raise ValueError("the patched menu range didn't read back as "
                             "0x%02X..0x%02X" % (plan["first"], last_id))
        return out
    args = check._args(plan["call"])
    got = args.get(1), args.get(2)
    if (got[0] is None or got[0].value != plan["first"]
            or got[1] is None or got[1].value != last_id):
        raise ValueError("the patched menu page didn't read back as "
                         "0x%02X..0x%02X" % (plan["first"], last_id))
    return out
