"""The playfield inserts of a Spike 2 game, read out of its program, as port `lamp` lines.

The library behind ``tools/spike2_emu/modes/sdk/lamp_map.py`` (the command line) and the port
drafting in :mod:`.portgen`, kept in the package so the app can read a card's inserts itself.

WHAT THE GAME KEEPS (read on Godzilla Premium/LE 1.16 and Pro 1.15, item mode-leds):

  LIGHT   one channel of one LED: the unit a light show writes. A light id is an index into a
          static array of 24-byte records; the u16 at +0x0e is the DEVICE the light drives. The
          game's lamp slots (585 on Pro 1.15, 592 on Premium 1.16) are indexed by light id.
  DEVICE  a 48-byte record in the game's device table (the one devicexy.py reads): +0x0c the
          name ("LEFT RAMP-R"), +0x18 the picture it is drawn on ("playfield"), +0x1c the I/O
          group and index (group 6 = node board 8, group 7 = node 9 on Godzilla), +0x20 the
          class (3 = LED), +0x28 x, y on that picture.
  LAMP    a FIXTURE: 8-byte records {u16 *lights, kind}. Kind 1, 4, 5 = one light; 2 = three
          (red, green, blue); 3 = six. `blele --lt <lamp>` names a lamp.
  SHOT    the game's own shot table: one `cshot` object per shot bit (the bit its shot
          dispatch hands the modes), whose u16 at +0x10 is the lamp the game lights for that
          shot. Built by a static initialiser, so it is read by running that function in
          unicorn (optional: without unicorn every lamp gets shot 0 and a comment says why).

The tables are found by the shape of the game's own accessors (bounds-check against a count,
then base + index * 24 / 48 / 8) and then CHECKED: a light table is only taken if its lights
resolve to LED devices whose names carry -R/-G/-B where the lamp table says red, green, blue.

A `lamp` line (MODE_SDK.md):
    lamp <light ids: R,G,B or one> <shot mask or 0> <the game's name for the insert>

PAD-1040: the cabinet's EXPRESSION LIGHTS (the blades down its sides, "EXPRESSIVE LIGHTING L 1".."R 96", and the
backbox speaker lights, "SPEAKER 1".."23") are lamps of the same tables, but not inserts, whatever picture a title draws
them on (John Wick, King Kong and Metallica draw the blades down the playfield picture's edges). They are `cablamp`
lines, each placed on the CABINET drawing (:func:`cabinet`):
    cablamp <light ids> <u> <the game's name>  # lamp N, I/O group G index I, at X,Y, <blade L|blade R|speaker>
u is the light's place along its strip, 0..999: a blade's from the bottom up, a speaker ring's from the top round
clockwise (the runtime's song shows paint by it, pad_mode_runtime.c "SONG SHOWS").
"""
import math
import re
import struct

KIND_LIGHTS = {1: 1, 4: 1, 5: 1, 2: 3, 3: 6}
#: a fixture this model does not carry: a Pro's place for its Premium/LE's insert, its words no light list
#: (Foo Fighters Pro 1.04 has 105 of them, Deadpool Pro and TMNT Pro a few) - read as a lamp with no lights
KIND_NOT_FITTED = 6


