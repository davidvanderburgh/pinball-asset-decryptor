"""Port lines for a build's pop bumpers and slingshots, read from the game's own code (PAD-2682, Spike 3: PAD-2687, the
slings: PAD-2741; MODE_SDK.md "The pop bumpers and the slingshots").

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

The slings (:func:`sling_lines`) are the same pair for the next table: 80 in the range error, ``#8`` in the record
function. The newest framework (Spike 2: Godzilla 1.17, D&D 1.10, Metallica 1.05 ...; every Spike 3 program but the oldest)
has the slings' fields one place on, power at 0xc and ms at 0xe. Their rows are 12 bytes (the switch's own device number
at 8, the coil at 9), or 14 on Metallica and most of Spike 3 (the switch's id, the coil).

  site  sling_get, sling_set   the slings' pair
  value sling_rows             how many rows the slings' table has
  text  slingshots             ``0x2=Left slingshot, 0x4=Right slingshot``: bit i = row i. Bit 16 + i = row i of the POPS'
                               table: Star Wars Pro and LE keep their third sling there.

The older framework (PAD-2744: Turtles Pro 1.58, Batman 1.13, Rush 1.18 ...; :func:`find_old`) has the same two tables
and no such pair: the operator's setting writes a record's ms itself, under the game's lock, and the coil service reads it
when it next sends the rule, which is while the coil's own flag "rule sent" is clear. A port of one names the parts:

  site  kick_lock, kick_unlock   ``prev = lock()`` and ``unlock(prev)``: the service holds the same lock for a pass
  data  kick_service             the service's base: +0x8c the coils' rows (54 bytes: board, index), +0xc the boards' flags
  data  pop_table, sling_table   where the pointer to a table's records is. The pops': 0x20 bytes each, ms at 0x12, coil at
                                 0x1b. The slings': 0x24 bytes, ms at 0x12, coil at 0x1f

and ``pop_rows``, ``pop_bumpers``, ``sling_rows`` and ``slingshots`` as above. Venom LE 1.06 is between the two: it has the
pair, in a shape of its own (the power at 0xa).

Read-only (bytes in, lines out).
"""
import re
import struct

from ...core.lazy_import import lazy_module

np = lazy_module("numpy")          # loaded on first use: the Modes tab imports this file at startup (PAD-797)

GET, SET, ROWS, NAMES = "pop_get", "pop_set", "pop_rows", "pop_bumpers"
SLING_GET, SLING_SET, SLING_ROWS, SLING_NAMES = "sling_get", "sling_set", "sling_rows", "slingshots"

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
#: what the slings' pair has in place of the pops' words, and the newest framework's fields one place on (PAD-2741)
_NEW = {0x15D0300B: 0x15D0300C, 0x11D030BC: 0x11D030BE, 0xE5D0300B: 0xE5D0300C, 0xE5C0400B: 0xE5C0400C,
        0xE1C050BC: 0xE1C050BE, 0xE1D030BC: 0xE1D030BE}
_NEW64 = {0x39402C60: 0x39403060, 0x79401860: 0x79401C60, 0x39402C03: 0x39403003, 0x39002C01: 0x39003001,
          0x79001802: 0x79001C02, 0x79401803: 0x79401C03}
#: Venom LE 1.06's pair: the power a byte sooner, and a set that only marks the record
_GET_A = tuple(0x15D0300A if w == 0x15D0300B else w for w in _GET)
_SET_A = (0xE92D4038, 0xE1A04001, 0xE1A05002, 0xEB000000, 0xE3500000, 0x08BD8038, 0xE5D0300A, 0xE1530004, 0x0A000000,
          0xE3A03001, 0xE5C0400A, 0xE1C050BC, 0xE5C03001, 0xE8BD8038, 0xE1D030BC, 0xE1530005, 0x1A000000, 0xE8BD8038)
KICK_LOCK, KICK_UNLOCK, KICK_SERVICE = "kick_lock", "kick_unlock", "kick_service"
TABLE, SLING_TABLE = "pop_table", "sling_table"
#: the older framework's code (:func:`find_old`), as Turtles Pro 1.58 has it: the branches and the addresses are masked
#: the lock and the unlock
_LOCK = (0xE92D4010, 0xE3004000, 0xE3404000, 0xE5D40000, 0xE3500000, 0x08BD8010, 0xE3000000, 0xE3400000, 0xEB000000,
         0xE3A03000, 0xE3A00001, 0xE5C43000, 0xE8BD8010)
