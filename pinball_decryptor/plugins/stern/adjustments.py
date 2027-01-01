"""Spike 2 operator-adjustment DEFAULT decoder + patcher (game ELF).

A machine's operator settings/adjustments are stored on the card's /data
partition, in ``/data/nv/<title>/NVM`` (a ring of generations, each a 'MAP0' map
of 44-byte records keyed by SHA1 of the menu caption, read back by the game at
boot; :mod:`.machine_settings` reads it).  Editing that store while the game is
stopped does not change the machine's settings (PAD-1690; on a machine that has
played, :mod:`.settings_store` can, PAD-2777).  A card has no store yet, so its
lever is the COMPILED DEFAULT in the game ELF (``game_real``): the
game takes these on a fresh store / factory reset, so patching e.g. free-play's
default flips a fresh card to free play.  A machine that already has a stored
value keeps it if it was changed on the machine (:mod:`.machine_settings` says
which).

The layout was reverse-engineered across Led Zeppelin (1.21/1.22) and Elvira HoH
(see the old spike2 settings defaults handoff notes):

  * ``names[]`` — a packed ``char*[N]`` of the ``AD_*`` strings, indexed by
    adjustment id (``AD_INVALID`` = 0).
  * a ``.data`` section record ``{live, table, count, elem, node}`` whose
    ``count == len(names)`` and ``elem`` is the per-entry struct size (44 bytes
    on LZ, 32 on Elvira — the record carries it, so we never assume).
  * the descriptor array at ``table``: ``count`` entries of ``elem`` bytes, with
    STABLE field offsets ``default @+0x04, min @+0x08, max @+0x0c`` and
    ``step @+0x10``.

Everything is derived from the ELF bytes alone; patching a default is
size-neutral (one 4-byte field), so the card's ``.sidx`` refresh applies
unchanged.  This module is pure (bytes in / bytes out); the ext4 read/write and
sidx refresh live in :mod:`.explorer`.
"""
import re
import struct

from .factory_volume import ADJUSTMENT as MASTER_VOLUME
from .factory_volume import MAX_VOLUME as MAX_MASTER_VOLUME

_AD_RE = re.compile(rb"AD_[A-Z0-9_]{2,80}\x00")
OFF_DEFAULT, OFF_MIN, OFF_MAX, OFF_STEP = 0x04, 0x08, 0x0c, 0x10
# Later in the same descriptor: the operator menu's own caption for this
# adjustment ("GRAND CHAMPION SCORE") and its one-line help ("Change the
# default Grand Champion Score.").  Used by :mod:`.high_scores` to tie a
# high-score record to the adjustment holding that slot's default score.
OFF_MENU_LABEL, OFF_MENU_HELP = 0x18, 0x20

# Values are shown in the firmware's own internal units.  We previously
# assumed the master volume displayed as internal/4 (a 0-16 menu scale), but
# a tester's hardware test (LZ LE 1.22, 2026-07-20) disproved it: his
# machine's Guided Setup showed 30 on a raw scale.  That 30 is now RE'd (see
# :mod:`.factory_volume`): the firmware's volume getter rejects anything over
# 63, Stern's compiled default is 64 on every card checked, so the shipped
# default never applies and the game falls back to a built-in byte of its own
# — which a factory reset writes straight in as well.  So no scale is applied
# anywhere, the row is capped at 63, and :func:`curated_rows` shows that
# built-in number as the card's value when the caller has looked it up.  The
# per-row ``scale`` plumbing stays (presets store internal units through it).

# Enum value -> label for the enum settings we expose.  The stored value is an
# index; the machine shows the label.  Language index 0 = English is confirmed
# on-machine; 1..4 follow the standard Stern order.  The editor always shows the
# index next to the label so the exact value is never hidden.
LANGUAGE_LABELS = ["English", "German", "French", "Spanish", "Italian"]
ONOFF_LABELS = ["Off", "On"]


#: PAD-1321: a Spike 3 game program (64-bit ARM, a PIE) holds the same table with 8-byte pointers.
#: Its descriptor is 64 bytes: the value's address @0, default/min/max/step (i32) @0x08/0x0c/0x10/0x14,
#: the caption @0x20, the row caption's line (five language pointers and a zero) @0x28, the help @0x30,
#: and the display kind (u16) @0x38 with the feature category (u16) @0x3a.  Every pointer the loader
#: relocates is stored in the file as its own value (load base 0), so it reads as written.
WIDE_FIELDS = {"default": 0x08, "min": 0x0c, "max": 0x10, "step": 0x14,
               "label": 0x20, "row": 0x28, "help": 0x30, "kind": 0x38}
NARROW_FIELDS = {"default": OFF_DEFAULT, "min": OFF_MIN, "max": OFF_MAX, "step": OFF_STEP,
                 "label": OFF_MENU_LABEL, "row": None, "help": OFF_MENU_HELP, "kind": 0x24}


def is_wide(data):
    """True for a little-endian 64-bit ELF (a Spike 3 game program)."""
    return len(data) >= 0x40 and data[:4] == b"\x7fELF" and data[4] == 2 and data[5] == 1


def _load_segments_wide(data):
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x36)
    segs = []
    for i in range(e_phnum):
        base = e_phoff + i * e_phentsize
        if base + 56 > len(data):
            break
        p_type = struct.unpack_from("<I", data, base)[0]
        p_offset, p_vaddr, _pa, p_filesz = struct.unpack_from("<4Q", data, base + 8)
        if p_type == 1:
            segs.append((p_offset, p_vaddr, p_filesz))
    return segs


