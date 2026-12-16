# gdb Python script (PAD-2177): log every Discover pick the running Pokemon LE 0.88 game makes.
# Set in gdb before sourcing: $elftext = the ELF's .text VA (python reads it), PICKLOG = log path (env).
import gdb, os, re, time

LOG = open(os.environ.get("PICKLOG", "/tmp/picks.log"), "a", buffering=1)
TEXT_VA = int(os.environ["TEXT_VA"], 16)


def base():
    out = gdb.execute("info files", to_string=True)
    for line in out.splitlines():
        m = re.match(r"\s*0x([0-9a-f]+) - 0x([0-9a-f]+) is \.text\b", line)
        if m:
            return int(m.group(1), 16) - TEXT_VA
    raise RuntimeError("no .text in info files:\n" + out)


B = base()
LOG.write("# %s PIE base 0x%x\n" % (time.strftime("%T"), B))
state = {}
ROT = [0, 1, 3, 2] if os.environ.get("ROTATE") == "1" else []
ROTN = [0]


def reg(n):
    return int(gdb.parse_and_eval("$" + n)) & 0xFFFFFFFFFFFFFFFF


def u32(a):
    return int(gdb.parse_and_eval("*(unsigned int *)0x%x" % a)) & 0xFFFFFFFF


def u64(a):
    return int(gdb.parse_and_eval("*(unsigned long *)0x%x" % a)) & 0xFFFFFFFFFFFFFFFF


def cstr(a):
    if not a:
        return None
    return bytes(gdb.selected_inferior().read_memory(a, 48)).split(b"\0")[0].decode("latin1")


MAP = 0x33375e8                     # the species std::map (LE 0.88)


def species_name(dex):
    """What the game's own name lookup (0x5868f0, behind every "%s WAS CAUGHT!") gives for *dex*: a lower_bound
    on the map by the key at +0x20, the record's name at +0x30, else its "" fallback."""
    hdr = B + MAP + 8
    x, best = u64(B + MAP + 0x10), hdr
    while x:
        if dex <= u32(x + 0x20):
            best, x = x, u64(x + 0x10)
        else:
            x = u64(x + 0x18)
    if best == hdr or u32(best + 0x20) != dex:
        return ""
    return cstr(u64(best + 0x30))


class Bp(gdb.Breakpoint):
    def __init__(self, va, what):
        super().__init__("*0x%x" % (B + va), internal=True)
        self.what = what
        self.silent = True

    def stop(self):
        try:
            if self.what == "entry":
                state.clear()
                state["caller"] = reg("x30") - B
                state["skip"] = reg("x1") & 0xFFFFFFFF
            elif self.what == "biome":      # 0x592264: x19 = obj+0x74, w0 = player-1
                idx = reg("x0") & 0xFFFFFFFF
                if ROT:   # ROTATE=1: the player "travels" to the next biome before the pick reads it
                    nb = ROT[ROTN[0] % len(ROT)]; ROTN[0] += 1
                    gdb.execute("set *(unsigned int *)0x%x = %d" % (reg("x19") + 4 * idx, nb))
                state["player"] = idx + 1
                state["biome"] = u32(reg("x19") + 4 * idx)
            elif self.what == "rand":       # 0x592300: w0 = the roll; w1 total was in w22 before
                state["roll"] = reg("x0") & 0xFFFFFFFF
            elif self.what == "total":      # 0x5922fc (bl rand): w1 = total
                state["total"] = reg("x1") & 0xFFFFFFFF
            elif self.what == "ret":
                LOG.write("PICK %s biome=%s player=%s skip=%s total=%s roll=%s caller=0x%x -> %d\n" % (
                    time.strftime("%T"), state.get("biome"), state.get("player"), state.get("skip"),
                    state.get("total"), state.get("roll"), state.get("caller", 0), reg("x0") & 0xFFFFFFFF))
                if os.environ.get("NAMES") == "1":
                    got = reg("x0") & 0xFFFFFFFF
                    LOG.write("NAME %s dex %d -> %r (map holds %d; Ivysaur 2 -> %r)\n" % (
                        time.strftime("%T"), got, species_name(got), u64(B + MAP + 0x28), species_name(2)))
        except Exception as e:  # never stop the game
            LOG.write("ERR %s %r\n" % (self.what, e))
        return False


Bp(0x592240, "entry")
Bp(0x592264, "biome")
Bp(0x5922fc, "total")
Bp(0x59236c, "total")
Bp(0x592300, "rand")
Bp(0x592370, "rand")
Bp(0x592340, "ret")
class PropBp(gdb.Breakpoint):
    """PAD-2177 phase 2: a store into a player's property array at index >= 266 (the rows the card adds)."""
    def __init__(self, va, ireg, vreg):
        super().__init__("*0x%x" % (B + va), internal=True)
        self.va, self.ireg, self.vreg = va, ireg, vreg
        self.silent = True

    def stop(self):
        try:
            i = reg(self.ireg)
            if i >= 266:
                LOG.write("PROP %s store at 0x%x: property %d = %d\n" % (time.strftime("%T"), self.va, i, reg(self.vreg)))
        except Exception as e:
            LOG.write("ERR prop %r\n" % (e,))
        return False


class GetBp(gdb.Breakpoint):
    """PAD-2177 phase 2: the game's collection code asking for a property >= 266 (w1 at its bl to the getter)."""
    def __init__(self, va):
        super().__init__("*0x%x" % (B + va), internal=True)
        self.va = va
        self.silent = True

    def stop(self):
        try:
            i = reg("x1") & 0xFFFFFFFF
            if i >= 266:
                LOG.write("GET %s collection read at 0x%x: property %d\n" % (time.strftime("%T"), self.va, i))
        except Exception as e:
            LOG.write("ERR get %r\n" % (e,))
        return False


if os.environ.get("PROPS") == "1":
    for va, ir, vr in ((0x7d167c, "x2", "x0"), (0x7d1680, "x2", "x0"), (0x7d180c, "x2", "x19"),
                       (0x7d1a14, "x2", "x0"), (0x7d2b00, "x4", "x0"), (0x7d3bbc, "x26", "x20")):
        PropBp(va, ir, vr)
    for va in (0x5882ec, 0x588368, 0x588424, 0x588504, 0x5885a4, 0x588600, 0x5886b8, 0x5886cc, 0x5886e0,
               0x588720, 0x5c779c):
        GetBp(va)

class NameBp(gdb.Breakpoint):
    """PAD-2177 round 3: the name a catch text gets (the instruction after a bl to the lookup 0x5868f0: x0)."""
    def __init__(self, va):
        super().__init__("*0x%x" % (B + va), internal=True)
        self.va = va
        self.silent = True

    def stop(self):
        try:
            LOG.write("CAUGHTNAME %s at 0x%x: %r\n" % (time.strftime("%T"), self.va, cstr(reg("x0"))))
        except Exception as e:
            LOG.write("ERR name %r\n" % (e,))
        return False


if os.environ.get("NAMES") == "1":
    for va in (0x51976c, 0x51da2c, 0x52298c, 0x522a30, 0x522ce8, 0x52bf4c, 0x52c2fc, 0x58b910):
        NameBp(va + 4)

LOG.write("# breakpoints set\n")
gdb.execute("continue")
