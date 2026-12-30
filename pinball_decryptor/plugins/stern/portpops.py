"""Port lines for a build's pop bumpers, read from the game's own code (PAD-2682, Spike 3: PAD-2687; MODE_SDK.md "The pop
bumpers").

The node board fires a pop bumper from its switch by itself, under a rule the game sends it once: how hard (always
full) and how long the pulse is. The framework keeps the rules in tables - the general ones, the slings', the pops' -
and has a pair of functions for each:

    get(i, *power, *ms)     push {r3-r5, lr} ; ... bl <record i> ; ... ldrb [r0, #0xb] ; ldrh [r0, #0xc]
    set(i, power, ms)       stores both, marks the record changed ; the coil service sends the rule again

The slings' pair is the same code 0x38c further on (a few builds have it in another shape), so the pops' is told by
the record function's table: ``ldr r0, [r3, #4]`` the pops', ``#8`` the slings'. The operator's own POP BUMPER POWER
setting goes through the same ``set`` (Godzilla Pro 1.16 0x551c0): the pulse's time in ms, the power as it is.

  site  pop_get, pop_set   the pops' pair
  value pop_rows           how many rows the pops' table has (0: this game has no pop bumpers, and no other line)
  text  pop_bumpers        ``0x2=Left pop bumper, 0x4=Right pop bumper``: which rows (bit i = row i) each pop is, by the
                           name of its switch. Two switches on one coil (Jurassic Park The Pin) are one entry: they
                           share the coil's rule. A sling in the table (Star Wars) is left out.

A Spike 3 program is the same framework in 64-bit code (:func:`find_a64`): the pair takes the same arguments, and the
pops' is told from the slings' and the general one by the number of its range error (78, "Pop bumper number out of
range"). The rows are 12 bytes, or 10 on Star Wars ELG as on most Spike 2 builds. All 11 programs read are of this shape.

Read-only (bytes in, lines out).
"""
import re
import struct

from ...core.lazy_import import lazy_module

np = lazy_module("numpy")          # loaded on first use: the Modes tab imports this file at startup (PAD-797)

GET, SET, ROWS, NAMES = "pop_get", "pop_set", "pop_rows", "pop_bumpers"

#: the pair's code, branches masked (:func:`_masked`): the same words on every Spike 2 build read (53)
_GET = (0xE92D4038, 0xE1A05001, 0xE1A04002, 0xEB000000, 0xE3500000, 0x08BD8038, 0xE3550000, 0x15D0300B, 0x15C53000,
        0xE3540000, 0x11D030BC, 0x11C430B0, 0xE8BD8038)
_SET = (0xE92D4038, 0xE1A04001, 0xE1A05002, 0xEB000000, 0xE3500000, 0x08BD8038, 0xE5D0300B, 0xE1530004, 0x0A000000,
        0xE3A02001, 0xE3A03000, 0xE5C0400B, 0xE1C050BC, 0xE5C02001, 0xE5C03002, 0xE8BD8038, 0xE1D030BC, 0xE1530005,
        0x1A000000, 0xE8BD8038)
#: the same pair on Spike 3, as Star Wars 2025 Pro 0.98 has it, up to the range error's number (0x4e, the pops'); the
#: addresses, branches and the record's size are masked (:func:`_mask_a64`)
_GET64 = (0x72001C00, 0x54000280, 0xF00026E3, 0xF945FC63, 0xF9400063, 0xEB20007F, 0x540001E9, 0xB0002E83,
          0xF9432863, 0xB4000163, 0x52800244, 0x92800225, 0x9BA01484, 0x8B040063, 0xB4000061, 0x39402C60,
          0x39000020, 0xB4000062, 0x79401860, 0x79000040, 0xD65F03C0, 0x528009C0)
_SET64 = (0x72001C00, 0x12001C21, 0x12003C42, 0x540003A0, 0xF00026E3, 0xF945FC63, 0xF9400063, 0xEB20007F,
          0x54000309, 0xB0002E83, 0xF9432863, 0xB4000183, 0x52800244, 0x92800225, 0x9BA01484, 0x8B040060,
          0x39402C03, 0x6B01007F, 0x540000C0, 0x52800023, 0x39002C01, 0x79001802, 0x78001003, 0xD65F03C0,
          0x79401803, 0x6B02007F, 0x54FFFFA0, 0x52800023, 0x39002C01, 0x79001802, 0x78001003, 0x17FFFFF8,
          0x528009C0)