def _load_segments(data, wide_ok=False):
    """PT_LOAD segments as ``[(file_off, vaddr, filesz), ...]`` from the ELF
    program headers (manual parse — no pyelftools dependency).  Returns [] if
    it isn't a little-endian 32-bit ELF (or, with *wide_ok*, a 64-bit one)."""
    if wide_ok and is_wide(data):
        return _load_segments_wide(data)
    if len(data) < 0x34 or data[:4] != b"\x7fELF":
        return []
    if data[4] != 1 or data[5] != 1:            # 32-bit, little-endian
        return []
    e_phoff = struct.unpack_from("<I", data, 0x1c)[0]
    e_phentsize = struct.unpack_from("<H", data, 0x2a)[0]
    e_phnum = struct.unpack_from("<H", data, 0x2c)[0]
    segs = []
    for i in range(e_phnum):
        base = e_phoff + i * e_phentsize
        if base + 32 > len(data):
            break
        p_type, p_offset, p_vaddr, _pa, p_filesz = struct.unpack_from(
            "<IIIII", data, base)
        if p_type == 1:                          # PT_LOAD
            segs.append((p_offset, p_vaddr, p_filesz))
    return segs


class AdjustmentTable:
    """Decode (and patch) the adjustment-default table of a game ELF held in
    memory as ``bytes``.  Raises :class:`ValueError` if the table can't be
    located (an unrecognised build — the caller falls back to no editor).

    PAD-1321: *wide_ok* reads a Spike 3 (64-bit) program too; without it one is
    refused as before, so a caller built for Spike 2's program never meets one.
    ``wide`` says which it is, ``ptr`` the pointer size, ``fields`` the
    descriptor's field offsets."""

    def __init__(self, elf_bytes, wide_ok=False):
        self.data = bytes(elf_bytes)
        self.wide = bool(wide_ok and is_wide(self.data))
        self.ptr = 8 if self.wide else 4
        self.fields = WIDE_FIELDS if self.wide else NARROW_FIELDS
        self._loads = _load_segments(self.data, wide_ok)
        if not self._loads:
            raise ValueError("not a little-endian 32-bit ELF")
        self.names = self._find_names()
        (self.table_va, self.count, self.elem, self.node,
         self.record_va) = self._find_section()
        self.by_name = {n: i for i, n in enumerate(self.names) if n}

    # --- address mapping ---
    def _off(self, va):
        for po, pv, fsz in self._loads:
            if pv <= va < pv + fsz:
                return po + (va - pv)
        return None

    def _va(self, off):
        for po, pv, fsz in self._loads:
            if po <= off < po + fsz:
                return pv + (off - po)
        return None

    def _cstr(self, va, n=90):
        o = self._off(va)
        if o is None:
            return None
        e = self.data.find(b"\x00", o, o + n)
        if e < 0:
            return None
        try:
            s = self.data[o:e].decode("latin1")
        except Exception:
            return None
        return s if s.isprintable() else None

    def word(self, off):
        """The pointer-sized word at file offset *off*."""
        return struct.unpack_from("<Q" if self.wide else "<I", self.data, off)[0]

    def field_off(self, idx, field):
        """File offset of *field* (a :data:`WIDE_FIELDS` key) of descriptor *idx*."""
        return self._off(self.table_va + idx * self.elem) + self.fields[field]

    # --- discovery ---
    def _words(self, po, fsz):
        """``(base_offset, memoryview of u32)`` over a PT_LOAD's aligned words.

        The name hunt has to look at every word of every loadable segment, and
        the biggest game ELFs are ~190 MB (Rush) — a per-word
        ``struct.unpack_from`` there costs seconds, a cast memoryview about a
        fifth of that.
        """
        p, code = (8, "Q") if self.wide else (4, "I")
        base = (po + p - 1) & ~(p - 1)
        n = (po + fsz - base) // p
        if n <= 0:
            return base, memoryview(b"").cast(code)
        return base, memoryview(self.data)[base:base + n * p].cast(code)

    def _find_names(self):
        ad_va = {}
        for m in _AD_RE.finditer(self.data):
            va = self._va(m.start())
            if va is not None:
                ad_va[va] = self.data[m.start():m.end() - 1].decode("latin1")
        va_set = set(ad_va)
        best = self._longest_name_run(va_set)
        if not best:
            raise ValueError("no AD_ name array found")
        # Walk contiguously from the run base so any non-AD slot is still
        # counted (keeps the id index aligned with the descriptor array).
        names, va = [], best[0]
        while True:
            w = self.word(self._off(va))
            if w in va_set:
                names.append(ad_va[w])
            else:
                s = self._cstr(w) if w else None
                if names and (not s or not s.startswith("AD_")):
                    break
                names.append(s or "")
            va += self.ptr
            if len(names) > 6000:
                break
        return names

    def _longest_name_run(self, va_set):
        """The VAs of the longest run of consecutive words that all point at
        an ``AD_`` name (*va_set*) - the first such run when two tie.

        numpy over the words rather than a Python loop: 1.5 s on Rush's
        190 MB program, part of what Card details took (PAD-626).  A Python
        without numpy (a PAD-Runtime image cut before it carried
        python3-numpy, PAD-1869) takes the same answer from a plain loop."""
        try:
            import numpy as np
        except ImportError:
            return self._longest_name_run_pure(va_set)
        dt = np.uint64 if self.wide else np.uint32
        names = np.array(sorted(va_set), dtype=dt)
        best = []
        for po, pv, fsz in self._loads:
            base, words = self._words(po, fsz)
            if not len(words) or not len(names):
                continue
            w = np.frombuffer(words, dtype=dt)
            # the names sit together in the string pool: most words are out
            # of their range, and only the rest are looked up
            j = np.flatnonzero((w >= names[0]) & (w <= names[-1]))
            pos = np.searchsorted(names, w[j])
            pos[pos >= len(names)] = 0
            j = j[names[pos] == w[j]]
            if not len(j):
                continue
            v = pv + (base - po) + self.ptr * j
            cuts = np.flatnonzero(np.diff(v) != self.ptr) + 1
            starts = np.concatenate(([0], cuts))
            ends = np.concatenate((cuts, [len(v)]))
            k = int(np.argmax(ends - starts))          # the first longest
            if ends[k] - starts[k] > len(best):
                best = v[starts[k]:ends[k]].tolist()
        return best

    def _longest_name_run_pure(self, va_set):
        """_longest_name_run without numpy: the same run, word by word."""
        if not va_set:
            return []
        lo, hi = min(va_set), max(va_set)
        best_va, best_n = 0, 0
        for po, pv, fsz in self._loads:
            base, words = self._words(po, fsz)
            at = pv + (base - po)
            run_start, run_n, last = 0, 0, -2
            for j, w in enumerate(words):
                if lo <= w <= hi and w in va_set:
                    if j != last + 1:
                        run_start, run_n = j, 0
                    run_n += 1
                    last = j
                    if run_n > best_n:                 # only a strictly longer run takes over
                        best_va, best_n = at + self.ptr * run_start, run_n
        return [best_va + self.ptr * i for i in range(best_n)]

    def _find_section(self):
        if self.wide:
            return self._find_section_wide()
        target = len(self.names)
        # The count word is looked for with bytes.find, not a word-by-word
        # walk: the walk was most of the second Card details took (PAD-626).
        pat = struct.pack("<I", target)
        for po, pv, fsz in self._loads:
            # record spans i..i+20 (node @ +16), i = po, po+4, ... <=
            # po+fsz-20, so its count word sits in [po+8, po+fsz-8)
            stop = po + fsz - 8
            p = self.data.find(pat, po + 8, stop)
            while p >= 0:
                i = p - 8
                p = self.data.find(pat, p + 1, stop)
                if (i - po) % 4:
                    continue
                elem = struct.unpack_from("<I", self.data, i + 12)[0]
                if 24 <= elem <= 96 and elem % 4 == 0:
                    table = struct.unpack_from("<I", self.data, i + 4)[0]
                    node = struct.unpack_from("<I", self.data, i + 16)[0]
                    node_s = self._cstr(node, 16)
                    if self._off(table) is not None and node_s:
                        # The record's own VA matters too: the firmware passes
                        # ``record + 4`` (table/count/elem) to the accessor the
                        # operator menu walks, which is how
                        # :mod:`.menu_visibility` finds the menu's pages.
                        return table, target, elem, node_s, self._va(i)
        raise ValueError("adjustment section record not found")

    def _find_section_wide(self):
        """The 64-bit record: ``{live, table, count, elem, 0, node}`` in 8-byte words (Star Wars
        ELG 1.10's at 0x6a0008: table 0x6b4510, 195, 64, 0, "SYS")."""
        target = len(self.names)
        pat = struct.pack("<Q", target)
        for po, pv, fsz in self._loads:
            stop = po + fsz - 24
            p = self.data.find(pat, po + 16, stop)
            while p >= 0:
                i = p - 16
                p = self.data.find(pat, p + 1, stop)
                if (i - po) % 8:
                    continue
                table, _n, elem, _z, node = struct.unpack_from("<5Q", self.data, i + 8)
                if 32 <= elem <= 128 and elem % 8 == 0 and self._off(table) is not None:
                    node_s = self._cstr(node, 16)
                    if node_s:
                        return table, target, elem, node_s, self._va(i)
        raise ValueError("adjustment section record not found")

    # --- read ---
    def _s32(self, off):
        return struct.unpack_from("<i", self.data, off)[0]

    def entry(self, idx):
        o = self._off(self.table_va + idx * self.elem)
        f = self.fields
        return {"id": idx, "name": self.names[idx],
                "default": self._s32(o + f["default"]),
                "min": self._s32(o + f["min"]),
                "max": self._s32(o + f["max"]),
                "step": self._s32(o + f["step"])}

    def get(self, name):
        return self.entry(self.by_name[name])

    def default_file_offset(self, name):
        idx = self.by_name[name]
        return self._off(self.table_va + idx * self.elem + self.fields["default"])

    def sane(self):
        """True iff default in [min,max] for a strong majority of entries — a
        sanity gate before trusting an unfamiliar build for a write."""
        ok = 0
        for i in range(self.count):
            e = self.entry(i)
            if e["min"] <= e["default"] <= e["max"] and e["min"] <= e["max"]:
                ok += 1
        return ok >= int(self.count * 0.95)

    # --- patch ---
    def patched_bytes(self, overrides, ranges=None):
        """Return a copy of the ELF with each ``{name: value}`` default set,
        validated against that adjustment's own min/max.  Raises ValueError on
        an unknown name or out-of-range value.

        *ranges* is ``{name: (min, max)}`` (PAD-750): the lowest and highest
        value the machine's menu lets an operator pick, written into the
        same descriptor as the default (two more 4-byte fields, so still
        size-neutral).  A default is checked against the range it will have.
        """
        buf = bytearray(self.data)
        ranges = ranges or {}
        for name, (lo, hi) in ranges.items():
            if name not in self.by_name:
                raise ValueError("unknown adjustment %r" % name)
            lo, hi = int(lo), int(hi)
            if not (INT32_MIN <= lo <= hi <= INT32_MAX):
                raise ValueError("%s range [%d, %d] is not a range"
                                 % (name, lo, hi))
            base = self.default_file_offset(name) - self.fields["default"]
            struct.pack_into("<i", buf, base + self.fields["min"], lo)
            struct.pack_into("<i", buf, base + self.fields["max"], hi)
        for name, value in overrides.items():
            if name not in self.by_name:
                raise ValueError("unknown adjustment %r" % name)
            e = self.get(name)
            lo, hi = ranges.get(name, (e["min"], e["max"]))
            value = int(value)
            if not (lo <= value <= hi):
                raise ValueError("%s = %d out of range [%d, %d]"
                                 % (name, value, lo, hi))
            struct.pack_into("<i", buf, self.default_file_offset(name), value)
        return bytes(buf)