_UNLOCK = (0xE92D4038, 0xE3004000, 0xE3404000, 0xE2905000, 0xE5D43000, 0x13A05001, 0xE3530000, 0x0A000000, 0xE3550000,
           0x0A000000, 0xE5C45000, 0xE8BD8038)
#: the coil service's pass over the pops, from the table's pointer to the read of a row's ms (its base is in [sp, #0x1c]):
#: the slings' is the same code but for a row's size, its coil, its "on" and the way round of one compare
_SERVE = (0xE3003000, 0xE3403000, 0xE58D3030, 0xE5933000, 0xE3530000, 0x0A000000, 0xE59D301C, 0xE593308C, 0xE3530000,
          0x0A000000, 0xE3003000, 0xE3403000, 0xE5D33000, 0xE3530000, 0x0A000000, 0xE3002000, 0xE3A03000, 0xE3402000,
          0xE5CD3064, 0xE5922000, 0xE1CD36B6, 0xE3520001, 0xE1CD36B8, 0x9A000000, 0xE3A03002, 0xE58D3020, 0xE3A03020,
          0xE1A06002, 0xE1A05003, 0xE59D3030, 0xE3A00036, 0xE3E04035, 0xE59D101C, 0xE5932000, 0xE3A03000, 0xE591808C,
          0xE082A005, 0xE792C005, 0xE5DA201B, 0xE1DAE0B4, 0xE1024280, 0xE0887002, 0xE7D80002, 0xE5D79001, 0xE200200F,
          0xE58D2028, 0xE0812102, 0xE5921090, 0xE592400C, 0xE1A02001, 0xEA000000, 0xE2833001, 0xE2822008, 0xE3530040,
          0x0A000000, 0xE7910183, 0xE15C0000, 0x1A000000, 0xE1D200B4, 0xE150000E, 0x1A000000, 0xE5CD9060, 0xE5DAC01C,
          0xE35C0000, 0x0A000000, 0xE0842009, 0xE58D2038, 0xE5D22001, 0xE2022004, 0xE21220FF, 0x1A000000, 0xE1D700B2,
          0xE3833040, 0xE59DC020, 0xE5CD0061, 0xE15C0006, 0xE1DA01B2)
_SERVE_SLINGS = {0xE3A03020: 0xE3A03024, 0xE5DA201B: 0xE5DA201F, 0xE5DAC01C: 0xE5DAC020, 0xE15C0006: 0xE156000C}
#: the service taking its base
_BASE = (0xE3003000, 0xE3403000, 0xE58D301C, 0xE593308C, 0xE3530000)
#: the loops that make the records from the rows (10 bytes: ms at 0; the pops' switch and coil at 6 and 7, the slings' at 8 and 9)
_BUILD = (0xE3540001, 0x9A000000, 0xE3A0A001, 0xE3009000, 0xE1A0400A, 0xE1A0B00A, 0xE3409000, 0xEA000000, 0xE59737E8,
          0xE5D6E006, 0xE083328A, 0xE59D000C, 0xE5C3E01A, 0xE200C00F, 0xE597E7E8, 0xE1A00220, 0xE1A0CC1B, 0xE78E028A,
          0xE583C004, 0xE5D60007, 0xE5832008, 0xE583100C, 0xE5C3001B, 0xE5D62008, 0xE5C32019, 0xE5C32018, 0xE19920B5,
          0xE1C321B2)
_BUILD_SLINGS = (0xE3540001, 0x83A0A001, 0x8300B000, 0x81A0400A, 0x8340B000, 0x8A000000, 0xEA000000, 0xE59737EC, 0xE5D6E008,
                 0xE083310A, 0xE59D000C, 0xE5C3E01E, 0xE200C00F, 0xE3A0E001, 0xE1A00220, 0xE1A0CC1E, 0xE597E7EC, 0xE78E010A,
                 0xE583C004, 0xE5D90001, 0xE5832008, 0xE583100C, 0xE5C3001F, 0xE19B20B5, 0xE1C321B2)
