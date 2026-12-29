"""Port lines for a Spike 2 build's pop bumpers, read from the game's own code (PAD-2682; MODE_SDK.md "The pop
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
    if any(n not in names for _r, n, _c in rows):
        return None, "a pop's switch has no name"
    coils = {}
    for r, n, coil in rows:
        if "SLING" not in names[n].upper():
            coils.setdefault(coil, []).append((r, names[n]))
    out["pops"] = [(sum(1 << r for r, _n in g), _entry_name([n for _r, n in g])) for g in coils.values()]
    return out, ""


def lines(data):
    """([port lines], why-not) for a Spike 2 program's bytes, or a parsed :class:`.portgen.Elf`."""
    from . import portgen as G
    if not hasattr(data, "arr"):
        if bytes(data[:5]) != b"\x7fELF\x01":            # parity: a Spike 3 program is 64-bit code, read another way
            return [], "not a Spike 2 program"
        try:
            data = G.Elf(bytes(data))
        except (G.PortgenError, ValueError, struct.error, IndexError) as exc:
            return [], "could not read this build (%s)" % exc
    try:
        got, why = find(data)
    except (IndexError, ValueError, TypeError, struct.error) as exc:       # a build of another shape
        return [], "could not read this build (%s)" % exc
    if got is None:
        return [], why
    if not got["pops"]:
        return ["value %s 0" % ROWS], ""
    out = ["site %-20s 0x%08x 0x%08x 0x%08x" % (n, va, data.word(va), data.word(va + 4))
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