# ---------------------------------------------------------------------------
# Changed ranges (PAD-750).  The menu's lowest and highest value for a setting
# sit in its descriptor beside the default, so a card can carry a wider (or
# narrower) range than Stern shipped: the machine's own menu then steps through
# it.  Staged as ``{AD_name: [min, max]}`` in internal units, in the project's
# ``setting_ranges`` (and a preset's ``__ranges__``).
# ---------------------------------------------------------------------------
INT32_MIN, INT32_MAX = -2 ** 31, 2 ** 31 - 1
PRESET_RANGES_KEY = "__ranges__"


def clean_ranges(raw):
    """``{name: (min, max)}`` of whole numbers out of a staged record, or
    ``{}``.  Anything that is not a two-number range, low to high, inside a
    32-bit field, is dropped rather than trusted."""
    out = {}
    if not isinstance(raw, dict):
        return out
    for name, pair in raw.items():
        try:
            lo, hi = (int(pair[0]), int(pair[1]))
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        # a Spike 1 caller keys by adjustment id
        if (isinstance(name, (str, int)) and not isinstance(name, bool)
                and INT32_MIN <= lo <= hi <= INT32_MAX):
            out[name] = (lo, hi)
    return out


def range_editable(name, e):
    """Can *name*'s range be changed?  Not an on/off setting (a third value
    means nothing to it), not one the app shows as named choices (the game
    only has the names it was written with), and not the master volume (the
    firmware refuses anything over 63 whatever the range says)."""
    if e["min"] == 0 and e["max"] == 1:
        return False
    if _ENUM_LABELS.get(name):
        return False
    return name != MASTER_VOLUME