#: the lookup of a switch by its own number (:func:`_number_names`)
_NUMBER = (0xE92D4008, 0xE3003000, 0xE3403000, 0xE5933000, 0xE1500003, 0x2A000000, 0xE2402001, 0xE352007F, 0x8A000000,
           0xE3003000, 0xE5812000, 0xE3403000, 0xE0830280, 0xE8BD8008)
_ERROR64, _SLING_ERROR64 = 0x528009C0, 0x52800A00
#: in ``text slingshots``, bit 16 + i = row i of the pops' table
POP_BIT = 16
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
    return best if best.keys() >= set(numbers) else _number_names(e, numbers) or best


def _number_names(e, numbers):
    """:func:`_switch_names` of an older build, by the framework's own table of the numbers: 32 bytes each, its name's cell
    (a pointer per language, English first) at +8. It says LEFT BUMPER where a newer build's switch says LEFT POP BUMPER."""
    from .portswitch import _text
    at = _find(_masked_old(e.arr), _NUMBER)
    if len(at) != 1:
        return {}
    tab, out = _movs(e, at[0], 9, 11), {}
    for n in numbers:
        name = _text(e, e.word(e.word(tab + 32 * n + 8) or 0) or 0)
        if name:
            out[n] = re.sub(r"(?<!POP )\bBUMPER$", "POP BUMPER", name.upper())
    return out


def _entry_name(names, what="POP BUMPER"):
    """One name for the pops or slings of one coil: "Left pop bumper", "Top and bottom pop bumpers"."""
    from .portswitch import nice
    names = [re.sub(r"\bBOT\b", "BOTTOM", " ".join(n.upper().split())) for n in names]
    if len(names) == 1:
        return nice(names[0])
    order = ("TOP", "LEFT", "CENTER", "RIGHT", "BOTTOM")
    names.sort(key=lambda n: next((k for k, w in enumerate(order) if n.startswith(w)), len(order)))
    heads = [n[:-len(what) - 1] if n.endswith(" " + what) else n for n in names]
    return nice(" and ".join(heads) + " %sS" % what)


def _sling_entry(names):
    """"Left slingshot", "Top slingshot" (the switch: TOP SLING), "Left and right slingshots"."""
    return _entry_name([re.sub(r"\bSLING\b", "SLINGSHOT", n.upper()) for n in names], "SLINGSHOT")


def _by_coil(rows, names, slings):
    """[(rows as bits, [switch names])] of the *rows* [(row, switch, coil)] by coil, the slings' or the pops' only."""
    coils = {}
    for r, n, coil in rows:
        if ("SLING" in names[n].upper()) == slings:
            coils.setdefault(coil, []).append((r, names[n]))
    return [(sum(1 << r for r, _n in g), [n for _r, n in g]) for g in coils.values()]


def _with_names(out, rows, names):
    """*out* with its pops: the *rows* [(row, switch, coil)] by coil, each under its switch's name; and the slings that
    are in the pops' table (Star Wars)."""
    if any(n not in names for _r, n, _c in rows):
        return None, "a pop's switch has no name"
    out["pops"] = [(mask, _entry_name(n)) for mask, n in _by_coil(rows, names, False)]
    out["slings"] = [(mask << POP_BIT, _sling_entry(n)) for mask, n in _by_coil(rows, names, True)]
    return out, ""