#: the start of the loop that builds the table's records from the rows: 12-byte rows (switch id, coil), and Star Wars
#: ELG's 10-byte ones (the switch's own device number at 6, the coil at 7)
_ROWS64_12 = (0xD00026F9, 0xF9426F39, 0xD2800021, 0x91001FF5, 0x2A0103FB, 0x91001BF6, 0xD503201F, 0xD37F1F7A,
              0x8B3B035A, 0xD37EF75A, 0x8B1A033C, 0x8B010C21, 0x79400783, 0xD37FF834, 0xD1004A94, 0x8B1402F8,
              0x91001702, 0x91001301, 0x2A0303E0, 0x79002303, 0x97FFE5B7, 0xAA1503E2, 0xAA1603E1, 0x787A6B20)
_ROWS64_10 = (0xF000169C, 0xF9466F9C, 0xD2800021, 0x91001FF5, 0x2A0103FA, 0x91001BF7, 0xD37E1F59, 0x8B3A0339,
              0xD37FFB39, 0x8B010821, 0x8B19039B, 0x39401F62, 0xD37EF436, 0xD10052D6, 0x8B160314, 0x2A0203E0,
              0x39004A82, 0x97FD34AD, 0x2A0003E3, 0x91001682, 0x39404A80, 0x91001281, 0x79002283, 0x94000B0B,
              0x39401B60, 0x97FD048D)
#: the most rows a table is believed to have (the real ones: 1 to 3)
MAX_ROWS = 15


def _masked(a):
    return np.where((a & np.uint32(0x0E000000)) == np.uint32(0x0A000000), a & np.uint32(0xFF000000), a)


def _find(m, words):
    at = np.nonzero(m[:max(0, len(m) - len(words))] == np.uint32(words[0]))[0]
    for k, w in enumerate(words[1:], 1):
        at = at[m[at + k] == np.uint32(w)]
    return at.tolist()


def _bl(a, i):
    off = int(a[i]) & 0xFFFFFF
    return i + 2 + (off - (1 << 24) if off & 0x800000 else off)


def _loads(words):
    """[(k, address)] every ``movw rX, #lo ; ... movt rX, #hi`` pair in *words*, in order."""
    out = []
    for k, w in enumerate(words):
        if (w & 0x0FF00000) != 0x03000000:
            continue
        for y in words[k + 1:k + 8]:
            if (y & 0x0FF00000) == 0x03400000 and (y & 0xF000) == (w & 0xF000):
                out.append((k, ((y >> 4) & 0xF000 | y & 0xFFF) << 16 | (w >> 4) & 0xF000 | w & 0xFFF))
                break
    return out