def resolve_overrides(entry_of, vals, ranges=None):
    """What a Build writes: ``(overrides, ranges)`` for the image whose
    adjustment ``name -> entry`` lookup is *entry_of* (None for a setting the
    image doesn't carry, which is skipped).

    Each staged value is pulled into the range it will have (the changed one
    if there is one); a changed range that leaves out the image's own default
    takes the nearest end of it as the new default, so the menu never starts
    outside what it offers.  A range back at the image's own is dropped."""
    ranges = clean_ranges(ranges or {})
    out_r = {}
    for name, (lo, hi) in ranges.items():
        e = entry_of(name)
        if e is None or not range_editable(name, e):
            continue
        if (lo, hi) != (e["min"], e["max"]):
            out_r[name] = (lo, hi)
    out_v = {}
    for name, v in (vals or {}).items():
        e = entry_of(name)
        if e is None:
            continue
        try:
            v = int(v)
        except (TypeError, ValueError):
            continue
        lo, hi = out_r.get(name, (e["min"], e["max"]))
        out_v[name] = max(lo, min(hi, v))
    for name, (lo, hi) in out_r.items():
        if name not in out_v:
            d = entry_of(name)["default"]
            if not lo <= d <= hi:
                out_v[name] = max(lo, min(hi, d))
    return out_v, out_r


# ---------------------------------------------------------------------------
# Curated display set: the operator settings a modder actually wants to preset
# on a fresh image, shown in the SAME units/labels the machine's menu uses.
# Only settings whose on-machine display we've verified are listed — the
# index-based enums whose option labels aren't RE'd yet (Game Pricing's 73
# schemes, the External Volume Knob options) are deliberately left out rather
# than shown as raw numbers.  ``kind`` drives the editor widget:
#   "toggle" (on/off), "number" (spinbox, in display units), "enum" (dropdown).
# ---------------------------------------------------------------------------
# (name, label, kind, help, scale, group) — scale is the internal-per-display
# factor (internal = display * scale); 1 for everything except the master
# volume.  ``group`` heads the block the row is drawn under, and the list is
# kept in group order: a tester read one flat column and asked "is there any
# particular logic to the order of the fields?", which there was, but nothing
# on screen said so.
GROUP_GAME = "Game"
GROUP_SOUND = "Sound"
GROUP_LIGHTING = "Lighting"
GROUP_INSIDER = "Insider Connected"
GROUP_HIGH_SCORES = "High scores"