class Elf:
    def __init__(self, path_or_bytes, name=None):
        if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
            self.b = bytes(path_or_bytes)
            self.path = name or "the game program"
        else:
            self.path = path_or_bytes
            with open(path_or_bytes, "rb") as f:
                self.b = f.read()
        b = self.b
        if b[:4] != b"\x7fELF":
            raise SystemExit("%s: not an ELF" % self.path)
        phoff, = struct.unpack_from("<I", b, 0x1C)
        phentsize, phnum = struct.unpack_from("<HH", b, 0x2A)
        self.loads = []
        for i in range(phnum):
            t, off, va, _pa, fsz, msz, flags, _al = struct.unpack_from("<8I", b, phoff + i * phentsize)
            if t == 1:
                self.loads.append((off, va, fsz, msz, flags))
        text = [l for l in self.loads if l[4] & 1][0]
        self.toff, self.tva, self.tsz = text[0], text[1], text[2]
        self.words = struct.unpack_from("<%dI" % (self.tsz // 4), b, self.toff)

    def off(self, va):
        for off, v, fsz, _m, _f in self.loads:
            if v <= va < v + fsz:
                return off + va - v
        return None

    def u32(self, va):
        o = self.off(va)
        return struct.unpack_from("<I", self.b, o)[0] if o is not None and o + 4 <= len(self.b) else None

    def u16(self, va):
        o = self.off(va)
        return struct.unpack_from("<H", self.b, o)[0] if o is not None else None

    def cstr(self, va, cap=96):
        o = self.off(va) if va else None
        if o is None:
            return None
        end = self.b.find(b"\0", o, o + cap)
        if end <= o:
            return None
        s = self.b[o:end]
        return s.decode("latin1") if all(32 <= c < 127 for c in s) else None


def _movw(w, rd=None):
    if (w & 0x0FF00000) != 0x03000000 or (rd is not None and (w >> 12) & 15 != rd):
        return None
    return ((w >> 4) & 0xF000) | (w & 0xFFF)


def _movt(w, rd=None):
    if (w & 0x0FF00000) != 0x03400000 or (rd is not None and (w >> 12) & 15 != rd):
        return None
    return ((w >> 4) & 0xF000) | (w & 0xFFF)


def _accessors(elf, scale_word):
    """(pointer global, count global) of every `movw r3,#p; add r0,r0,r0,lsl#1; movt r3,#p;
    ldr r3,[r3]; add r0,r3,r0,lsl #n` accessor, with the count its bounds check loads."""
    w = elf.words
    out = []
    for k in range(8, len(w) - 5):
        if w[k + 1] != 0xE0800080 or w[k + 3] != 0xE5933000 or w[k + 4] != scale_word:
            continue
        lo, hi = _movw(w[k], 3), _movt(w[k + 2], 3)
        if lo is None or hi is None:
            continue
        cnt = None
        for j in range(k - 1, k - 8, -1):
            h = _movt(w[j], 3)
            if h is not None and _movw(w[j - 1], 3) is not None:
                cnt = _movw(w[j - 1], 3) | (h << 16)
                break
        out.append((lo | (hi << 16), cnt))
    return out


def _lamp_accessors(elf):
    """(table, count global) of `movw rC,#n; movt rC,#n; ...; movw r3,#t; movt r3,#t;
    add r0, r3, r0, lsl #3` - the lamp table's accessor."""
    w = elf.words
    out = []
    for k in range(8, len(w) - 1):
        if w[k] != 0xE0830180:
            continue
        lo, hi = _movw(w[k - 2], 3), _movt(w[k - 1], 3)
        if lo is None or hi is None:
            continue
        cnt = None
        for j in range(k - 3, k - 9, -1):
            h = _movt(w[j])
            if h is not None and _movw(w[j - 1]) is not None and (w[j] >> 12) & 15 == (w[j - 1] >> 12) & 15:
                cnt = _movw(w[j - 1]) | (h << 16)
                break
        if cnt is not None:
            out.append((lo | (hi << 16), cnt))
    return out


def _name(elf, va):
    """A device's name, read as UTF-8 with curly quotes straightened: Stranger Things 1.13 calls an insert
    TRAP ‘EM, and a stricter read ended its light table there (50 of 2000 lights)."""
    o = elf.off(va) if va else None
    if o is None:
        return None
    end = elf.b.find(b"\0", o, o + 96)
    raw = elf.b[o:end] if end > o else b""
    if not raw or not all(32 <= c < 127 or c >= 128 for c in raw):
        return None
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        s = raw.decode("latin1")
    return s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')


def _device(elf, dev_tab, dev):
    va = dev_tab + 48 * dev
    o = elf.off(va)
    if o is None or o + 48 > len(elf.b):
        return None
    name = _name(elf, struct.unpack_from("<I", elf.b, o + 0x0C)[0])
    image = elf.cstr(struct.unpack_from("<I", elf.b, o + 0x18)[0]) or ""
    grp, idx = struct.unpack_from("<hh", elf.b, o + 0x1C)
    cls = struct.unpack_from("<H", elf.b, o + 0x20)[0]
    x, y = struct.unpack_from("<hh", elf.b, o + 0x28)
    return dict(dev=dev, name=name, image=image, group=grp, index=idx, cls=cls, x=x, y=y)


def _read_lights(elf, light_tab, dev_tab, limit=2000):
    lights = [None]
    k = 1
    while k < limit:
        o = elf.off(light_tab + 24 * k)
        if o is None:
            break
        dev = struct.unpack_from("<H", elf.b, o + 0x0E)[0]
        if dev == 0:
            break
        d = _device(elf, dev_tab, dev)
        if d is None or not d["name"]:
            break
        lights.append(d)
        k += 1
    return lights


def _read_lamps(elf, lamp_tab, count):
    lamps = []
    unknown = 0
    for i in range(count):
        o = elf.off(lamp_tab + 8 * i)
        if o is None:
            return None
        p, kind = struct.unpack_from("<II", elf.b, o)
        n = KIND_LIGHTS.get(kind, 0)
        if i and not n and kind != KIND_NOT_FITTED:
            # a kind this reader does not know (Deadpool Pro 1.16, TMNT Pro 1.59: kind 6, whose
            # words are no light list) is left without lights; many of them = not a lamp table
            unknown += 1
            if unknown > max(2, count // 20):
                return None
        po = elf.off(p) if p else None
        ids = list(struct.unpack_from("<%dH" % n, elf.b, po)) if n and po is not None else []
        lamps.append(dict(lamp=i, kind=kind, lights=ids))
    return lamps


#: a light's colour in its device name: "LEFT RAMP-R"; Venom "TOPPER BIKE - R"; Aerosmith 1.16, Guardians
#: 1.15 "RIGHT ORBIT ARROW-RED / -GRN / -BLU"; Rush 1.19 "LEFT POP BUMPER R" (a space, no dash)
_COLOUR = re.compile(r"(?:\s*-\s*(R|G|B|RED|GRN|GREEN|BLU|BLUE)|\s+([RGB]))$")


def _suffix(name):
    m = _COLOUR.search(name or "")
    return (m.group(1) or m.group(2))[0] if m else None


def _stem(name):
    return _COLOUR.sub("", name or "").strip()


def find_tables(elf):
    """{'light_tab', 'dev_tab', 'lamp_tab', 'lamp_count'} - checked, or SystemExit saying why."""
    best = None
    for lp, _lc in _accessors(elf, 0xE0830180):
        lt = elf.u32(lp)
        if not lt:
            continue
        for dp, _dc in _accessors(elf, 0xE0830200):
            dt = elf.u32(dp)
            if not dt:
                continue
            lights = _read_lights(elf, lt, dt, limit=40)
            leds = sum(1 for d in lights[1:] if d and d["cls"] == 3)
            if leds >= 20 and (best is None or leds > best[0]):
                best = (leds, lt, dt)
    if best is None:
        raise SystemExit("%s: no light table found (no accessor whose lights resolve to LED devices)" % elf.path)
    _n, lt, dt = best
    lights = _read_lights(elf, lt, dt)
    for tab, cntva in _lamp_accessors(elf):
        cnt = elf.u32(cntva)
        if not cnt or cnt > 4000:
            continue
        lamps = _read_lamps(elf, tab, cnt)
        if not lamps:
            continue
        rgb = [l for l in lamps if l["kind"] == 2]
        good = 0
        for l in rgb:
            names = [lights[i]["name"] if 0 < i < len(lights) else None for i in l["lights"]]
            if sorted(_suffix(n) or "" for n in names) == ["B", "G", "R"] and len({_stem(n) for n in names}) == 1:
                good += 1
        if rgb and good >= 0.9 * len(rgb):
            return dict(light_tab=lt, dev_tab=dt, lamp_tab=tab, lamp_count=cnt, lights=lights, lamps=lamps)
        # a title whose inserts are all one colour each (Star Wars ELG 1.10): no RGB lamp to check,
        # so its single lamps must name LED lights instead
        mono = [l for l in lamps if len(l["lights"]) == 1]
        named = sum(1 for l in mono if 0 < l["lights"][0] < len(lights) and lights[l["lights"][0]]["cls"] == 3)
        if not rgb and len(mono) >= 20 and named >= 0.9 * len(mono):
            return dict(light_tab=lt, dev_tab=dt, lamp_tab=tab, lamp_count=cnt, lights=lights, lamps=lamps)
    raise SystemExit("%s: no lamp table whose RGB lamps are one fixture's -R, -G, -B" % elf.path)


# ---- the game's shot table (cshot) ----------------------------------------------------------
def _cshot_vptr(elf):
    """The vptr of class cshot: its typeinfo name "5cshot", the typeinfo that points at it,
    and the vtable whose word -1 is that typeinfo."""
    at = elf.b.find(b"5cshot\0")
    if at < 0:
        return None
    name_va = None
    for off, va, fsz, _m, _f in elf.loads:
        if off <= at < off + fsz:
            name_va = va + at - off
    ti = None
    for off, va, fsz, _m, _f in elf.loads:
        for k in range(0, fsz - 8, 4):
            if struct.unpack_from("<I", elf.b, off + k + 4)[0] == name_va:
                ti = va + k
                break
        if ti:
            break
    if ti is None:
        return None
    for off, va, fsz, _m, _f in elf.loads:
        for k in range(4, fsz - 8, 4):
            if struct.unpack_from("<I", elf.b, off + k)[0] == ti and \
                    struct.unpack_from("<I", elf.b, off + k - 4)[0] == 0:
                return va + k + 4
    return None


def shot_lamps(elf):
    """{shot mask bit: lamp id} from the game's cshot objects, or (None, why)."""
    vptr = _cshot_vptr(elf)
    if vptr is None:
        return None, "no class cshot in this program"
    vtab = vptr - 8
    # the static initialiser that builds them: it loads the vtable address with movw/movt
    fn = None
    w = elf.words
    for k in range(1, len(w)):
        hi = _movt(w[k])
        if hi is None:
            continue
        rd = (w[k] >> 12) & 15
        for j in range(k - 1, max(0, k - 6), -1):
            lo = _movw(w[j], rd)
            if lo is not None:
                if lo | (hi << 16) in (vtab, vptr):
                    a = k
                    while a > 0 and not ((w[a] & 0xFFFF0000) == 0xE92D0000 and w[a] & 0x4000):
                        a -= 1
                    fn = elf.tva + 4 * a
                break
        if fn:
            break
    if fn is None:
        return None, "the code that builds the cshot objects was not found"
    try:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UcError
        from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0
    except ImportError:
        return None, "unicorn is not installed (pip install unicorn), so the shot table was not read"
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for off, va, fsz, msz, _f in elf.loads:
        lo = va & ~0xFFF
        mu.mem_map(lo, ((va + msz + 0xFFF) & ~0xFFF) - lo)
        mu.mem_write(va, elf.b[off:off + fsz])
    mu.mem_map(0x90000000, 0x100000)
    mu.mem_map(0xA0000000, 0x1000)
    mu.reg_write(UC_ARM_REG_SP, 0x900F0000)
    mu.reg_write(UC_ARM_REG_LR, 0xA0000000)
    writes = set()
    steps = [0]

    def on_code(uc, addr, _size, _u):
        steps[0] += 1
        if addr == 0xA0000000 or steps[0] > 500000:
            uc.emu_stop()
            return
        ins = struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]
        if ((ins & 0x0F000000) == 0x0B000000 and ins >> 28 != 0xF) or (ins & 0x0FFFFFF0) == 0x012FFF30:
            uc.reg_write(UC_ARM_REG_R0, 0)          # a call: skipped, returns 0
            uc.reg_write(UC_ARM_REG_PC, addr + 4)

    def on_write(uc, _acc, addr, size, value, _u):
        if size == 4 and value == vptr:
            writes.add(addr)

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.hook_add(UC_HOOK_MEM_WRITE, on_write)
    try:
        mu.emu_start(fn, 0xA0000000)
    except UcError:
        pass
    out = {}
    for a in sorted(writes):
        raw = bytes(mu.mem_read(a, 24))
        mask = struct.unpack_from("<Q", raw, 8)[0]
        lamp = struct.unpack_from("<H", raw, 0x10)[0]
        if mask and not mask & (mask - 1) and lamp:
            out[mask] = lamp
    if not out:
        return None, "the cshot initializer at 0x%x ran but set no shot lamp" % fn
    return out, "read from %d cshot objects built by 0x%x" % (len(writes), fn)


# ---- output ---------------------------------------------------------------------------------
_NOT_PLAYFIELD = ("system/", "topper", "backpanel", "back_panel", "speaker", "cabinet", "front", "backbox")


#: PAD-1040: the cabinet's expression lights by their names: a blade pixel (King Kong names no side: 1-48 is the left
#: blade, as on the titles that do) and a speaker light (Batman 66: LEFT / RIGHT SPEAKER n, one ring each)
_BLADE = re.compile(r"^EXPRESSIVE LIGHTING(?: ([LR]))? (\d+)$")
_SPEAKER = re.compile(r"^(?:(LEFT|RIGHT) )?SPEAKER (\d+)$")
#: PAD-1328: Spike 3's names (each pixel three lamps, -R / -G / -B, folded into one RGB light by the drafter): Star Wars
#: 2025's blades `EXPRESSION LIGHTING L 1..48` / `R 49..96`; Fallout, Pokemon, Transformers and Walking Dead
#: Remastered's six cabinet strips `CABINET L-IN UPPER 1..24`, `L-IN LOWER 25..48`, `R-IN UPPER / LOWER 49..96`,
#: `L-OUT 97..120`, `R-OUT 121..144`; every one's speaker rings `SPEAKER L 1..20` / `SPEAKER R 1..20`
_BLADE3 = re.compile(r"^EXPRESSION LIGHTING ([LR]) (\d+)$")
_STRIP3 = re.compile(r"^CABINET ([LR])-(IN UPPER|IN LOWER|OUT) (\d+)$")
_SPEAKER3 = re.compile(r"^SPEAKER ([LR]) (\d+)$")
#: the cabinet drawing (the 0-300 x 0-600 a light show's patterns run over): the blades down its sides from the bottom
#: to CAB_BLADE_TOP, the speaker ring(s) in the backbox above them
CAB_BLADE_X = {"L": 12, "R": 288}
CAB_BLADE_TOP, CAB_BLADE_BOTTOM = 140, 600
CAB_RING = {"": (150, 70, 50), "L": (95, 70, 42), "R": (205, 70, 42)}
#: PAD-2677: a Spike 3 speaker panel has two speakers a side, a small one over a big one, each with its own ring: `SPEAKER
#: L 1..12` round the bottom one and 13..20 round the top one (Stern's own LED test places them so on every title), both
#: numbered counterclockwise from nine o'clock. (tier, side) -> (x, y, r); all above y 140, as the runtime wants them
CAB_TIER_RING = {("T", "L"): (95, 32, 19), ("B", "L"): (95, 95, 30), ("T", "R"): (205, 32, 19), ("B", "R"): (205, 95, 30)}
#: a ring's (first number, lights, the number at its top)
CAB_TIER_N = {"B": (1, 12, 10), "T": (13, 8, 19)}
#: PAD-1328: a Spike 3 cabinet's two strips a side: the inner one (UPPER + LOWER) and the outer one, each its own
#: run along the side (x: the runtime reads a light's side off it, < 150 left); numbered from the TOP down (UPPER holds
#: the first numbers), where the Spike 2 blades are numbered bottom up
CAB_STRIP_X = {("L", "IN"): 22, ("L", "OUT"): 4, ("R", "IN"): 278, ("R", "OUT"): 296}


def cabinet_role(name):
    """PAD-1040: ("blade" | "speaker", side "L"/"R"/"", number) for a cabinet expression light's name, else None."""
    m = _BLADE.match(name or "")
    if m:
        return "blade", m.group(1) or "", int(m.group(2))
    m = _SPEAKER.match(name or "")
    if m:
        return "speaker", (m.group(1) or "")[:1], int(m.group(2))
    m = _BLADE3.match(name or "")                       # PAD-1328: Spike 3's
    if m:
        return "blade", m.group(1), int(m.group(2))
    m = _STRIP3.match(name or "")
    if m:
        return "blade", m.group(1), int(m.group(3))
    m = _SPEAKER3.match(name or "")
    if m:
        return "speaker", m.group(1), int(m.group(2))
    return None


def speaker_tier(name):
    """PAD-2677: "T" / "B" for a light round a Spike 3 cabinet's top / bottom speaker, "" for any other light."""
    m = _SPEAKER3.match(name or "")
    return next((t for t, (n0, n, _top) in CAB_TIER_N.items() if n0 <= int(m.group(2)) < n0 + n), "") if m else ""


def tier_place(name):
    """PAD-2677: a tiered speaker light's place on its ring, clockwise from the top (0 the top light), None for others."""
    tier = speaker_tier(name)
    if not tier:
        return None
    _n0, n, top = CAB_TIER_N[tier]
    return (top - int(_SPEAKER3.match(name).group(2))) % n


def tier_u(name):
    """PAD-2677: :func:`tier_place` as the place along its ring the patterns run over (0..999), None for others."""
    i = tier_place(name)
    return None if i is None else int((i + 0.5) * 1000 / CAB_TIER_N[speaker_tier(name)][1])


def cabinet_strip(name):
    """PAD-1328: which of a Spike 3 cabinet's strips a blade light is on ("IN" / "OUT"), "" for a plain blade."""
    m = _STRIP3.match(name or "")
    return ("IN" if m.group(2).startswith("IN") else "OUT") if m else ""


def playfield_image(t):
    """The picture a title draws its playfield inserts on: Godzilla's is "playfield", but each
    title names its own ("Test/beatles_playfield", "TestMode/Rodeo_LE_Service_Playfield_...").
    The picture whose name says playfield with the most lights; else the busiest picture that
    is not the cabinet, the speaker panel, a topper or a back panel; else "" (Deadpool LE draws
    its playfield lights on no picture)."""
    count = {}
    for d in t["lights"]:
        if d:
            count[d["image"]] = count.get(d["image"], 0) + 1
    named = [i for i in count if "playfield" in i.lower()]
    if named:
        return max(named, key=lambda i: count[i])
    rest = [i for i in count if i and not any(w in i.lower() for w in _NOT_PLAYFIELD)]
    if rest:
        return max(rest, key=lambda i: count[i])
    return ""


def inserts(elf, image=None):
    """[{lamp, name, lights (R,G,B order), shot mask, group, index, x, y}] for every lamp drawn
    on `image` (None: the title's playfield picture, :func:`playfield_image`), plus how the
    shot masks were found."""
    t = find_tables(elf)
    if image is None:
        image = playfield_image(t)
    bits, how = shot_lamps(elf)
    by_lamp = {}
    for mask, lamp in (bits or {}).items():
        by_lamp[lamp] = by_lamp.get(lamp, 0) | mask
    return inserts_of(t["lights"], t["lamps"], image, by_lamp), how, t


def inserts_of(lights, lamps, image, by_lamp=None):
    """The inserts of *lamps* (``[{lamp, kind, lights}]``) whose *lights* (light id -> ``{name, image, group, index,
    x, y}``, None for none) are drawn on *image*: an RGB fixture's three channels by their -R/-G/-B names, a
    one-light lamp as it is, the cabinet's expression lights left out. *by_lamp*: lamp -> shot mask. PAD-1607: the
    Spike 3 reader (tools/spike3_emu/s3port.py ``inserts_a64``) gives its own 64-bit tables."""
    by_lamp = by_lamp or {}
    out = []
    order = {"R": 0, "G": 1, "B": 2}
    by_stem = {}
    for l in lamps:
        ids = [i for i in l["lights"] if 0 < i < len(lights)]
        if not ids:
            continue
        devs = [lights[i] for i in ids]
        if not all(d["image"] == image for d in devs):
            continue
        if len(ids) == 3:
            if sorted(_suffix(d["name"]) or "" for d in devs) != ["B", "G", "R"]:
                continue
            ids = sorted(ids, key=lambda i: order[_suffix(lights[i]["name"])])
        elif len(ids) != 1:
            continue
        name = _stem(lights[ids[0]]["name"])
        if cabinet_role(name):              # PAD-1040: the cabinet's expression lights are `cablamp` lines
            continue
        d0 = lights[ids[0]]
        suf = _suffix(d0["name"]) if len(ids) == 1 else None
        if suf and name in by_stem:
            # one channel of a fixture the game keeps as one lamp per colour (BUILDING FIRE
            # LEFT 1-R and -G): the channels join the fixture's line, at their colour's place
            ins = by_stem[name]
            ins["lights"][order[suf]] = ids[0]
            ins["lamps"].append(l["lamp"])
            ins["shot"] |= by_lamp.get(l["lamp"], 0)
            continue
        if suf:
            rgb = [0, 0, 0]
            rgb[order[suf]] = ids[0]
            ids = rgb
        ins = dict(lamp=l["lamp"], lamps=[l["lamp"]], name=name, lights=ids, shot=by_lamp.get(l["lamp"], 0),
                   group=d0["group"], index=d0["index"], x=d0["x"], y=d0["y"])
        if suf:
            by_stem[name] = ins
        out.append(ins)
    return out


def cabinet(elf, t=None):
    """PAD-1040: the cabinet's expression lights, [{lamp, name, lights (R,G,B order, or one), role, side, n, group,
    index, x, y}], each placed on the cabinet drawing: a blade's pixels bottom up along its side (a title that names
    no side splits at the middle number), a speaker ring's round from the top, clockwise."""
    t = t or find_tables(elf)
    lights, order, out = t["lights"], {"R": 0, "G": 1, "B": 2}, []
    for l in t["lamps"]:
        ids = [i for i in l["lights"] if 0 < i < len(lights)]
        if len(ids) not in (1, 3):
            continue
        name = _stem(lights[ids[0]]["name"])
        role = cabinet_role(name)
        if not role or any(_stem(lights[i]["name"]) != name for i in ids):
            continue
        if len(ids) == 3:
            if sorted(_suffix(lights[i]["name"]) or "" for i in ids) != ["B", "G", "R"]:
                continue
            ids = sorted(ids, key=lambda i: order[_suffix(lights[i]["name"])])
        d0 = lights[ids[0]]
        out.append(dict(lamp=l["lamp"], name=name, lights=ids, role=role[0], side=role[1], n=role[2],
                        group=d0["group"], index=d0["index"], x=0, y=0))
    return place_cabinet(out)


def cabinet_from_port(lamps):
    """PAD-1040: :func:`cabinet` for a build whose tables this module does not read (the newer generation's light
    table, Rush LE 1.18): its port's own cabinet `lamp` lines, ``[(name, (r, g, b))]``, placed the same way."""
    out = []
    for name, ids in lamps:
        role = cabinet_role(name)
        if role:
            out.append(dict(lamp=0, name=name, lights=[i for i in ids if i] if sum(1 for i in ids if i) == 1
                            else list(ids), role=role[0], side=role[1], n=role[2], group=-1, index=-1, x=0, y=0))
    return place_cabinet(out)


def place_cabinet(out):
    """PAD-1040: each cabinet light's place on the cabinet drawing (x, y) and along its strip (u), in place."""
    blades = [c for c in out if c["role"] == "blade"]
    if blades and not any(c["side"] for c in blades):
        half = max(c["n"] for c in blades) // 2
        for c in blades:
            c["side"] = "L" if c["n"] <= half else "R"
    # the backbox's two speakers, a ring of lights round each: a title that numbers them 1..23 with no side has the
    # first half round the left speaker and the rest round the right (Batman 66 names LEFT / RIGHT itself)
    speakers = sorted((c for c in out if c["role"] == "speaker"), key=lambda c: c["n"])
    if len(speakers) > 1 and not any(c["side"] for c in speakers):
        for i, c in enumerate(speakers):
            c["side"] = "L" if i < (len(speakers) + 1) // 2 else "R"
    for c in out:
        c.setdefault("strip", cabinet_strip(c["name"]) if c["role"] == "blade" else "")
        c["tier"] = speaker_tier(c["name"]) if c["role"] == "speaker" else ""
        if c["tier"]:                                   # PAD-2677: one of a side's two rings
            cx, cy, r = CAB_TIER_RING[(c["tier"], c["side"])]
            a = 2 * math.pi * tier_place(c["name"]) / CAB_TIER_N[c["tier"]][1]
            c["u"], c["x"], c["y"] = tier_u(c["name"]), round(cx + r * math.sin(a)), round(cy - r * math.cos(a))
    for role in ("blade", "speaker"):
        for side in ("", "L", "R"):
          for strip in ("", "IN", "OUT"):
            row = sorted((c for c in out if c["role"] == role and c["side"] == side and c["strip"] == strip
                          and not c["tier"]),
                         key=lambda c: c["n"])
            if strip:                                   # PAD-1328: a Spike 3 strip is numbered from the top down
                row.reverse()
            for i, c in enumerate(row):
                c["u"] = int((i + 0.5) * 1000 / len(row))
                if role == "blade":
                    c["x"] = CAB_STRIP_X[(side, strip)] if strip else CAB_BLADE_X.get(side, 150)
                    c["y"] = CAB_BLADE_BOTTOM - round((i + 0.5) * (CAB_BLADE_BOTTOM - CAB_BLADE_TOP) / len(row))
                else:
                    cx, cy, r = CAB_RING.get(side, CAB_RING[""])
                    a = 2 * math.pi * i / len(row)
                    c["x"], c["y"] = round(cx + r * math.sin(a)), round(cy - r * math.cos(a))
    return out


def cabinet_line(c):
    """PAD-1040: one port line: `cablamp <lights> <u> <name>  # where it is, on the cabinet drawing`."""
    where = ("lamp %d, I/O group %d index %d, " % (c["lamp"], c["group"], c["index"])) if c["group"] >= 0 else ""
    return "cablamp %-12s %-3d %s  # %sat %d,%d, %s" % (
        ",".join(map(str, c["lights"])), c["u"], c["name"], where, c["x"], c["y"],
        ("%s %s" % (c["role"], c["side"]) if c["side"] else c["role"]) + (" %s" % c["strip"].lower()
                                                                           if c.get("strip") else "")
        + {"T": " top", "B": " bottom"}.get(c.get("tier"), ""))


def cabinet_lines(elf, t=None, cab=None):
    """PAD-1040: the port's `cablamp` lines (none on a title with no expression lights); *cab* a list already read
    (:func:`cabinet_from_port`)."""
    cab = cabinet(elf, t) if cab is None else cab
    if not cab:
        return added_cabinet_lines(elf, t) if elf is not None else []      # PAD-1448
    return ["# ---- cabinet: cablamp <light ids R,G,B | one> <u> <name> - the expression lights, read by lamp_map.py ----",
            "# %d blade pixel(s), %d speaker light(s), placed on the cabinet drawing (PAD-1040)"
            % (sum(c["role"] == "blade" for c in cab), sum(c["role"] == "speaker" for c in cab))] + \
        [cabinet_line(c) for c in cab]


# ---- PAD-1448: cabinet lights a card adds, on a title that names none -------------------------------------------
#: Friday (Pinside): "add speaker light effects to stern games that don't have them ... stranger things or Munsters".
#: Those titles (31 ports: no `cablamp` line) still list node 2, "Cabinet Lights" (the 520-8511-00 board Stern's
#: Expression Lighting kit and the game-driven speaker kits hang off), as device group 1, with nothing on it: a fitted
#: board is registered and never sent a light. The runtime gives the game lights of its own there (addcab.cfg),
#: appended to the game's light and device tables before its static initialisers copy their counts, so the game itself
#: configures and refreshes the board (emulator: Stranger Things LE 1.13 then sends node 2 exactly what Godzilla LE
#: sends its speaker board). docs/plans/pad1448_added_cabinet_lights.md.
ADDCAB_GROUP = 1
#: the most channels the runtime adds (pad_mode_runtime.c ADDCAB_MAX): two 48-pixel blades and 24 speaker lights
ADDCAB_CHANNELS = 3 * (96 + 24)
#: what the Expression lights tab offers: speaker lights (Godzilla's 23: the left ring 12, the right 11) and blades
#: (pixels a side)
ADDCAB_SPEAKERS_DEFAULT, ADDCAB_SPEAKERS_MAX = 23, 24
ADDCAB_BLADES_MAX = 48
_LDR_SELF = 0xE5900000      # ldr rA, [rA]  (| A << 16 | A << 12)
_STR_TO = 0xE5800000        # str rA, [rB]  (| B << 16 | A << 12)


def _pair_at(w, k, rd=None):
    """(value, register) of a movw at word k and its movt within the next 4 words, or (None, None)."""
    lo = _movw(w[k], rd)
    if lo is None:
        return None, None
    r = (w[k] >> 12) & 15
    for j in range(k + 1, min(k + 5, len(w))):
        hi = _movt(w[j], r)
        if hi is not None:
            return lo | (hi << 16), r
    return None, None


def count_const(elf, cnt):
    """The read-only word a static initialiser copies into the count global *cnt* (`movw/movt rA,#const;
    movw/movt rB,#cnt; ldr rA,[rA]; str rA,[rB]`), or None. Stranger Things LE 1.13: 0x5dc620 -> 0x891370."""
    if not cnt:
        return None
    w = elf.words
    lo = cnt & 0xFFFF
    for k in range(len(w) - 8):
        if _movw(w[k]) != lo:
            continue
        v, rb = _pair_at(w, k)
        if v != cnt:
            continue
        for j in range(max(1, k - 5), min(len(w), k + 8)):
            if (w[j] & 0xFFF00FFF) != _STR_TO or (w[j] >> 16) & 15 != rb:
                continue
            ra = (w[j] >> 12) & 15
            if ra == rb or w[j - 1] != (_LDR_SELF | ra << 16 | ra << 12):
                continue
            for i in range(max(0, k - 6), j - 1):
                c, _r = _pair_at(w, i, ra)
                if c is not None and c != cnt and elf.off(c) is not None:
                    return c
    return None


def added_cabinet_anchor(elf, t=None):
    """PAD-1448: what the runtime needs to add cabinet lights to this build: {light_ptr, dev_ptr, light_const,
    dev_const, lights, devices, clone, clone_name, slot, group, why}; ``why`` says why not, when it cannot."""
    try:
        t = t or find_tables(elf)
    except SystemExit as e:
        return dict(why=str(e))
    lt, dt = t["light_tab"], t["dev_tab"]
    lp = [a for a in _accessors(elf, 0xE0830180) if elf.u32(a[0]) == lt and a[1]]
    dp = [a for a in _accessors(elf, 0xE0830200) if elf.u32(a[0]) == dt and a[1]]
    if not lp or not dp:
        return dict(why="the light or device table is not reached through one pointer and count")
    lc, dc = count_const(elf, lp[0][1]), count_const(elf, dp[0][1])
    if not lc or not dc:
        return dict(why="the light or device count is not copied from a constant at start-up")
    nl, nd = elf.u32(lc), elf.u32(dc)
    lights = t["lights"]
    if nl != len(lights):
        return dict(why="the light count constant (%s) is not the table's %d lights" % (nl, len(lights)))
    if any(d and d["group"] == ADDCAB_GROUP for d in lights[1:]):
        return dict(why="the game already has lights on group %d (node 2)" % ADDCAB_GROUP)
    rgb = {i for l in t["lamps"] if l["kind"] == 2 for i in l["lights"]}
    slot, strip, insert = 0, None, None
    for i in range(1, nl):
        o = elf.off(lt + 24 * i)
        s0c, dev, f10 = struct.unpack_from("<HHH", elf.b, o + 0x0C)
        slot = max(slot, s0c + 1)
        if lights[i]["cls"] != 3 or not 0 < dev < nd:
            continue
        if strip is None and f10 & 0x1000:
            strip = i
        if insert is None and i in rgb:
            insert = i
    clone = strip or insert
    if not clone:
        return dict(why="no LED light to copy")
    return dict(light_ptr=lp[0][0], dev_ptr=dp[0][0], light_const=lc, dev_const=dc, lights=nl, devices=nd,
                clone=clone, clone_name=lights[clone]["name"], slot=slot, group=ADDCAB_GROUP, why="")


def added_cabinet_lines(elf, t=None):
    """PAD-1448: the port's block for a title with no cabinet lights: the anchors a card's addcab.cfg adds lights
    with; a comment saying why not when this build cannot take them."""
    a = added_cabinet_anchor(elf, t)
    head = "# ---- added cabinet lights (PAD-1448): a card's addcab.cfg adds lights on the Cabinet Lights board, node 2 ----"
    if a.get("why"):
        return [head, "# not on this build: %s" % a["why"]]
    return [head,
            "data addcab_light_tab  0x%08x  # the light table's pointer (24-byte records)" % a["light_ptr"],
            "data addcab_dev_tab    0x%08x  # the device table's pointer (48-byte records)" % a["dev_ptr"],
            "data addcab_light_n    0x%08x  # the light count the game copies at start-up" % a["light_const"],
            "data addcab_dev_n      0x%08x  # the device count it copies" % a["dev_const"],
            "value addcab_lights    %d" % a["lights"],
            "value addcab_devices   %d" % a["devices"],
            "value addcab_clone     %d  # the LED light the added ones copy: %s" % (a["clone"], a["clone_name"]),
            "value addcab_slot      %d  # the first free light slot" % a["slot"],
            "value addcab_group     %d" % a["group"]]


def added_cabinet(lights0, speakers=ADDCAB_SPEAKERS_DEFAULT, blades=0):
    """PAD-1448: the added cabinet lights as :func:`cabinet` lists them, placed: the board's channels in order,
    each pixel three (G, R, B, the boards' order), the blades first (left bottom up, then right) and the speaker
    lights after (the left ring, then the right); light id = *lights0* + channel."""
    out, ch = [], 0
    names = ["EXPRESSIVE LIGHTING L %d" % n for n in range(1, blades + 1)] + \
            ["EXPRESSIVE LIGHTING R %d" % n for n in range(blades + 1, 2 * blades + 1)] + \
            ["SPEAKER %d" % n for n in range(1, speakers + 1)]
    for name in names:
        role = cabinet_role(name)
        out.append(dict(lamp=0, name=name, lights=[lights0 + ch + 1, lights0 + ch, lights0 + ch + 2], role=role[0],
                        side=role[1], n=role[2], group=ADDCAB_GROUP, index=ch, x=0, y=0, channel=ch))
        ch += 3
    return place_cabinet(out)


def added_cabinet_cfg(cab):
    """PAD-1448: addcab.cfg for :func:`added_cabinet`'s list: `channels N`, then `fixture <channel> <u> <x> <y>
    <name>` a pixel (pad_mode_runtime.c addcab_arm)."""
    n = max((c["channel"] + 3 for c in cab), default=0)
    return "\n".join(["# addcab v1 - PAD-1448: cabinet lights added on the Cabinet Lights board (node 2)",
                      "channels %d" % n] +
                      ["fixture %d %d %d %d %s" % (c["channel"], c["u"], c["x"], c["y"], c["name"]) for c in cab]) + "\n"


def lamp_line(ins):
    """One port line: `lamp <lights> <shot mask> <name>  # where it is`."""
    return "lamp %-12s %-14s %s  # lamp %s, I/O group %d index %d, at %d,%d" % (
        ",".join(map(str, ins["lights"])), "0x%x" % ins["shot"] if ins["shot"] else "0",
        ins["name"], "+".join(map(str, ins["lamps"])), ins["group"], ins["index"], ins["x"], ins["y"])


def port_lines(elf, image=None):
    ins, how, t = inserts(elf, image)
    if image is None:
        image = playfield_image(t)
    lines = ["# ---- lamps: lamp <light ids R,G,B | one> <shot mask> <name> - read by lamp_map.py ----",
             "# %d inserts on the %s picture; light table 0x%x, device table 0x%x, lamp table 0x%x (%d lamps)"
             % (len(ins), image, t["light_tab"], t["dev_tab"], t["lamp_tab"], t["lamp_count"]),
             "# shot masks: %s" % how]
    lines += [lamp_line(i) for i in ins]
    return lines + cabinet_lines(elf, t)


def parse_lamp(rest):
    """A `lamp` line's words after the key -> (lights tuple, mono, shot mask, name), or None.
    The runtime's own reading (pad_mode_runtime.c lamp_line): up to three ids joined by commas,
    a number, the name to the end of the line, a ` #` comment dropped."""
    m = re.match(r"\s*(\d+(?:\s*,\s*\d+){0,2})\s+(0[xX][0-9a-fA-F]+|\d+)\s+(.*)$", rest)
    if not m:
        return None
    ids = [int(x) for x in m.group(1).split(",")]
    name = re.split(r"\s+#", m.group(3), maxsplit=1)[0].strip()
    if not name or not any(ids):
        return None
    lights = tuple(ids + [0] * (3 - len(ids)))
    return lights, len(ids) == 1, int(m.group(2), 0), name