def _table(a, i):
    """(the count's address, which table: 1 the pops', 2 the slings') of the pair whose get starts at index *i*."""
    f = _bl(a, i + 3)
    if not 0 <= f < len(a) - 24:
        return 0, 0
    acc = [int(w) for w in a[f:f + 24]]
    slot = [w & 0xFFF for w in acc if (w & 0xFFFFF000) == 0xE5930000 and w & 0xFFF]
    pairs = _loads(acc)
    return (pairs[0][1], slot[0] // 4) if slot and pairs else (0, 0)


def _config(e, start, count_at):
    """(the rows' address, a row's size) of the pops' build data: the set-up loop's, after the pair."""
    for i in range(start, min(start + 0x1000, len(e.arr) - 48)):
        w = int(e.arr[i])
        if (w & 0x0FF00000) != 0x03000000 or ((w >> 4) & 0xF000 | w & 0xFFF) != count_at & 0xFFFF:
            continue
        words = [int(x) for x in e.arr[i:i + 24]]
        if not any((x & 0xFFF0FFFF) == 0xE3500001 for x in words[:6]):         # cmp count, #1
            continue
        # sub r0, count, #1 ; r0 = r0 * 20 (a 20-byte record, 10-byte rows) or * 18 (Metallica: 12-byte rows)
        size = 10 if 0xE0800100 in words else 12 if 0xE0800180 in words else 0
        got = [at for k, at in _loads(words) if k > 4 and abs(at - count_at) > 64]
        if size and got:
            return got[0], size
    return 0, 0


def _switch_names(e, numbers, size):
    """The switches' own names, by the number a row has for each: {number: NAME}."""
    from . import portswitch as PS
    sws = PS.switches(e)
    if size == 12:                                       # the switch's id
        return {s["id"]: s["name"] for s in sws}
    best = {}
    for tab in PS._device_tables(e):                     # the device record's own number, at +8
        got = {}
        for s in sws:
            n = e.word(tab + 48 * s["device"] + 8)
            d = PS._device(e, tab, s["device"])
            if n in numbers and d and d["name"] == s["name"]:
                got.setdefault(n, s["name"])
        if len(got) > len(best):
            best = got
    return best


def _entry_name(names):
    """One name for the pops of one coil: "Left pop bumper", "Top and bottom pop bumpers"."""
    from .portswitch import nice
    names = [re.sub(r"\bBOT\b", "BOTTOM", " ".join(n.upper().split())) for n in names]
    if len(names) == 1:
        return nice(names[0])
    order = ("TOP", "LEFT", "CENTER", "RIGHT", "BOTTOM")
    names.sort(key=lambda n: next((k for k, w in enumerate(order) if n.startswith(w)), len(order)))
    heads = [n[:-len(" POP BUMPER")] if n.endswith(" POP BUMPER") else n for n in names]
    return nice(" and ".join(heads) + " POP BUMPERS")


def _with_names(out, rows, names):
    """*out* with its pops: the *rows* [(row, switch, coil)] by coil, each under its switch's name."""
    if any(n not in names for _r, n, _c in rows):
        return None, "a pop's switch has no name"
    coils = {}
    for r, n, coil in rows:
        if "SLING" not in names[n].upper():
            coils.setdefault(coil, []).append((r, names[n]))
    out["pops"] = [(sum(1 << r for r, _n in g), _entry_name([n for _r, n in g])) for g in coils.values()]
    return out, ""


def find(e):
    """(dict(get, set, rows, pops=[(mask, name)]), "") for a parsed :class:`.portgen.Elf`, or (None, why)."""
    m = _masked(e.arr)
    gets = [(i, *_table(e.arr, i)) for i in _find(m, _GET)]
    gets = [(i, at) for i, at, which in gets if which == 1]
    if len(gets) != 1:
        return None, "the pops' settings are not one function (%d)" % len(gets)
    i, count_at = gets[0]
    sets = [j for j in _find(m, _SET) if _bl(e.arr, j + 3) == _bl(e.arr, i + 3)]
    if len(sets) != 1:
        return None, "the pops' set function is not one (%d)" % len(sets)
    count = e.word(count_at)
    if not count or count - 1 > MAX_ROWS:
        return None, "the pops' table has no size"
    out = dict(get=e.va(i), set=e.va(sets[0]), rows=count - 1, pops=[])
    if count == 1:
        return out, ""
    at, size = _config(e, i, count_at)
    if not at:
        return None, "the pops' build data was not found"
    rows = []
    for r in range(1, count):
        raw = b"".join(struct.pack("<I", e.word((at + size * r) // 4 * 4 + 4 * k) or 0) for k in range(4))
        raw = raw[(at + size * r) % 4:][:size]
        rows.append((r, raw[6], raw[7]) if size == 10 else (r,) + struct.unpack_from("<HH", raw, 0))
    names = _switch_names(e, {n for _r, n, _c in rows}, size)
    return _with_names(out, rows, names)


def _mask_a64(w):
    """The bits of a Spike 3 pattern word that are the same in every build."""
    if (w & 0x1F000000) == 0x10000000:                   # adrp: the page
        return 0x9F00001F
    if (w & 0x7C000000) == 0x14000000:                   # b, bl
        return 0xFC000000
    if (w & 0xFF000010) == 0x54000000 or (w & 0x7E000000) == 0x34000000:       # b.cond, cbz
        return 0xFF00001F
    if (w & 0xFFC00000) == 0xF9400000:                   # ldr x, [x, #offset]
        return 0xFFC003FF
    if w in (0x52800244, 0x92800225):                    # the record's size, and less it
        return 0xFFE0001F
    return 0xFFFFFFFF


def _find_a64(a, words):
    at = np.arange(max(0, len(a) - len(words) + 1))
    for k, w in enumerate(words):
        m = _mask_a64(w)
        at = at[(a[at + k] & np.uint32(m)) == np.uint32(w & m)]
    return at.tolist()


def _slot_a64(e, i):
    """The address in the pointer slot that ``adrp x ; ldr x, [x, #offset]`` at index *i* loads."""
    from .screen_time import _a64_adrp
    page = _a64_adrp(e.tva + 4 * i, int(e.arr[i]))
    return e.u64(page + ((int(e.arr[i + 1]) >> 10) & 0xFFF) * 8)


def find_a64(e):
    """:func:`find` for a parsed Spike 3 program (:class:`.screen_time._Elf64`)."""
    from . import portswitch as PS
    gets, sets = _find_a64(e.arr, _GET64), _find_a64(e.arr, _SET64)
    if len(gets) != 1 or len(sets) != 1:
        return None, "the pops' settings are not one pair of functions (%d, %d)" % (len(gets), len(sets))
    count_at = _slot_a64(e, gets[0] + 2)
    if not count_at or count_at != _slot_a64(e, sets[0] + 4):
        return None, "the pops' two functions are not for one table"
    count = e.u64(count_at)
    if not count or count - 1 > MAX_ROWS:
        return None, "the pops' table has no size"
    out = dict(get=e.tva + 4 * gets[0], set=e.tva + 4 * sets[0], rows=count - 1, pops=[])
    if count == 1:
        return out, ""
    loops = [(size, i) for size, words in ((12, _ROWS64_12), (10, _ROWS64_10)) for i in _find_a64(e.arr, words)]
    if len(loops) != 1:
        return None, "the pops' build data was not found (%d)" % len(loops)
    size, i = loops[0]
    at = _slot_a64(e, i)
    rows = []
    for r in range(1, count):
        o = e.off(at + size * r) if at else None
        if o is None:
            return None, "the pops' build data was not found"
        raw = e.b[o:o + size]
        rows.append((r, raw[6], raw[7]) if size == 10 else (r,) + struct.unpack_from("<HH", raw, 0))
    if size == 12:                                       # the switch's id
        names = {s["id"]: s["name"] for s in PS.switches_a64(e.b)}
    else:                                                # the device record's own number, just before its name
        names = {}
        for name, _g, _idx, cls, _flag, rec in PS._device_records_a64(e, flags=True, where=True):
            if cls == 1:
                names.setdefault(e.u32(rec - 8), name)
    return _with_names(out, rows, names)


def lines(data):
    """([port lines], why-not) for a Spike 2 or Spike 3 program's bytes, or a parsed :class:`.portgen.Elf` or
    :class:`.screen_time._Elf64`."""
    from . import portgen as G
    from .screen_time import _Elf64
    if not hasattr(data, "arr"):
        kind = {b"\x7fELF\x01": G.Elf, b"\x7fELF\x02": _Elf64}.get(bytes(data[:5]))
        if kind is None:
            return [], "not a game program"
        try:
            data = kind(bytes(data))
        except (G.PortgenError, ValueError, struct.error, IndexError) as exc:
            return [], "could not read this build (%s)" % exc
    try:
        got, why = (find_a64 if isinstance(data, _Elf64) else find)(data)     # each era has its own reader
    except (IndexError, ValueError, TypeError, struct.error) as exc:       # a build of another shape
        return [], "could not read this build (%s)" % exc
    if got is None:
        return [], why
    if not got["pops"]:
        return ["value %s 0" % ROWS], ""
    word = getattr(data, "word", None) or data.u32
    out = ["site %-20s 0x%08x 0x%08x 0x%08x" % (n, va, word(va), word(va + 4))
           for n, va in ((GET, got["get"]), (SET, got["set"]))]
    return out + ["value %s %d" % (ROWS, got["rows"]),
                  "text %s %s" % (NAMES, ", ".join("0x%x=%s" % p for p in got["pops"]))], ""


def parse_names(text):
    """((mask, name), ...) of a port's ``text pop_bumpers`` value."""
    out = []
    for part in (text or "").split(","):
        m = re.match(r"\s*0x([0-9a-fA-F]+)=(.+?)\s*$", part)
        if m:
            out.append((int(m.group(1), 16), m.group(2)))
    return tuple(out)