CURATED = [
    ("AD_FREE_PLAY", "Free Play", "toggle",
     "Boot the game in free play (no credits needed).", 1, GROUP_GAME),
    ("AD_LANGUAGE", "Language", "enum",
     "Default menu / game language.", 1, GROUP_GAME),
    ("AD_REPLAY_PERCENTAGE", "Replay Percentage", "number",
     "Target percentage of games that earn a replay.", 1, GROUP_GAME),
    ("AD_CREDIT_LIMIT", "Credit Limit", "number",
     "Maximum credits the machine will bank.", 1, GROUP_GAME),
    ("AD_MAX_PLAYERS_PER_GAME", "Max Players Per Game", "number", "", 1,
     GROUP_GAME),
    ("AD_BALLS_PER_GAME", "Balls Per Game", "number", "", 1, GROUP_GAME),
    ("AD_FREE_GAME_LIMIT", "Free Game Limit", "number", "", 1, GROUP_GAME),
    ("AD_BALL_SAVE_TIME", "Ball Save Time", "number", "", 1, GROUP_GAME),
    ("AD_TILT_WARNINGS", "Tilt Warnings", "number", "", 1, GROUP_GAME),
    ("AD_SOUND_MASTER_VOLUME_SETTING", "Master Volume", "number",
     "The volume the machine comes up at on a fresh card or after a factory "
     "reset, in the firmware's own units (0-63 — the machine ignores "
     "anything higher, which is why Stern's own 64 never applies and the "
     "game falls back to a built-in number of its own). A machine that has "
     "already been set up keeps the volume it has: Stern stores the operator "
     "settings on the board, not on the card.", 1,
     GROUP_SOUND),
    # The two attenuation trims a tester asked for (batch 23).  They sit in
    # the game's own adjustments rather than the standard/general ones, and
    # unlike most settings they are SIGNED — -60..+60 around 0, so a negative
    # value is the thing you actually want when call-outs are too loud.  There
    # is no game-SFX sibling on Led Zeppelin 1.22; only these two exist, so
    # only these two are offered (the Defaults tab's all-settings list is the
    # place to check a title that might carry more).
    ("AD_MUSIC_ATTENUATION", "Music Attenuation", "number",
     "Trim applied to music, in the firmware's own units — negative makes "
     "music quieter relative to everything else, 0 leaves it alone.", 1,
     GROUP_SOUND),
    ("AD_SPEECH_ATTENUATION", "Speech Attenuation", "number",
     "Trim applied to speech / call-outs — negative makes them quieter "
     "relative to music and effects, 0 leaves them alone.", 1, GROUP_SOUND),
    ("AD_KNOCKER_VOLUME", "Knocker Volume", "number",
     "How loud the knocker fires.", 1, GROUP_SOUND),
    # Brightness family (feedback batch 21 — he wants the in-game backbox
    # default).  All are plain 0/25-100 ranges, i.e. the percentage the
    # operator menu shows; display verification on hardware still pending,
    # same caveat class as the master volume.
    ("AD_BACKBOX_BRIGHTNESS", "Backbox Brightness", "number",
     "Backbox brightness outside a game (attract / menus), as a "
     "percentage.", 1, GROUP_LIGHTING),
    ("AD_GAME_BACKBOX_BRIGHTNESS", "Backbox Brightness In Game", "number",
     "Backbox brightness while a game is being played, as a percentage — "
     "lower it to keep the backbox from washing out the playfield.", 1,
     GROUP_LIGHTING),
    ("AD_CABINET_BRIGHTNESS", "Cabinet Brightness", "number",
     "Cabinet lighting brightness, as a percentage.", 1, GROUP_LIGHTING),
    ("AD_GI_BRIGHTNESS", "GI Brightness", "number",
     "General-illumination brightness, as a percentage.", 1, GROUP_LIGHTING),
    ("AD_LED_BRIGHTNESS", "LED Brightness", "number",
     "Playfield LED brightness, as a percentage.", 1, GROUP_LIGHTING),
    ("AD_FLASHER_BRIGHTNESS", "Flasher Brightness", "number",
     "Flasher brightness, as a percentage.", 1, GROUP_LIGHTING),
    # Insider Connected (feedback batch 23).  Note there is NO master
    # on/off adjustment: whether the machine talks to Insider Connected at
    # all is decided by its registration and its dongle, not by a setting the
    # card carries.  What IS card-settable is how it behaves once connected,
    # which is what these are.  The MESSAGE OF THE DAY setting only decides
    # whether the message is DISPLAYED — the text is served to the machine,
    # not stored on the card, so there is nothing here to type it into.
    ("AD_INSIDER_CONNECTED_MESSAGE_OF_DAY", "Display Message Of The Day",
     "toggle",
     "Show the Insider Connected message of the day in attract mode. The "
     "text itself comes from Insider Connected, not from the card.", 1,
     GROUP_INSIDER),
    ("AD_HOW_TO_CONNECT_MESSAGE", "Show How To Connect Message", "toggle",
     "Show the \"how to connect\" prompt in attract mode.", 1, GROUP_INSIDER),
    ("AD_INSIDER_CONNECTED_HOME_TEAM_ACTIVE_MODE", "Enable Home Team",
     "number", "Home Team mode.", 1, GROUP_INSIDER),
    ("AD_INSIDER_CONNECTED_HOME_TEAM_PRELOAD_FIRST_USER",
     "Home Team Menu Logs In User #1", "toggle", "", 1, GROUP_INSIDER),
    ("AD_INSIDER_CONNECTED_HOME_TEAM_GUEST_RETENTION",
     "Home Team Guest Retention", "number", "", 1, GROUP_INSIDER),
    ("AD_NET_LOGIN_TIMER", "Insider Login Timer", "number",
     "Seconds the login prompt stays up.", 1, GROUP_INSIDER),
    ("AD_NET_PLAY_AGAIN_TIMER", "Insider Play Again Timer", "number",
     "Seconds the play-again prompt stays up.", 1, GROUP_INSIDER),
    # The wording is NOT on the card.  This setting only decides whether the
    # message is shown; the text is typed on the machine (Utilities -> custom
    # message), exactly as the firmware's own help for it says, and lives in
    # the board's memory with the rest of the operator settings.  The Replace
    # Text tab does carry a matching string, but it is the PROMPT on that
    # data-entry screen ("Enter a custom message to be displayed in the game's
    # attract mode.") -- a tester edited it, quite reasonably, and found his
    # machine's message still blank.
    ("AD_CUSTOM_MESSAGE", "Custom Message", "toggle",
     "Show the game's custom attract message. The wording is typed on the "
     "machine itself, under Utilities — it is kept on the board, so there is "
     "nothing on the card to set it from. (The similar-looking line on the "
     "Replace Text tab is the on-screen prompt for that data-entry screen, "
     "not the message.)", 1, GROUP_INSIDER),
    # High-score defaults (feedback batch 22).  These are the scores the
    # machine seeds its high-score table with on a fresh flash / factory
    # reset.  The initials and player names that go with them live in their
    # own table in the same ELF and are edited in the High Scores block the
    # GUI builds out of these rows (see plugins.stern.high_scores).
    ("AD_ALLOW_HIGH_SCORES", "Allow High Scores", "toggle",
     "Whether the game records high scores at all.", 1, GROUP_HIGH_SCORES),
    ("AD_HSTD_RESET_COUNT", "Reset High Scores After", "number",
     "Number of games after which the high-score table resets itself "
     "(0 = never).", 1, GROUP_HIGH_SCORES),
    ("AD_GRAND_CHAMPION_SCORE", "Grand Champion Score", "number",
     "Default Grand Champion score on a fresh flash / factory reset.", 1,
     GROUP_HIGH_SCORES),
    ("AD_HIGH_SCORE_1_SCORE", "High Score 1", "number",
     "Default first-place score on a fresh flash / factory reset.", 1,
     GROUP_HIGH_SCORES),
    ("AD_HIGH_SCORE_2_SCORE", "High Score 2", "number",
     "Default second-place score on a fresh flash / factory reset.", 1,
     GROUP_HIGH_SCORES),
    ("AD_HIGH_SCORE_3_SCORE", "High Score 3", "number",
     "Default third-place score on a fresh flash / factory reset.", 1,
     GROUP_HIGH_SCORES),
    ("AD_HIGH_SCORE_4_SCORE", "High Score 4", "number",
     "Default fourth-place score on a fresh flash / factory reset.", 1,
     GROUP_HIGH_SCORES),
]