def find(e):
    """(dict(get, set, rows, pops=[(mask, name)]), "") for a parsed :class:`.portgen.Elf`, or (None, why)."""
    m = _masked(e.arr)
    gets = [(i, at, put) for get, put in ((_GET, _SET), (_GET_A, _SET_A)) for i in _find(m, get)
            for at, which in (_table(e.arr, i),) if which == 1]
    if not gets:
        return find_old(e, False)
    if len(gets) != 1:
        return None, "the pops' settings are not one function (%d)" % len(gets)
    i, count_at, put = gets[0]
    sets = [j for j in _find(m, put) if _bl(e.arr, j + 3) == _bl(e.arr, i + 3)]
    if len(sets) != 1:
        return None, "the pops' set function is not one (%d)" % len(sets)
    count = e.word(count_at)
    if not count or count - 1 > MAX_ROWS:
        return None, "the pops' table has no size"
    out = dict(get=e.va(i), set=e.va(sets[0]), rows=count - 1, pops=[])
    if count == 1:
        return out, ""
    at, size = _config(e, i, count_at)
    if put is _SET_A:                                    # 18-byte records, as Metallica's, but the rows are 10
        size = 10
    if not at:
        return None, "the pops' build data was not found"
    rows = []
    for r in range(1, count):
        raw = b"".join(struct.pack("<I", e.word((at + size * r) // 4 * 4 + 4 * k) or 0) for k in range(4))
        raw = raw[(at + size * r) % 4:][:size]
        rows.append((r, raw[6], raw[7]) if size == 10 else (r,) + struct.unpack_from("<HH", raw, 0))
    names = _switch_names(e, {n for _r, n, _c in rows}, size)
    return _with_names(out, rows, names)


def _masked_old(a):
    """:func:`_masked`, and the numbers of every movw / movt."""
    a = _masked(a)
    top = a & np.uint32(0x0FF00000)
    return np.where((top == 0x03000000) | (top == 0x03400000), a & np.uint32(0xFFF0F000), a)


def _movs(e, i, k, j):
    """The address that the movw at word *i* + *k* and the movt at *i* + *j* load."""
    w, t = int(e.arr[i + k]), int(e.arr[i + j])
    return ((t >> 4) & 0xF000 | t & 0xFFF) << 16 | (w >> 4) & 0xF000 | w & 0xFFF


def find_old(e, slings):
    """:func:`find` (*slings*: :func:`find_slings`) for a build of the older framework, which has no pair for them:
    ``lock``, ``unlock``, ``service`` and ``table`` in place of ``get`` and ``set``."""
    m = _masked_old(e.arr)
    what = "slings" if slings else "pops"
    serve = [i for i in _find(m, tuple(_SERVE_SLINGS.get(w, w) if slings else w for w in _SERVE))]
    locks, unlocks = _find(m, _LOCK), _find(m, _UNLOCK)
    if (len(serve), len(locks), len(unlocks)) != (1, 1, 1):
        return None, "the %s' settings are neither a pair of functions nor the older framework's (%d, %d, %d)" % (
            what, len(serve), len(locks), len(unlocks))
    i, lock, unlock = serve[0], locks[0], unlocks[0]
    if not _movs(e, i, 10, 11) == _movs(e, lock, 1, 2) == _movs(e, unlock, 1, 2):
        return None, "the coil service does not go by the lock found"
    bases = {_movs(e, j, 0, 1) for j in _find(m, _BASE) if 0 < i - j < 0x800}
    if len(bases) != 1:
        return None, "the coil service's base was not found (%d)" % len(bases)
    count = e.word(_movs(e, i, 15, 17))
    if not count or count - 1 > MAX_ROWS:
        return None, "the %s' table has no size" % what
    out = dict(lock=e.va(lock), unlock=e.va(unlock), service=bases.pop(), table=_movs(e, i, 0, 1), rows=count - 1,
               pops=[], slings=[])
    if count == 1:
        return out, ""
    loops = _find(m, _BUILD_SLINGS if slings else _BUILD)
    if len(loops) != 1:
        return None, "the %s' build data was not found (%d)" % (what, len(loops))
    at, col = _movs(e, loops[0], 2, 4) if slings else _movs(e, loops[0], 3, 6), 8 if slings else 6
    raws = [_raw(e, at + 10 * r, 10) for r in range(1, count)]
    if None in raws:
        return None, "the %s' build data was not found" % what
    rows = [(r, raw[col], raw[col + 1]) for r, raw in enumerate(raws, 1)]
    names = _switch_names(e, {n for _r, n, _c in rows}, 10)
    if not slings:
        return _with_names(out, rows, names)
    why = _not_slings(rows, names)
    if why:
        return None, why
    out["slings"] = [(mask, _sling_entry(n)) for mask, n in _by_coil(rows, names, True)]
    return out, ""


def _not_slings(rows, names):
    """Why the *rows* of a table are not believed to be the slings', or ""."""
    if any(n not in names for _r, n, _c in rows):
        return "a sling's switch has no name"
    if any("SLING" not in names[n].upper() for _r, n, _c in rows):
        return "a row of the slings' table is not a sling"
    return ""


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


def _numbers_a64(e):
    """{number: NAME} of the switches: the device record's own number, just before its name."""
    from . import portswitch as PS
    names = {}
    for name, _g, _idx, cls, _flag, rec in PS._device_records_a64(e, flags=True, where=True):
        if cls == 1:
            names.setdefault(e.u32(rec - 8), name)
    return names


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
    else:
        names = _numbers_a64(e)
    return _with_names(out, rows, names)


def _sling_rows(e, count_at, near):
    """(the rows' address, a row's size) of the slings' build data: the set-up loop takes 1 off the count, makes the
    records and then goes through the rows, 12 or (``rsb r, i, i, lsl #3``) 14 bytes each."""
    a = e.arr[max(0, near - 0x1000):near + 0x1000]
    lo = np.uint32((count_at & 0xF000) << 4 | count_at & 0xFFF)
    found = set()
    for i in np.nonzero((a & np.uint32(0x0FFF0FFF)) == (np.uint32(0x03000000) | lo))[0].tolist():
        words = [int(x) for x in a[i:i + 48]]
        got = _loads(words)
        if not got or got[0] != (0, count_at):
            continue
        less = next((k for k, w in enumerate(words[:10]) if (w & 0xFFF00FFF) == 0xE2400001), None)      # count - 1
        made = less and next((k for k in range(less, min(less + 7, len(words))) if words[k] >> 24 == 0xEB), None)
        at = made and next((at for k, at in got if made < k < made + 8), None)
        if at:
            wide = any((w & 0x0FF00FF0) == 0x00600180 and (w >> 16) & 15 == w & 15 for w in words[made:])
            found.add((at, 14 if wide else 12))
    return found.pop() if len(found) == 1 else (0, 0)


def _sling_rows_a64(e, count_at, near):
    """:func:`_sling_rows` of a Spike 3 program (``ubfiz x, i, #3, #8`` ; less i: 14 bytes)."""
    a, found = e.arr, set()
    lo = max(0, near - 0x1000)
    for i in (np.nonzero((a[lo:near + 0x1000] & np.uint32(0x9F000000)) == np.uint32(0x90000000))[0] + lo).tolist():
        words = [int(x) for x in a[i:i + 40]]
        if len(words) < 40 or (words[1] & 0xFFC00000) != 0xF9400000 or _slot_a64(e, i) != count_at:
            continue
        made = next((k for k in range(4, 14) if (words[k] & 0xFF00001F) == 0xB4000000 and
                     any(w >> 26 == 0x25 for w in words[k - 2:k])), None)                      # bl <new> ; cbz x0
        k = made and next((k for k in range(made + 1, made + 5) if (words[k] & 0x9F000000) == 0x90000000), None)
        at = _slot_a64(e, i + k) if k else None
        if at:
            found.add((at, 14 if any((w & 0xFFFFFC00) == 0xD37D1C00 for w in words[k:]) else 12))
    return found.pop() if len(found) == 1 else (0, 0)


def find_slings(e):
    """(dict(get, set, rows, slings=[(mask, name)]), "") for a parsed Spike 2 or Spike 3 program, or (None, why). The
    mask is ``text slingshots``'s: a sling the pops' table has is there too, 16 bits up."""
    from . import portswitch as PS
    from .screen_time import _Elf64
    wide = isinstance(e, _Elf64)
    pairs = []
    shapes = ((_GET64, _SET64, {}), (_GET64, _SET64, _NEW64)) if wide else (
        (_GET, _SET, {}), (_GET, _SET, _NEW), (_GET_A, _SET_A, {}))
    for get, put, words in shapes:
        if wide:
            get, put = (tuple(words.get(w, _SLING_ERROR64 if w == _ERROR64 else w) for w in p) for p in (get, put))
            pairs += [(e.tva + 4 * i, e.tva + 4 * j, i, _slot_a64(e, i + 2)) for i in _find_a64(e.arr, get)
                      for j in _find_a64(e.arr, put) if _slot_a64(e, i + 2) == _slot_a64(e, j + 4)]
        else:
            m = _masked(e.arr)
            get, put = (tuple(words.get(w, w) for w in p) for p in (get, put))
            sets = _find(m, put)
            for i in _find(m, get):
                at, which = _table(e.arr, i)
                if which == 2:
                    pairs += [(e.va(i), e.va(j), i, at) for j in sets if _bl(e.arr, j + 3) == _bl(e.arr, i + 3)]
    if not pairs and not wide:
        return find_old(e, True)
    if len(pairs) != 1:
        return None, "the slings' settings are not one pair of functions (%d)" % len(pairs)
    get, put, i, count_at = pairs[0]
    count = (e.u64 if wide else e.word)(count_at) if count_at else 0
    if not count or count - 1 > MAX_ROWS:
        return None, "the slings' table has no size"
    out = dict(get=get, set=put, rows=count - 1, slings=[])
    rows = []
    if count > 1:
        at, size = (_sling_rows_a64 if wide else _sling_rows)(e, count_at, i)
        if not at:
            return None, "the slings' build data was not found"
        for r in range(1, count):
            raw = _raw(e, at + size * r, size)
            if raw is None:
                return None, "the slings' build data was not found"
            rows.append((r, raw[8], raw[9]) if size == 12 else (r,) + struct.unpack_from("<HH", raw, 0))
        if size == 14:                                   # the switch's id
            names = {s["id"]: s["name"] for s in (PS.switches_a64(e.b) if wide else PS.switches(e))}
        elif wide:
            names = _numbers_a64(e)
        else:
            names = _switch_names(e, {n for _r, n, _c in rows}, 10)
        why = _not_slings(rows, names)
        if why:
            return None, why
        out["slings"] = [(mask, _sling_entry(n)) for mask, n in _by_coil(rows, names, True)]
    pops, _why = (find_a64 if wide else find)(e)
    out["slings"] += (pops or {}).get("slings", [])      # Star Wars: the third sling is in the pops' table
    return out, ""


def _raw(e, at, size):
    """*size* bytes of a program at address *at*, or None."""
    if hasattr(e, "word"):
        words = [e.word(at // 4 * 4 + 4 * k) for k in range(size // 4 + 2)]
        return None if words[0] is None else b"".join(struct.pack("<I", w or 0) for w in words)[at % 4:][:size]
    o = e.off(at)
    return None if o is None else e.b[o:o + size]


def parsed(data):
    """A program's bytes parsed for :func:`lines` and :func:`sling_lines` (ValueError: not one it can read)."""
    from . import portgen as G
    from .screen_time import _Elf64
    if hasattr(data, "arr"):
        return data
    kind = {b"\x7fELF\x01": G.Elf, b"\x7fELF\x02": _Elf64}.get(bytes(data[:5]))
    if kind is None:
        raise ValueError("not a game program")
    try:
        return kind(bytes(data))
    except G.PortgenError as exc:
        raise ValueError(exc)


def _lines(data, finder, what, get, put, table, rows, names):
    try:
        data = parsed(data)
        got, why = finder(data)
    except (IndexError, ValueError, TypeError, struct.error) as exc:       # a build of another shape
        return [], "could not read this build (%s)" % exc
    if got is None:
        return [], why
    if not got[what]:
        return ["value %s 0" % rows], ""
    word = getattr(data, "word", None) or data.u32
    old = "table" in got
    sites = ((KICK_LOCK, got["lock"]), (KICK_UNLOCK, got["unlock"])) if old else ((get, got["get"]), (put, got["set"]))
    out = ["site %-20s 0x%08x 0x%08x 0x%08x" % (n, va, word(va), word(va + 4)) for n, va in sites]
    if old:
        out += ["data %-20s 0x%08x" % p for p in ((KICK_SERVICE, got["service"]), (table, got["table"]))]
    return out + ["value %s %d" % (rows, got["rows"]),
                  "text %s %s" % (names, ", ".join("0x%x=%s" % p for p in got[what]))], ""


def lines(data):
    """([port lines], why-not) for the pops of a Spike 2 or Spike 3 program's bytes, or a parsed :class:`.portgen.Elf` or
    :class:`.screen_time._Elf64`."""
    from .screen_time import _Elf64
    return _lines(data, lambda e: (find_a64 if isinstance(e, _Elf64) else find)(e),            # each era has its own reader
                  "pops", GET, SET, TABLE, ROWS, NAMES)


def sling_lines(data):
    """:func:`lines` for the slings (PAD-2741)."""
    return _lines(data, find_slings, "slings", SLING_GET, SLING_SET, SLING_TABLE, SLING_ROWS, SLING_NAMES)


def parse_names(text):
    """((mask, name), ...) of a port's ``text pop_bumpers`` or ``text slingshots`` value."""
    out = []
    for part in (text or "").split(","):
        m = re.match(r"\s*0x([0-9a-fA-F]+)=(.+?)\s*$", part)
        if m:
            out.append((int(m.group(1), 16), m.group(2)))
    return tuple(out)