# Per-mode champion thresholds are title-specific — Led Zeppelin ships ~30 of
# them, an older title none — so they can't be listed in CURATED by name.  They
# are picked up generically instead, and the label is derived from the name.
# The naming shapes come from the same 34-card census as
# :data:`_SLOT_SUFFIX_RE` below, minus the multi-place high-score TABLES
# (AD_..._HIGH_SCORE_n_SCORE, AD_..._HSTD_n): those are the co-op / 2-team /
# home-team boards, whose four-plus places would swamp the editor and whose
# main slots are already curated by name.  The _AWARD / _AWARDS siblings are
# award counts, not scores, so they never match.
_CHAMPION_SUFFIX_RE = re.compile(
    r"_(?:CHAMPION_SCORE|CHAMP_SCORE|CHAMPION|CHAMP)$")

# Words that must not be title-cased when a label is derived from an AD_ name.
_ACRONYMS = {"GI", "LED", "TOTC", "HSTD", "EM", "4P", "2P", "3P"}

# Words whose plain capitalisation reads wrong (the co-op / team boards).
_WORD_FIXES = {"COOP": "Co-op", "2TEAM": "2-Team", "3TEAM": "3-Team",
               "4TEAM": "4-Team", "2112": "2112"}


def _label_from_name(name):
    """Human label for an ``AD_*`` adjustment with no curated entry:
    ``AD_ELECTRIC_MAGIC_FRENZY_CHAMPION`` -> ``Electric Magic Frenzy
    Champion``.  Known acronyms keep their capitals."""
    words = name[3:].split("_") if name.startswith("AD_") else name.split("_")
    out = []
    for w in words:
        if not w:
            continue
        if w in _WORD_FIXES:
            out.append(_WORD_FIXES[w])
        elif w in _ACRONYMS:
            out.append(w)
        else:
            out.append(w.capitalize())
    return " ".join(out)


def champion_rows(table):
    """``(name, label, kind, help, scale, group)`` tuples for every per-mode
    champion threshold this build carries, in adjustment-id order (which is
    the order the game's own menu lists them in).  Empty for titles without
    them.

    Names already listed in :data:`CURATED` are skipped so the Grand Champion
    doesn't appear twice."""
    curated = {c[0] for c in CURATED}
    rows = []
    for name, _idx in sorted(table.by_name.items(), key=lambda kv: kv[1]):
        if name in curated or name in _NOT_SLOTS:
            continue
        if name.endswith(("_AWARD", "_AWARDS")):
            continue                    # what you win, not a score to beat
        if not _CHAMPION_SUFFIX_RE.search(name):
            continue
        rows.append((name, _label_from_name(name), "number",
                     "Default champion score for this mode on a fresh flash "
                     "/ factory reset.", 1, GROUP_HIGH_SCORES))
    return rows


#: Curated names that hold one of the high-score board's own values, so the
#: GUI can draw them in its High Scores block instead of the settings grid.
_CURATED_SCORE_NAMES = frozenset((
    "AD_GRAND_CHAMPION_SCORE", "AD_HIGH_SCORE_1_SCORE",
    "AD_HIGH_SCORE_2_SCORE", "AD_HIGH_SCORE_3_SCORE",
    "AD_HIGH_SCORE_4_SCORE"))


def is_score_adjustment(name):
    """True when *name* holds a score on the machine's high-score board.

    The GUI keeps every one of these together under High Scores.  Matching by
    NAME rather than by "did we find its initials/player-name record?" is the
    point: Led Zeppelin's BLACK DOG CHAMPION has no such record, so it used to
    be the one champion left stranded up in the settings grid between Allow
    High Scores and Reset High Scores After (a tester's red circle)."""
    if name in _CURATED_SCORE_NAMES:
        return True
    if name in _NOT_SLOTS or name.endswith(("_AWARD", "_AWARDS")):
        return False
    return bool(_CHAMPION_SUFFIX_RE.search(name))


# Every score the machine's high-score board records — the four high scores,
# the Grand Champion, and each mode/challenge champion — is one adjustment in
# this same table, but Stern renamed the family several times over the Spike 2
# years.  A census of all 34 vendor cards on hand turned up six shapes:
#
#   AD_HIGH_SCORE_1_SCORE      four-place table (and its COOP_/2TEAM_/
#                              IMPOSSIBLE_/HOME_TEAM_/2P_COOP_… variants)
#   AD_GRAND_CHAMPION_SCORE    ..._CHAMPION_SCORE, incl. the co-op boards
#   AD_KASHMIR_CHAMPION        Led Zeppelin, Venom, Godzilla, TMNT, X-Men …
#   AD_SKILL_SHOT_CHAMP        James Bond 60th
#   AD_LOOP_CHAMPION_SCORE     Sword of Rage
#   AD_TOTC_CHALLENGE_TIME_HSTD_1   timed challenge boards (LZ, Rush,
#                              Jurassic Park, Avengers, Godzilla)
#
# plus a handful of one-off names (Iron Maiden's AD_SPINNER_MASTER,
# AD_FOI_COMBO_KING, …) that are recognised instead by having their own
# _AWARD/_AWARDS companion, which only a recorded champion carries.
_SLOT_SUFFIX_RE = re.compile(
    r"_(?:HIGH_SCORE_\d+_SCORE|CHAMPION_SCORE|CHAMP_SCORE"
    r"|CHAMPION|CHAMP|HSTD_\d+)$")

# "What do you win for beating one" settings, shared by every slot on the
# titles that have them — they read like slots but record nothing.
_NOT_SLOTS = frozenset(("AD_HSTD_CHAMPION", "AD_GAME_FEATURE_CHAMPION",
                        "AD_FEATURE_HSTD_TABLES"))


def high_score_names(names):
    """The adjustment names that are recorded high-score slots, in id order.

    Counting these answers "how many high scores does this game keep?" without
    an Extract (a tester).  Note this is deliberately broader than
    :func:`champion_rows`, which only offers the plain ``_CHAMPION`` scores for
    editing: here a co-op board or a timed-challenge board counts too.
    """
    known = {n for n in names if n}
    out = []
    for name in names:
        if not name or name.endswith(("_AWARD", "_AWARDS")):
            continue
        if name in _NOT_SLOTS:
            continue
        if (_SLOT_SUFFIX_RE.search(name)
                or name + "_AWARD" in known or name + "_AWARDS" in known):
            out.append(name)
    return out


# Per-setting enum labels (index -> text).  Only for enums whose option list is
# known; others stay out of CURATED.
_ENUM_LABELS = {"AD_LANGUAGE": LANGUAGE_LABELS}


def _labels_for(name, e):
    """``{value: label}`` for an enum setting, or ``None``.  A min0/max1 field
    is Off/On; a known enum uses its label list; anything else is None."""
    if e["min"] == 0 and e["max"] == 1:
        return {0: ONOFF_LABELS[0], 1: ONOFF_LABELS[1]}
    labels = _ENUM_LABELS.get(name)
    if labels and e["max"] < len(labels):
        return {i: labels[i] for i in range(e["min"], e["max"] + 1)}
    return None


def _is_caption(text):
    """True for a string that could really be an operator-menu caption.

    ``_cstr`` decodes latin-1 and ``str.isprintable`` happily accepts the
    high-byte soup that reading a pointer as text produces (``'Ø'`` and friends
    are printable), so a caption has to be plain ASCII with something
    alphanumeric in it before it can be trusted.
    """
    t = (text or "").strip()
    if len(t) < 2 or not all(32 <= ord(c) < 127 for c in t):
        return False
    return any(c.isalnum() for c in t)


def _caption_at(table, idx):
    """``(direct, indirect)`` caption candidates for one descriptor."""
    off = table._off(table.table_va + idx * table.elem)
    label = getattr(table, "fields", NARROW_FIELDS)["label"]
    ptr = getattr(table, "ptr", 4)
    if off is None or label + ptr > table.elem:
        return None, None
    va = struct.unpack_from("<Q" if ptr == 8 else "<I", table.data, off + label)[0]
    if not va:
        return None, None
    direct = table._cstr(va, 64)
    indirect = None
    inner = table._off(va)
    if inner is not None and inner + ptr <= len(table.data):
        first = struct.unpack_from("<Q" if ptr == 8 else "<I", table.data, inner)[0]
        if first:
            indirect = table._cstr(first, 64)
    return direct, indirect


def _caption_mode(table):
    """Whether ``+0x18`` holds the caption or a pointer to a caption struct.

    The 44-byte descriptor generation stores the caption pointer inline; the
    32-byte one stores a pointer to a five-language caption struct whose first
    entry is the English caption.  Deciding per entry is unsafe — the four
    pointer bytes of the struct sometimes decode as a plausible little string
    ("8VU") — so the whole table votes once and every row follows the winner.
    """
    mode = getattr(table, "_caption_mode_cache", None)
    if mode:
        return mode
    direct = indirect = 0
    step = max(1, table.count // 40)
    for idx in range(1, table.count, step):
        d, i = _caption_at(table, idx)
        direct += _is_caption(d)
        indirect += _is_caption(i)
    mode = "indirect" if indirect > direct else "direct"
    table._caption_mode_cache = mode
    return mode


def menu_label(table, idx):
    """The caption the operator menu prints for adjustment *idx*.

    Falls back to a label derived from the ``AD_`` name when the build stores
    the caption somewhere this doesn't recognise."""
    d, i = _caption_at(table, idx)
    order = (i, d) if _caption_mode(table) == "indirect" else (d, i)
    for cand in order:
        if _is_caption(cand):
            return cand.strip()
    return _label_from_name(table.names[idx] or "")


def all_rows(table, statuses=None):
    """One display row per adjustment in the build, in the menu's own order.

    Read-only companion to :func:`curated_rows` — every setting the firmware
    carries, with the caption the machine itself would print and (when
    :mod:`.menu_visibility` could read the menu) whether the machine can reach
    it at all.  ``status`` is ``""`` for a normal Adjustments-menu setting,
    ``"service"`` for one edited on another service screen, ``"debug"`` for one
    no menu reaches, and ``None`` when the menu couldn't be read.
    """
    rows = []
    for i in range(1, table.count):
        name = table.names[i]
        if not name or not name.startswith("AD_"):
            continue
        e = table.entry(i)
        rows.append({
            "id": i, "name": name, "label": menu_label(table, i),
            "default": e["default"], "min": e["min"], "max": e["max"],
            "step": e["step"] or 1,
            "labels": _labels_for(name, e),
            "status": statuses.get(i) if statuses else None,
        })
    return rows


def curated_rows(table, statuses=None, master_volume=None):
    """One row per curated setting this build exposes, in DISPLAY units.

    Each row: ``{name, label, kind, help, default, min, max, step, scale,
    labels, group, status}`` where default/min/max/step are what the operator
    menu shows (internal value // scale), ``scale`` is the internal-per-display
    factor (so internal = display * scale), ``step`` is the adjustment's own
    increment (high scores step by a million, not by one), and ``labels``
    maps a display value to its text for enums (else None).  A scale that
    doesn't divide the internal range evenly is ignored (shown as stored) so
    a build that doesn't match the assumption can't produce nonsense.

    ``group`` is the heading the row belongs under.  ``status`` is what
    :mod:`.menu_visibility` says about reaching it on the machine — ``""`` in
    the Adjustments menu, ``"service"`` edited on some other service screen,
    ``"debug"`` never shown, ``None`` when the caller didn't pass *statuses*
    or this build's menu couldn't be read.  Pass ``statuses(table)`` to get
    it; it is advisory only and never changes which rows are offered.

    *master_volume* is this build's built-in master volume from
    :func:`.factory_volume.find` — pass it and the Master Volume row reports
    THAT as the card's value, capped at the 63 the firmware accepts, because
    it, not the compiled default, is the volume the machine starts at.
    Without it the row falls back to the compiled default, which every card
    ships as an inert 64.

    The curated list comes first, then this build's per-mode champion
    thresholds (title-specific, matched generically — see
    :func:`champion_rows`)."""
    rows = []
    for name, label, kind, help_, scale, group in (
            list(CURATED) + champion_rows(table)):
        if name not in table.by_name:
            continue
        e = table.get(name)
        if scale != 1 and (e["max"] % scale or e["min"] % scale):
            scale = 1
        labels = _labels_for(name, e)
        k = "toggle" if (e["min"] == 0 and e["max"] == 1) else \
            ("enum" if labels else kind)
        default, hi = e["default"] // scale, e["max"] // scale
        if name == MASTER_VOLUME and master_volume is not None:
            default, hi = int(master_volume["value"]), MAX_MASTER_VOLUME
        rows.append({
            "name": name, "label": label, "kind": k, "help": help_,
            "scale": scale, "labels": labels, "group": group,
            "status": (statuses or {}).get(table.by_name[name]),
            "default": default,
            "min": e["min"] // scale,
            "max": hi,
            # A step of 0 (or one that the scale doesn't divide) would make a
            # spinbox useless — fall back to 1.
            "step": max(1, e["step"] // scale) if e["step"] else 1,
        })
    return rows
