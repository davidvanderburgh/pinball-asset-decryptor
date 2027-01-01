"""PAD-2039: modes made of blocks on a P-ROC Spooky game (Rick and Morty, Alice Cooper), Python 2.7.

Build (mkspkmodes.py) writes a blocks mode's program as ``pad/modes/<mode>.blk`` beside its ``.mode`` file, in the
lines tools/spooky_emu/modes/spkblocks.py describes (PB's words, tools/pb_modes/pbblocks.py, with the game's switches,
lamps, coils, sounds and modes by name). padmodes_proc.py loads one Program a mode and calls it at the game's
moments; the Program reaches the game only through its host (``Host``, over the runtime), so the tests drive it with a
stand-in game.
"""
import math
import mmap
import os
import struct
import sys
import time
import traceback

WORDS = ("start", "end", "shot", "anyshot", "switch", "every", "left", "played", "ballend", "drain", "timer", "combo",
         "startm", "endm", "addt", "sett", "setl", "mb", "save", "score", "set", "chg", "if", "gsnd", "lamp",
         "lampoff", "title", "coil", "log", "light", "unlight", "alloff", "fade", "show", "showoff", "sethits",
         "tstart", "tstop", "words", "hud", "ctr", "award", "panel", "snd", "music", "clip",
         "n", "v", "h", "sc", "tot", "sl", "b", "p", "tl", "cc", "cs", "o",
         "cmp", "and", "or", "not", "run", "can", "lit", "stock", "pl", "f",
         "pick", "fx", "gshow", "gauge", "prog", "mopen", "mclose", "pk", "place", "pass",
         "startn", "endn",                    # PAD-2240
         "logn",                              # PAD-2413
         "at",                                # PAD-2392: Try it: this block runs now
         "st", "ap", "hold", "hear", "duck",  # PAD-2367: a setting row, start_all's modes played; the ball, the game's sounds
         "vchg", "vdone", "vres", "vplay", "onadd", "flip",    # PAD-2369
         "drop",                              # PAD-2691
         "saver", "saveoff", "saved", "saveon",       # PAD-2743
         "dhit",                              # PAD-2789
         "dst")                               # PAD-2748
#: PAD-2133: bvars' resets: 0 each time the mode starts, 1 kept between runs, 2 saved (each player's), 3 saved_all
R_MODE, R_KEPT, R_SAVED, R_SAVED_ALL = 0, 1, 2, 3
WHEN_RUNNING, WHEN_IDLE, WHEN_ANY = 0, 1, 2
OWN_LAMP, OWN_LIT, OWN_SHOW, OWN_FX = "lamp", "lit", "show", "fx"
SHOWS = 8
#: the screen's text lines (as PB's): words, the line under the title, 3 counters, an award and its second line
LINE_WORDS, LINE_HUD, LINE_AWARD, LINE_AWARD_SUB = 0, 1, 5, 6
#: PAD-2369: the gauge's line where the screen takes text only (Alice Cooper's Unity player)
LINE_GAUGE = 7
#: a menu's choices on the screen at a time, and what a held one does (pbblocks.py MENU_HOLDS: lane, scoop, none)
MENU_ROWS, HOLD_NONE = 6, 2


class BadProgram(ValueError):
    pass


# ============================================================================ PAD-2392: Try it's watched build
class Watched(object):
    """One watched mode's file ``blk_<key>`` in the folder PAD_BLK_DIR (its layout: tools/jjp_emu/blk_rt.h): which of
    its blocks run, its values, and the wait before a block the helper (tools/blkwatch_core.py) asks for. Only the
    emulator sets PAD_BLK_DIR, and only Try it's build has the ids: a machine's modes do none of this."""

    HOLD_S = 2.0

    def __init__(self, folder, m, frozen=0):
        b = m["blocks"]
        self.n, key = b.watch
        self.nv, self.nt = len(b.var), len(b.t_end)
        self.at_vars = (64 + 4 * (self.n + self.nt) + 7) & ~7
        path = os.path.join(folder, "blk_" + key)
        if os.path.exists(path):
            os.remove(path)
        size = self.at_vars + 8 * self.nv
        with open(path, "w+b") as f:
            f.write(b"\0" * size)
            f.flush()
            os.chmod(path, 0o666)
            self.map = mmap.mmap(f.fileno(), size)
        self.hits, self.seq = [0] * self.n, 0
        self.put("<4I", 4, 1, self.n, self.nv, self.nt)
        self.say(m, 0, -1, 0.0)
        self.put("<I", 56, frozen)
        self.put("<I", 0, 0x424c4b57)

    def put(self, fmt, at, *v):
        struct.pack_into(fmt, self.map, at, *v)

    def word(self, k):
        return struct.unpack_from("<I", self.map, 4 * k)[0]

    def say(self, m, player, secs, now):
        """The mode's values, as they are now."""
        b = m["blocks"]
        left = [-1 if not t else max(0, min(0x7fffffff, int((t - now) * 1000))) for t in b.t_end[:self.nt]]
        if left:
            self.put("<%di" % len(left), 64 + 4 * self.n, *left)
        if self.nv:
            self.put("<%dq" % self.nv, self.at_vars,
                     *[max(-(1 << 63), min((1 << 63) - 1, int(v))) for v in b.var[:self.nv]])
        self.seq += 1
        self.put("<4I", 20, 1 if m.get("running") else 0, 0xffffffff if secs < 0 else secs, max(0, player),
                 self.seq & 0xffffffff)
        self.put("<I", 40, int(now * 1000) & 0xffffffff)

    def at(self, k):
        """Block *k* runs now -> whether the helper asked for a stop."""
        if not 0 <= k < self.n:
            return False
        self.hits[k] += 1
        self.put("<I", 64 + 4 * k, self.hits[k] & 0xffffffff)
        self.put("<I", 36, k)
        return self.word(12) == 1

    def hold(self, k, clock):
        """Held before block *k* till the helper lets it go on; with nobody there two seconds."""
        self.put("<I", 48, 0)
        self.put("<I", 52, k + 1)
        t0 = clock.time()
        while self.word(13) and 0 <= clock.time() - t0 < self.HOLD_S:
            clock.sleep(0.001)
        self.put("<I", 52, 0)


class WatchClock(object):
    """The ``time`` module of a watched run: its time() leaves out what the game stood still (the watch file's word 14,
    which the helper keeps), so the modes' clocks stand still with it."""

    def __init__(self, real, first):
        self.real, self.first, self.last = real, first, 0.0

    def __getattr__(self, name):
        return getattr(self.real, name)

    def time(self):
        t = self.real.time()                  # the clock first: a pause is added before the game goes on
        self.last = max(self.last, t - self.first.word(14) / 1000.0)
        return self.last


# ============================================================================ PAD-2133: saved progress, the store
class SavedStore(object):
    """tools/jjp_emu/padsaved.h in Python (the same file, the same rules): a blocks variable whose reset is "saved"
    (each player's) or "saved_all" (everyone's) kept over games and power cycles in pad_saved.progress, beside
    pad_settings.cfg.  One line a value, ``<owner> <key> <value>``; owner ``m`` (everyone's) or ``p1``..``p4`` (that
    player slot's).  Kept whole in memory and written whole (``.new``, synced, renamed) FLUSH seconds after the
    first change.  A changed value moves to the end; when the file would pass MAX bytes the lines at the front, the
    values longest unchanged, make room."""
    MAX = 16384
    KEY_MAX = 48
    FLUSH = 2.0

    def __init__(self, log=None):
        self.log = log or (lambda msg: None)
        self.path = None
        self.lines = []                    # "owner key value", oldest first
        self.dirty_at = None
        self.gen = 1                       # a clear's count: stamp()

    @classmethod
    def key_ok(cls, k):
        if not k or len(k) >= cls.KEY_MAX:
            return False
        return all(("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9") or c in "_.:-" for c in k)

    @staticmethod
    def owner(p):
        return "m" if p <= 0 else "p%d" % min(p, 99)

    def size(self):
        return sum(len(x) + 1 for x in self.lines)

    def load(self, path):
        """The store's file, read once: how many values it holds (-1: none yet)."""
        self.path, self.lines, self.dirty_at = path, [], None
        try:
            with open(path, "rb") as f:
                raw = f.read(self.MAX)
        except (IOError, OSError):
            self.log("saved progress: nothing saved yet (%s)" % path)
            return -1
        text = raw.decode("ascii", "replace")
        if text and not text.endswith("\n"):          # a torn last line: dropped
            text = text[:text.rfind("\n") + 1]
        n = text.count("\n")
        self.lines = [x for x in text.split("\n")[:n] if x]
        self.log("saved progress: %d values read from %s" % (n, path))
        return n

    def _find(self, o, key):
        head = "%s %s " % (o, key)
        for i, ln in enumerate(self.lines):
            if ln.startswith(head):
                v = ln.rsplit(" ", 1)[-1]
                w = v[1:] if v.startswith("-") else v
                if w.isdigit() and len(ln) > len(head) and " " not in ln[len(head):]:
                    return i, int(v)
        return -1, None

    def get(self, key, p, dflt=0):
        """Player p's (0: everyone's) value of key, or dflt."""
        if self.path is None or not self.key_ok(key):
            return dflt
        _i, v = self._find(self.owner(p), key)
        return dflt if v is None else v

    def put(self, key, p, v, now=None):
        """Player p's (0: everyone's) key is v from now: written FLUSH seconds after the first change."""
        if self.path is None or not self.key_ok(key):
            return
        o, v = self.owner(p), int(v)
        _i, was = self._find(o, key)
        if was == v:
            return
        head = "%s %s " % (o, key)
        line = "%s%d" % (head, v)
        self.lines = [x for x in self.lines if not x.startswith(head)]
        while self.lines and self.size() + len(line) + 1 > self.MAX:
            self.lines.pop(0)
        self.lines.append(line)
        if self.dirty_at is None:
            self.dirty_at = time.time() if now is None else now

    def flush(self, why):
        self.dirty_at = None
        if self.path is None:
            return
        d = os.path.dirname(self.path)
        tmp = self.path + ".new"
        try:
            if d and not os.path.isdir(d):
                os.makedirs(d)
            with open(tmp, "wb") as f:
                f.write("".join(x + "\n" for x in self.lines).encode("ascii"))
                f.flush()
                os.fsync(f.fileno())
            os.rename(tmp, self.path)
        except (IOError, OSError) as e:
            self.log("saved progress: FAIL - %s cannot be written (%s); the changes are lost at power-off"
                     % (self.path, e))
            return
        try:
            fd = os.open(d or ".", os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except (IOError, OSError, AttributeError):
            pass
        self.log("saved progress: written (%d values, %s)" % (len(self.lines), why))

    def clear(self, why):
        """Every value gone (the Saved Progress row read Clear), written at once."""
        self.lines = []
        self.gen += 1
        self.flush(why)

    def stamp(self):
        return self.gen

    def tick(self, now=None):
        now = time.time() if now is None else now
        if self.dirty_at is not None and now - self.dirty_at >= self.FLUSH:
            self.flush("changed")


def untext(tok):
    """A text word (``'`` and the text, percent-encoded UTF-8) -> the text."""
    if not tok.startswith("'"):
        raise BadProgram("not a text: %r" % tok)
    s, raw, i = tok[1:], bytearray(), 0
    while i < len(s):
        if s[i] == "%" and i + 3 <= len(s):
            try:
                raw.append(int(s[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        raw.extend(s[i].encode("utf-8") if ord(s[i]) > 127 else bytearray([ord(s[i])]))
        i += 1
    out = bytes(raw)
    return out if str is bytes else out.decode("utf-8", "replace")


def commas(v):
    return "{:,}".format(int(v))


def with_number(text, has, v):
    """PB's pb_num: the text, and the value after it when the block has one."""
    if not has:
        return text
    return "%s %s" % (text, commas(v)) if text else commas(v)


def tri(t):
    t -= math.floor(t)
    return 1.0 - abs(2.0 * t - 1.0)


def mix(a, b, f):
    f = max(0.0, min(1.0, f))
    out = 0
    for sh in (16, 8, 0):
        ca, cb = (a >> sh) & 255, (b >> sh) & 255
        out |= (int(ca + (cb - ca) * f) & 255) << sh
    return out


# ============================================================================ reading
class _Toks(object):
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def word(self):
        if self.i >= len(self.t):
            raise BadProgram("the line ends too soon")
        w = self.t[self.i]
        self.i += 1
        return w

    def int(self):
        w = self.word()
        try:
            return int(w)
        except ValueError:
            raise BadProgram("not a number: %r" % w)

    def text(self):
        return untext(self.word())


def _val(x):
    w = x.word()
    if w == "n":
        return ("n", x.int())
    if w in ("v", "h", "tl", "cs", "pk", "st", "vres"):
        return (w, x.int())
    if w in ("sc", "tot", "sl", "b", "p", "cc", "ap"):
        return (w,)
    if w == "o":
        return ("o", x.int(), _val(x), _val(x))
    raise BadProgram("not a value: %r" % w)


def _cond(x):
    w = x.word()
    if w == "cmp":
        return ("cmp", x.int(), _val(x), _val(x))
    if w in ("and", "or"):
        return (w, _cond(x), _cond(x))
    if w == "not":
        return ("not", _cond(x))
    if w in ("run", "can", "lit", "stock", "f", "vplay", "saveon"):
        return (w,)
    if w == "pl":
        return ("pl", x.int())
    if w == "dst":                            # PAD-2748: are drop targets up (0), partly down (1) or down (2):
        # which, how many switches, then each: switch, made = down?
        want, n = x.int(), x.int()
        return (w, want, [(x.int(), x.int()) for _ in range(n)])
    raise BadProgram("not a condition: %r" % w)


def _has(x):
    has = x.int()
    return has, _val(x)


def _stmt(x):
    w = x.word()
    if w == "at":                             # PAD-2392: the next block's id, in a watched build only
        return (w, x.int())
    if w in ("startm", "endm", "unlight", "alloff", "pass", "saveoff"):
        return (w,)
    if w in ("addt", "sett", "setl", "score", "prog"):
        return (w, _val(x))
    if w in ("mb", "coil", "tstop", "showoff", "save", "gsnd", "lampoff", "panel", "snd", "music", "hold", "hear",
             "duck", "mopen", "mclose", "clip", "flip", "fx", "gshow"):    # PAD-2369: the last six
        n = 2 if w in ("mb", "coil", "clip") else 1
        return (w,) + tuple(x.int() for _ in range(n))
    if w == "drop":                           # PAD-2691: up?, how many coils, then each: coil, made = down?, its switches
        up, n = x.int(), x.int()
        return (w, up, [(x.int(), x.int(), [x.int() for _ in range(x.int())]) for _ in range(n)])
    if w in ("set", "chg", "sethits", "tstart"):
        return (w, x.int(), _val(x))
    if w == "if":
        return ("if", _cond(x), _body(x), _body(x))
    if w == "saver":                          # PAD-2743: seconds, flash ms, grace ms, manual, keep, at most, its lamps
        return (w,) + tuple(x.int() for _ in range(6)) + ([x.int() for _ in range(max(0, min(8, x.int())))],)
    if w == "lamp":
        return ("lamp", x.int(), x.int(), x.int())
    if w == "light":
        return ("light", x.int(), x.int(), x.int(), x.int())
    if w == "fade":
        return ("fade", x.int(), x.int(), x.int())
    if w in ("title", "hud"):
        t = x.text()
        has, v = _has(x)
        return (w, t, has, v)
    if w == "words":
        t = x.text()
        has, v = _has(x)
        return ("words", t, has, v, x.int())
    if w == "log":
        return ("log", x.text())
    if w in ("logn", "onadd"):                # PAD-2413: a number, by its name; PAD-2369: an online count
        t = x.text()
        return (w, t, _val(x))
    if w == "gauge":                          # PAD-2369: pips, colour, how many are lit
        return ("gauge", x.int(), x.int(), _val(x))
    if w in ("startn", "endn"):               # PAD-2240: another of your modes, by its file's name
        return (w, x.text())
    if w == "ctr":
        return ("ctr", x.int(), x.text(), _val(x))
    if w == "award":
        t = x.text()
        has, v = _has(x)
        return ("award", t, has, v, x.text(), x.int())
    if w == "show":
        s, fx, c1, c2, ms, size, n = [x.int() for _ in range(7)]
        return ("show", s, fx, c1, c2, ms, size, [x.int() for _ in range(n)])
    raise BadProgram("a block this runtime does not play: %r" % w)


def _body(x):
    n = x.int()
    if n < 0 or n > 4096:
        raise BadProgram("a body of %d blocks" % n)
    return [_stmt(x) for _ in range(n)]


def _hat(x):
    w = x.word()
    if w in ("start", "end", "anyshot", "ballend", "drain", "vdone"):
        return (w,)
    if w == "vchg":                           # PAD-2369: variable, 0 any change / 1 became, the value, when
        return (w, x.int(), x.int(), x.int(), x.int())
    if w in ("switch", "every", "left", "timer", "place", "pick", "saved"):
        return (w, x.int())
    if w in ("shot", "played"):
        return (w, x.int(), x.int())
    if w == "dhit":                           # PAD-2789: when, how many switches, then each: switch, made = down?
        when, n = x.int(), x.int()
        return (w, when, [(x.int(), x.int()) for _ in range(n)])
    if w == "combo":
        c, ms, when, n = x.int(), x.int(), x.int(), x.int()
        steps = []
        for _ in range(n):
            k = x.int()
            steps.append([x.int() for _ in range(k)])
        return ("combo", c, ms, when, steps)
    raise BadProgram("a When block this runtime does not play: %r" % w)


# ============================================================================ the program
def div0(a, b):
    """a / b as the C divides: the fraction dropped toward zero, 0 for a 0 divisor (whole numbers all the way: a
    float loses the low bits of a big one)."""
    if not b:
        return 0
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def shl0(a, b):
    """a << b in 64 signed bits: what falls off the top is gone, and a count outside 0 to 63 gives 0."""
    if not 0 <= b <= 63:
        return 0
    v = (a << b) & 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v >> 63 else v


def arith(op, a, c):
    """An o value: op is its place in pbblocks.py's ARITH (4 to 9, the bits: PAD-2267)."""
    if op == 3:
        return div0(a, c)
    if op == 8:
        return shl0(a, c)
    if op == 9:
        return a >> c if 0 <= c <= 63 else 0
    return (a + c if op == 0 else a - c if op == 1 else a * c if op == 2 else a & c if op == 4 else
            a | c if op == 5 else a ^ c if op == 6 else a & ~c if op == 7 else 0)


class Program(object):
    """One mode's blocks: what it says (from its .blk) and where it is."""

    def __init__(self, text, name="mode"):
        self.name = name
        self.kept, self.ntimers, self.files, self.stock = [], 0, [], []
        self.start = []                       # PAD-2266: where each variable starts (bstart; none: 0)
        self.watch = None                     # PAD-2392: (blocks, the watch file's name) in Try it's build
        self.reset, self.skey = [], {}        # PAD-2133: each variable's 0-3 (R_*); a saved one's key (bsave)
        self.sv_p, self.sv_stamp, self.sv_last = -9, 0, {}
        self.names = {"bsw": [], "blamp": [], "bcoil": [], "bsnd": [], "bgm": [], "bset": [], "bgshow": []}
        self.scripts = []
        self.gshows = {}                          # PAD-2369: the game's own light shows running: name -> its stop
        self.xy, self.gi, self.fxt = [], [], []   # PAD-2369: (lamp, x, y) of the placed lamps; the general lighting;
        #                                       the drawn shows: (repeat, [step]), a step fx ms a b x y rate gi blend
        self.menus, self.buttons = [], []     # PAD-2369: bmenu; bbuttons (left, right, action: places in bsw)
        for n, line in enumerate(text.splitlines()):
            toks = line.split()
            if not toks or toks[0].startswith("#"):
                continue
            x = _Toks(toks[1:])
            try:
                if toks[0] == "bvars":
                    self.reset = [int(w) if w in ("0", "1", "2", "3") else R_KEPT for w in toks[1:]]
                    self.kept = [r != R_MODE for r in self.reset]
                elif toks[0] == "bwatch":                # PAD-2392
                    n = x.int()
                    k = x.word() if x.i < len(x.t) else ""
                    if 0 < n <= 65536 and SavedStore.key_ok(k):
                        self.watch = (n, k)
                elif toks[0] == "bstart":                # PAD-2266: where each variable starts
                    self.start = [x.int() for _w in toks[1:]]
                elif toks[0] == "bsave":                 # PAD-2133: <variable> <key>
                    i = x.int()
                    k = x.word() if x.i < len(x.t) else ""
                    if not SavedStore.key_ok(k) or i < 0 or x.i != len(x.t):
                        raise BadProgram("bsave wants <variable> <key>")
                    self.skey[i] = k
                elif toks[0] == "btimers":
                    self.ntimers = x.int()
                elif toks[0] == "bfile":
                    self.files.append(x.text())
                elif toks[0] in self.names:
                    self.names[toks[0]] = [untext(w) for w in toks[1:]]
                elif toks[0] == "bstock":
                    self.stock = [int(w) for w in toks[1:]]
                elif toks[0] == "bxy":                   # PAD-2369: the lamps' places: <x> <y> <name> each
                    while x.i < len(x.t):
                        at = (x.int(), x.int())
                        self.xy.append((self.lamp_at(x.text()),) + at)
                elif toks[0] == "bgi":
                    while x.i < len(x.t):
                        self.gi.append(self.lamp_at(x.text()))
                elif toks[0] == "bfx":                   # <repeat> <n>, then n steps of 9 numbers
                    rep = x.int()
                    self.fxt.append((rep, [tuple(x.int() for _ in range(9)) for _ in range(x.int())]))
                elif toks[0] == "bbuttons":              # PAD-2369
                    self.buttons = [x.int() for _ in range(3)]
                elif toks[0] == "bmenu":
                    hold, sel, secs, rgb, k = [x.int() for _ in range(5)]
                    title = x.text()
                    self.menus.append({"hold": hold, "sel": sel, "secs": secs, "rgb": rgb, "title": title,
                                       "items": [x.text() for _ in range(k)]})
                elif toks[0] == "bs":
                    hat = _hat(x)
                    body = _body(x)
                    if x.i != len(x.t):
                        raise BadProgram("%d words left over" % (len(x.t) - x.i))
                    self.scripts.append((hat, body))
                else:
                    raise BadProgram("an unknown line %r" % toks[0])
            except BadProgram as e:
                raise BadProgram("line %d: %s" % (n + 1, e))
        self.watching = any(h[0] == "vchg" for h, _b in self.scripts)      # PAD-2369
        self.ncombos = 1 + max([h[1] for h, _b in self.scripts if h[0] == "combo"] or [-1])
        self.clear_game()

    # ------------------------------------------------------------ state
    def start_of(self, i):
        """PAD-2266: where variable *i* starts."""
        return self.start[i] if i < len(self.start) else 0

    def clear_game(self):
        """A new game: every variable where it starts, nothing lit, no timer, nothing held."""
        self.var = [self.start_of(i) for i in range(len(self.kept))]
        self.sv_p = -9                        # PAD-2133: its saved values read again
        self.t_end = [0.0] * self.ntimers
        self.cstep, self.cat, self.chain = [0] * self.ncombos, [0.0] * self.ncombos, 0
        self.lit = None                       # (switch, lamp, rgb, blink)
        self.shows = {}                       # s -> {fx, c1, c2, ms, size, ids, t0, run}
        self.fx = None                        # PAD-2369: the drawn show running (DrawnShow)
        self.held = {}                        # lamp -> {owner, run, rgb, blink, fade}
        self.painted = {}
        self.hits = {}
        self.every_next = {}
        self.left_done = set()
        self.lines = {}
        self.award_until = 0.0
        self.prog = None
        self.panel_on = True
        self.ending = False
        self.depth = 0
        # PAD-2369: the variables as the last look found them, each menu's last pick, the last video mode's result
        # (won, score, paid), and whether this mode has the flippers off
        self.last = list(self.var)
        self.picked = [0] * len(self.menus)
        self.vres = (0, 0, 0)
        self.flip_off = False

    def name_of(self, table, i):
        lst = self.names[table]
        return lst[i] if 0 <= i < len(lst) else None

    def lamp_at(self, name):
        """PAD-2369: a drawn show's lamp, by name -> its place in the name table (added when no block names it)."""
        lst = self.names["blamp"]
        if name not in lst:
            lst.append(name)
        return lst.index(name)

    def switch_names(self):
        return list(self.names["bsw"])

    def any_switch(self):
        return any(h[0] == "switch" for h, _b in self.scripts)


# ============================================================================ PAD-2369: a drawn light show
# tools/jjp_emu/blkshow.h in Python: the same patterns, to the number (tests/test_pad2369_blocks_everywhere.py)
(FX_BURST, FX_IMPLODE, FX_SWEEP_UP, FX_SWEEP_DOWN, FX_SWEEP_LR, FX_SWEEP_RL, FX_SPIN, FX_RAINBOW, FX_STROBE,
 FX_SPARKLE, FX_FIRE, FX_PULSE, FX_CHASE_RING, FX_FADE_OUT, FX_BOLTS, FX_SPIRAL_OUT, FX_SPIRAL_IN, FX_RIPPLE,
 FX_BOUNCE, FX_FADE_IN, FX_SOLID) = range(21)


def fx_mix(a, b, f):
    f = max(0, min(256, f))
    out = 0
    for sh in (16, 8, 0):
        ca, d = (a >> sh) & 255, ((b >> sh) & 255) - ((a >> sh) & 255)
        out |= (ca + (d * f // 256 if d >= 0 else -(-d * f // 256))) << sh
    return out


def fx_hue(h):
    i, f = divmod(h % 1536, 256)
    r, g, b = ((255, f, 0), (255 - f, 255, 0), (0, 255, f), (0, 255 - f, 255), (f, 0, 255), (255, 0, 255 - f))[i]
    return r << 16 | g << 8 | b


def fx_angle(dx, dy):
    """0-1535 round the circle, in the C's whole numbers."""
    ax, ay = abs(dx), abs(dy)
    if not ax and not ay:
        return 0
    a = ay * 192 // ax if ax >= ay else 384 - ax * 192 // ay
    if dx < 0:
        a = 768 - a
    if dy < 0:
        a = 1536 - a
    return a % 1536


def fx_dist(dx, dy):
    """The C's whole square root, which goes up to 255: the editor's preview and the other makers' shows have it too."""
    return min(255, int(math.sqrt(dx * dx + dy * dy)))


class DrawnShow(object):
    def __init__(self, steps, rep, running, now):
        self.steps, self.left, self.forever = steps, max(1, rep), rep <= 0 and bool(running)
        self.step, self.prev, self.t0, self.step_t0, self.painted = 0, None, now, now, 0.0
        self.frames = 0
        self.seed = (int(now * 1000.0) | 1) & 0xffffffff

    def rand(self):
        self.seed = (self.seed * 1103515245 + 12345) & 0xffffffff
        return (self.seed >> 16) & 0x7fff

    def tick(self, now):
        """ms into the step it is at now; None when the show is over."""
        while self.step < len(self.steps) and (now - self.step_t0) * 1000.0 >= self.steps[self.step][1]:
            self.prev = self.steps[self.step]
            self.step_t0 += max(1, self.prev[1]) / 1000.0
            self.step += 1
            if self.step >= len(self.steps) and (self.forever or self.left > 1):
                if not self.forever:
                    self.left -= 1
                self.step = 0
        if self.step >= len(self.steps):
            return None
        return int(max(0.0, now - self.step_t0) * 1000.0)

    def gi(self, t):
        """(the general lighting is the game's own, else whether it is lit now)"""
        rate, gi = self.steps[self.step][6:8]
        return gi == 0, gi == 2 and not (t // (rate if rate > 0 else 100)) % 2

    def colour(self, x, y, idx, t):
        """The colour of a place now: this step's pattern, blended in from the last one's end."""
        st = self.steps[self.step]
        c = self.pattern(st, x, y, idx, t)
        if 0 < st[8] and t < st[8]:
            c = fx_mix(self.pattern(self.prev, x, y, idx, self.prev[1]) if self.prev else 0, c, t * 256 // st[8])
        return c

    def pattern(self, st, x, y, idx, t):
        fx, ms, a, b, cx, cy, rate = st[:7]
        f = t * 256 // ms if ms else 256
        dx, dy = x - cx, y - cy
        rate = rate if rate > 0 else 100
        if fx in (FX_BURST, FX_IMPLODE, FX_SPIRAL_OUT, FX_SPIRAL_IN):
            d = fx_dist(dx, dy)
            reach = 700
            if fx in (FX_SPIRAL_OUT, FX_SPIRAL_IN):
                d += fx_angle(dx, dy) * 140 // 1536
                reach = 840
            w = d - (f if fx in (FX_BURST, FX_SPIRAL_OUT) else 256 - f) * reach // 256
            if 0 < w < 60:
                return fx_mix(0, a, 256 - w * 4)
            if -140 < w <= 0:
                return fx_mix(a, b, -w * 256 // 140)
            return b if w <= 0 else 0
        if fx in (FX_SWEEP_UP, FX_SWEEP_DOWN):
            w = y - (640 - f * 720 // 256) if fx == FX_SWEEP_UP else f * 720 // 256 - 40 - y
            return 0 if w < 0 else a if w < 50 else fx_mix(a, b, (w - 50) * 3)
        if fx in (FX_SWEEP_LR, FX_SWEEP_RL):
            w = f * 380 // 256 - 40 - x if fx == FX_SWEEP_LR else x - (340 - f * 380 // 256)
            return 0 if w < 0 else a if w < 30 else fx_mix(a, b, (w - 30) * 4)
        if fx == FX_SPIN:
            v = (fx_angle(dx, dy) - t * 1536 // (rate * 8)) % 1536
            return a if v < 160 else fx_mix(a, b, (v - 160) * 256 // 240) if v < 400 else b
        if fx == FX_RAINBOW:
            return fx_hue(fx_angle(dx, dy) + t * 1536 // (rate * 10) + fx_dist(dx, dy) * 2)
        if fx == FX_STROBE:
            return b if (t // rate) % 2 else a
        if fx == FX_SPARKLE:
            return a if (self.rand() + idx * 7) % 100 < 18 else b
        if fx == FX_FIRE:
            v = self.rand() % 90
            return fx_mix(0, fx_mix(b, a, (600 - y) * 256 // 600 + v - 45), 150 + v)
        if fx == FX_PULSE:
            v = (t % (rate * 2)) * 512 // (rate * 2)
            return fx_mix(b, a, v if v < 256 else 512 - v)
        if fx == FX_CHASE_RING:
            v = (fx_angle(dx, dy) * 12 // 1536 + 12 - (t // rate) % 12) % 12
            return a if v == 0 else fx_mix(0, a, 110) if v == 1 else b
        if fx == FX_FADE_OUT:
            return fx_mix(0, a, 256 - f)
        if fx == FX_BOLTS:
            v = (t // rate) % 5
            w = abs(x - (40 + v * 55 + (y * 13 + v * 71) % 40 - 20))
            return a if w < 18 and t % rate < rate * 2 // 3 else b
        if fx == FX_RIPPLE:
            v = (fx_dist(dx, dy) * 256 // 140 - t * 256 // rate) % 256
            return fx_mix(a, b, v * 2 if v < 128 else (256 - v) * 2)
        if fx == FX_BOUNCE:
            w = abs(x - ((f * 2 if f < 128 else (256 - f) * 2) * 380 // 256 - 40))
            return a if w < 30 else fx_mix(a, b, (w - 30) * 4)
        if fx == FX_FADE_IN:
            return fx_mix(0, a, f)
        return a if fx == FX_SOLID else 0


# ============================================================================ playing it
def _whose(m):
    """Who did it, for the log: the mode's blocks, or its own code (PAD-2495)."""
    return "its code" if m.get("code_run") is not None else "its blocks"


class Player(object):
    """Every blocks mode of the folder, played over the host (the runtime)."""

    def __init__(self, host, modes):
        self.host = host
        self.drops = Drops(host)              # PAD-2691
        self.modes = [m for m in modes if m.get("blocks") is not None]
        self.every = list(modes)              # PAD-2240: startn / endn reach any of the modes
        self.played = {}                      # (player, game mode name) -> True; in co-op the side's (PAD-2137)
        self.gm_running = None
        self.last_balls = -1
        self.ball_done = False
        self.polled = 0.0
        self.painted_at = 0.0
        self.ball_no = 0                      # PAD-2042: one more at each ball's end
        self.placing = None                   # PAD-2042: {"pass": bool} while a place script runs
        self.place_after = []                 # PAD-2042: (game mode, its add, our mode, ball_no) to start after ours
        self.place_by = {}                    # PAD-2042: the game mode's name -> ours that runs in its place
        self.store = None                     # PAD-2133: the SavedStore, when the Saved Progress row is on
        # PAD-2369: one of each on the screen at a time, whoever's it is
        self.menu = None                      # {m, k, sel, until, held}
        self.gauge = None                     # (mode, pips, rgb, lit)
        self.clip = None                      # (mode, its file)
        self.swallowed = set()                # buttons the game never saw go down: nor does it see them come up
        self.coded = [m for m in self.modes if m.get("code_run") is not None]      # PAD-2495: padcode_proc.py
        self.paused = False                   # PAD-2495: the modes' clocks stand still: no tick()
        self.watched = []                     # PAD-2392: (mode, its Watched), Try it's build in the emulator only
        self.clock = None                     # ... and then the clock the modes keep
        self.saver = Saver(self)              # PAD-2743
        self.bot_at, self.bot_game = 0.0, None     # PAD-2579
        folder = os.environ.get("PAD_BLK_DIR")
        for m in self.modes if folder else ():
            if m["blocks"].watch:
                try:
                    self.watched.append((m, Watched(folder, m)))
                except (OSError, IOError, ValueError) as e:
                    host.log("%s: its blocks cannot be watched: %s" % (m["name"], e))
        self.live_at, self.live_had, self.live_said = 0.0, {}, {}      # PAD-2746
        self.live_look(True)
        if self.watched:
            global time
            self.clock = time = WatchClock(getattr(time, "real", time), self.watched[0][1])

    # ------------------------------------------------------------ PAD-2746: a changed mode, while the game runs
    # In a run Try it watches, blkwatch_core.py puts a mode's changed program in the watch files' folder as
    # live_<key>.swap: a number on the first line, then the .blk's lines. It is taken when the mode is not running, and
    # live_<key>.done says what became of it: "<number> ok", "<number> wait" (after its run) or "<number> no <why>".
    def live_look(self, first=False):
        """*first*: a game begins: what an earlier one took goes in again, before the switches are wired."""
        real = getattr(time, "real", time).time()
        if not self.watched or 0 <= real - self.live_at < 0.4:
            return
        self.live_at = real
        for m, _w in list(self.watched):
            key = m["blocks"].watch[1]
            at = os.path.join(os.environ["PAD_BLK_DIR"], "live_" + key)
            if not os.path.exists(at + ".swap"):
                continue
            try:
                with open(at + ".swap", "rb") as f:
                    n = f.readline().decode("ascii", "replace").strip()
                    if not n or self.live_had.get(key) == n:
                        continue
                    text = f.read()
                    text = text if isinstance(text, str) else text.decode("utf-8", "replace")
                said = n + " wait"
                if not m.get("running"):
                    why = self.live_take(m, text, first)
                    said = n + (" no " + why if why else " ok")
                    self.live_had[key] = n
                    self.host.log("%s: %s" % (m["name"], "its changed rules not taken: " + why if why else
                                              "its changed rules are in"))
                if self.live_said.get(key) != said:
                    self.live_said[key] = said
                    with open(at + ".done", "wb") as f:
                        f.write((said + "\n").encode("utf-8"))
            except (OSError, IOError) as e:
                self.host.log("%s: its changed rules cannot be read: %s" % (m["name"], e))

    def live_take(self, m, text, first=False):
        """The mode's program for *text*'s -> "", or why it keeps the one it has. Its variables start again; saved
        ones stay."""
        try:
            b = Program(text, m["name"])
        except Exception as e:
            return "its blocks cannot be read: %s" % e
        old = m["blocks"]
        if not b.watch or b.watch[1] != old.watch[1]:
            return "it is another mode's"
        if not first:
            if b.skey and self.store is None:
                return "it saves a variable between games now"
            why = self.host.live_switches(m, b)
            if why:
                return why
            self.saved(self.host.player_up())
            self.game_shows_off(m)
            self.fx_stop(m)
            self.let_go(m)
            for k in list(old.painted):
                self.host.paint(old.name_of("blamp", k), None)
        for i, (o, w) in enumerate(self.watched):
            if o is m:
                m["blocks"] = b
                stood = w.word(14)
                w.map.close()                   # its file is made again
                new = Watched(os.environ["PAD_BLK_DIR"], m, stood)
                self.watched[i] = (m, new)
                if self.clock is not None and self.clock.first is w:
                    self.clock.first = new
        if not first:
            self.saved(self.host.player_up())
            self.host.redraw()
        return ""

    # ------------------------------------------------------------ PAD-2579: the Modes tab's bot
    # In a run Try it watches, the folder of the watch files has two things more: mode.log, each start, end and refusal as
    # Spike 2's runtime writes them, and the bot's triggers <key>.start / <key>.stop.
    def bot_log(self, m, text):
        if not self.watched:
            return
        name = "mode" if m is None else m["blocks"].watch[1]
        try:
            with open(os.path.join(os.environ["PAD_BLK_DIR"], "mode.log"), "a") as f:
                f.write("%d [%s] %s\n" % (int(time.time() * 1000), name, text))
        except (OSError, IOError):
            pass

    def bot_asked(self, in_game):
        """What the bot asks for by now: ``[(mode, "start" or "stop")]``."""
        real = getattr(time, "real", time).time()
        if not self.watched or 0 <= real - self.bot_at < 0.1:
            return []
        self.bot_at, out = real, []
        if in_game != self.bot_game:
            self.bot_log(None, "game: in_game %d -> %d" % (self.bot_game or 0, in_game))
            self.bot_game = in_game
        for m, _w in self.watched:
            for what in ("stop", "start"):
                path = os.path.join(os.environ["PAD_BLK_DIR"], "%s.%s" % (m["blocks"].watch[1], what))
                if os.path.exists(path):
                    os.remove(path)
                    out.append((m, what))
        return out

    def bot_game_over(self):
        """The runtime is taken off the game when it is over: nothing asks again until the next one."""
        if self.watched and self.bot_game:
            self.bot_log(None, "game: in_game 1 -> 0")
            self.bot_game = 0

    def watch_say(self, m, w):
        secs = int(max(0.0, m["left"]) + 0.999) if m.get("running") and m.get("seconds", 0) > 0 else -1
        w.say(m, self.host.player_up() if self.host.in_game() else 0, secs, time.time())

    def watch_at(self, m, k):
        for o, w in self.watched:
            if o is m and w.at(k):
                self.watch_say(m, w)
                w.hold(k, time.real)

    # ------------------------------------------------------------ a walk
    def run(self, m, body):
        b = m["blocks"]
        if b.depth > 8:
            self.host.log("%s: blocks run inside each other too deep: left" % m["name"])
            return
        b.depth += 1
        try:
            for s in body:
                self.stmt(m, s)
        except Exception as e:                # noqa: BLE001 - one bad block never stops the game
            self.host.log("%s: a block failed: %r" % (m["name"], e))
        finally:
            b.depth -= 1

    def hat(self, m, kind):
        for h, body in m["blocks"].scripts:
            if h[0] == kind:
                self.run(m, body)

    def code(self, m, what, *a):
        """PAD-2495: one of the functions of the mode's own code, when it has one."""
        c = m.get("code_run")
        return c.call(what, *a) if c is not None else None

    def shot(self, m, name):
        """PAD-2495: a hit while m runs, before the form sees it -> whether its code took it."""
        c = m.get("code_run")
        if c is None:
            return False
        hits = m["blocks"].hits
        k = c.api._at("bsw", name)
        hits[k] = hits.get(k, 0) + 1
        return c.call("shot", name) is True

    def code_tick(self, now, in_game):
        for m in self.coded:
            c = m["code_run"]
            if in_game and now >= c.next_always:
                c.next_always = now + 0.095
                c.call("always")
            if m["running"] and not self.paused and self.menu is None and now >= c.next_tick:
                c.next_tick = now + 0.095
                c.call("tick")

    def val(self, m, v):
        b, w = m["blocks"], v[0]
        if w == "n":
            return v[1]
        if w == "v":
            return b.var[v[1]] if 0 <= v[1] < len(b.var) else 0
        if w == "h":
            return b.hits.get(v[1], 0)
        if w == "sc":
            return m.get("made", 0)
        if w == "tot":
            return m.get("total", 0)
        if w == "sl":
            if not m["running"] or m["seconds"] <= 0:
                return 0
            return max(0, int(math.ceil(m["left"] - 1e-6)))
        if w == "b":
            return max(1, self.host.balls())
        if w == "p":
            return self.host.player()
        if w == "tl":
            k = v[1]
            if not 0 <= k < len(b.t_end) or not b.t_end[k]:
                return 0
            return max(0, int((b.t_end[k] - time.time()) * 1000))
        if w == "cc":
            return b.chain
        if w == "cs":
            return b.cstep[v[1]] if 0 <= v[1] < len(b.cstep) else 0
        if w == "pk":                         # PAD-2369
            return b.picked[v[1]] if 0 <= v[1] < len(b.picked) else 0
        if w == "vres":
            return b.vres[v[1]] if 0 <= v[1] < 3 else 0
        if w == "st":                         # PAD-2367
            return self.host.setting(m, b.name_of("bset", v[1]))
        if w == "ap":
            return self.host.all_played(m)
        if w == "o":
            a, c = self.val(m, v[2]), self.val(m, v[3])
            return arith(v[1], a, c)
        return 0

    def cond(self, m, c):
        b, w = m["blocks"], c[0]
        if w == "cmp":
            a, d = self.val(m, c[2]), self.val(m, c[3])
            return (a < d, a <= d, a == d, a != d, a >= d, a > d)[c[1]] if 0 <= c[1] < 6 else False
        if w == "and":
            x, y = self.cond(m, c[1]), self.cond(m, c[2])
            return x and y
        if w == "or":
            x, y = self.cond(m, c[1]), self.cond(m, c[2])
            return x or y
        if w == "not":
            return not self.cond(m, c[1])
        if w == "run":
            return bool(m["running"])
        if w == "can":
            return not m["running"] and self.host.can_start(m)
        if w == "lit":
            return b.lit is not None
        if w == "saveon":                     # PAD-2743
            return self.saver.lit()
        if w == "dst":                        # PAD-2748
            return self.drops.state([(b.name_of("bsw", s), d) for s, d in c[2]], m["name"]) == c[1]
        if w == "vplay":                      # PAD-2369
            return self.host.video_playing()
        if w == "stock":
            on = self.host.game_modes()
            hit = sorted(n for n in (b.name_of("bgm", g) for g in b.stock) if n in on)
            if hit:
                self.host.log("%s: the game's %s running" % (m["name"], ", ".join(hit)))
            return bool(hit)
        if w == "pl":
            return bool(self.played.get((self.host.side(), b.name_of("bgm", c[1]))))
        return False

    def line(self, m, k, text, rgb=0xffffff):
        b = m["blocks"]
        if text:
            b.lines[k] = (text, rgb)
        else:
            b.lines.pop(k, None)
        self.host.redraw()

    def stmt(self, m, s):
        b, h, w = m["blocks"], self.host, s[0]
        if w == "at":                         # PAD-2392
            return self.watch_at(m, s[1])
        now = time.time()
        if w == "startm":
            if not m["running"] and not b.ending and h.playing() and h.can_start(m):
                h.start(m, _whose(m))
        elif w == "endm":
            if m["running"]:
                h.stop(m, _whose(m))
        elif w in ("startn", "endn"):         # PAD-2240: another of your modes
            o = next((x for x in self.every if (x.get("file") or "")[:-5] == s[1]), None)
            if o is None:
                h.log("%s asks for the mode %s: no such mode" % (m["name"], s[1]))
            elif w == "endn":
                if o["running"]:
                    h.log("%s ends the mode %s" % (m["name"], o["name"]))
                    h.stop(o, "another mode")
            elif not o["running"]:
                if h.playing() and h.can_start(o):
                    h.log("%s starts the mode %s" % (m["name"], o["name"]))
                    h.start(o, "another mode")
                else:
                    h.log("%s asks the mode %s to start: it cannot start now" % (m["name"], o["name"]))
        elif w == "pass":                     # PAD-2042: Let the game's mode run
            if self.placing is not None:
                self.placing["pass"] = True
            else:
                h.log("%s: Let the game's mode run outside a When the game starts one of its modes script: ignored"
                      % m["name"])
        elif w == "addt":
            v = self.val(m, s[1])
            if m["running"] and m["seconds"] > 0:
                m["left"] = max(0.0, m["left"] + v)
                if v > 0:
                    b.left_done.clear()
                h.log("%s: %+d s, %d left" % (m["name"], v, int(m["left"])))
                h.redraw()
        elif w in ("sett", "setl"):
            v = self.val(m, s[1])
            if m["running"] and (w == "sett" or m["seconds"] <= 0 or m["left"] < v):
                m["left"] = float(max(0, v))
                m["seconds"] = max(m["seconds"], 1)
                b.left_done.clear()
                h.log("%s: %d s left" % (m["name"], v))
                h.redraw()
        elif w == "mb":
            h.multiball(m, s[1], s[2])
        elif w == "saver":                    # PAD-2743
            self.saver.start(m, s)
        elif w == "saveoff":
            self.saver.stop(m)
        elif w == "save":
            if s[1] > 0:
                h.ball_save(m, s[1])
        elif w == "score":
            v = self.val(m, s[1])
            if v > 0:
                got = h.award(v)
                if m["running"]:
                    m["total"] += got
                h.log("%s: %s scored %d" % (m["name"], _whose(m), got))
                h.redraw()
        elif w in ("set", "chg"):
            v = self.val(m, s[2])
            if 0 <= s[1] < len(b.var):
                b.var[s[1]] = v if w == "set" else b.var[s[1]] + v
        elif w == "if":
            self.run(m, s[2] if self.cond(m, s[1]) else s[3])
        elif w == "onadd":                     # PAD-2369
            v = self.val(m, s[2])
            if v > 0 and s[1]:
                h.online_add(m, s[1], v)
        elif w == "flip":
            off = s[1] == 0 and not b.ending
            if off != b.flip_off:
                b.flip_off = off
                h.log("%s: the flippers %s" % (m["name"], "off" if off else "back on"))
                h.flippers()
        elif w == "gauge":
            pips = max(1, min(12, s[1]))
            if not b.ending:
                self.gauge = (m, pips, s[2] & 0xffffff, max(0, min(pips, self.val(m, s[3]))))
                h.redraw()
        elif w == "mopen":
            if not b.ending:
                self.menu_open(m, s[1])
        elif w == "mclose":
            if self.menu is not None and self.menu["m"] is m and self.menu["k"] == s[1]:
                h.log("%s: menu %d closed" % (m["name"], s[1] + 1))
                self.menu_end()
        elif w == "clip":
            if not 0 <= s[1] < len(b.files):
                self.clip_off(m)
            elif not b.ending and h.clip(m, b.files[s[1]], bool(s[2])):
                self.clip = (m, b.files[s[1]])
                h.log("%s: clip %s over the screen, %s" % (m["name"], b.files[s[1]], "looping" if s[2] else "once"))
                h.redraw()
        elif w == "hold":                      # PAD-2367
            h.hold(m, s[1])
        elif w == "hear":
            h.hear(m, s[1])
        elif w == "duck":
            h.duck(m, s[1])
        elif w == "gsnd":
            n = b.name_of("bsnd", s[1])
            if n:
                h.game_sound(m, n)
        elif w == "snd":
            if 0 <= s[1] < len(b.files):
                h.file_sound(m, b.files[s[1]])
        elif w == "music":
            if m["running"]:
                h.music(m, b.files[s[1]] if 0 <= s[1] < len(b.files) else None)
        elif w == "lamp":
            self.take(m, s[1], OWN_LAMP, rgb=s[2], blink=s[3])
        elif w == "lampoff":
            self.give(m, lamp=s[1])
        elif w == "fade":
            held = self.take(m, s[1], OWN_LAMP)
            if held is not None:
                held["fade"] = (held["rgb"] if held.get("rgb") is not None else 0, s[2], now,
                                now + max(1, s[3]) / 1000.0)
                held["blink"] = 0
        elif w == "light":
            sw, lamp, rgb, blink = s[1:]
            if b.lit is not None and b.lit[1] != lamp:
                self.give(m, owner=OWN_LIT)
            b.lit = (sw, lamp, rgb, blink)
            if not m["running"]:
                self.take(m, lamp, OWN_LIT, rgb=rgb, blink=blink, run=False)
            h.log("%s lit to start at %s (lamp %s)" % (m["name"], b.name_of("bsw", sw), b.name_of("blamp", lamp)))
        elif w == "unlight":
            if b.lit is not None:
                b.lit = None
                self.give(m, owner=OWN_LIT)
                h.log("%s no longer lit" % m["name"])
        elif w == "fx":                       # PAD-2369: a show drawn over the lamps' places
            self.fx_start(m, s[1], now)
        elif w == "gshow":                    # PAD-2369: one of the game's own
            self.game_show(m, b.name_of("bgshow", s[1]))
        elif w == "alloff":
            b.shows.clear()
            b.fx = None
            self.game_shows_off(m)
            for k in [k for k, v in b.held.items() if v["owner"] != OWN_LIT]:
                self.give(m, lamp=k)
            h.log("%s: lights off" % m["name"])
        elif w == "show":
            sh, fx, c1, c2, ms, size, ids = s[1:]
            if 0 <= sh < SHOWS:
                self.give(m, owner=(OWN_SHOW, sh))
                got = [i for i in ids if self.take(m, i, (OWN_SHOW, sh), rgb=0) is not None]
                b.shows[sh] = {"fx": fx, "c1": c1, "c2": c2, "ms": max(50, ms), "size": max(1, size), "ids": got,
                               "t0": now, "run": bool(m["running"])}
                h.log("%s: light show %d, effect %d on %d lamps" % (m["name"], sh + 1, fx, len(got)))
        elif w == "showoff":
            if s[1] in b.shows:
                del b.shows[s[1]]
                self.give(m, owner=(OWN_SHOW, s[1]))
        elif w == "sethits":
            b.hits[s[1]] = self.val(m, s[2])
        elif w == "tstart":
            ms = self.val(m, s[2])
            if 0 <= s[1] < len(b.t_end):
                b.t_end[s[1]] = now + max(1, ms) / 1000.0
        elif w == "tstop":
            if 0 <= s[1] < len(b.t_end):
                b.t_end[s[1]] = 0.0
        elif w == "title":
            m["title"] = with_number(s[1], s[2], self.val(m, s[3]))
            h.redraw()
        elif w == "words":
            t = with_number(s[1], s[2], self.val(m, s[3]))
            self.line(m, LINE_WORDS, t, s[4])
            h.log('%s: words "%s"' % (m["name"], t))
        elif w == "hud":
            t = with_number(s[1], s[2], self.val(m, s[3]))
            self.line(m, LINE_HUD, t)
            h.log('%s: screen text "%s"' % (m["name"], t))
        elif w == "ctr":
            if 1 <= s[1] <= 3:
                self.line(m, 1 + s[1], with_number(s[2], 1, self.val(m, s[3])))
        elif w == "award":
            t = with_number(s[1], s[2], self.val(m, s[3]))
            self.line(m, LINE_AWARD, t, 0xffd000)
            self.line(m, LINE_AWARD_SUB, s[4])
            b.award_until = now + s[5] / 1000.0
            h.log('%s: award "%s" "%s" for %d ms' % (m["name"], t, s[4], s[5]))
        elif w == "panel":
            b.panel_on = bool(s[1])
            h.log("%s: the panel %s" % (m["name"], "shown" if s[1] else "hidden"))
            h.redraw()
        elif w == "prog":
            b.prog = self.val(m, s[1])
            h.log("%s: the panel shows %d" % (m["name"], b.prog))
            h.redraw()
        elif w == "coil":
            n = b.name_of("bcoil", s[1])
            if n:
                h.coil(m, n, s[2])
        elif w == "drop":                      # PAD-2691
            for c, down_is, sw in s[2]:
                n = b.name_of("bcoil", c)
                if n:
                    self.drops.ask(m, s[1], n, down_is, [b.name_of("bsw", k) for k in sw])
        elif w == "log":
            h.log("%s says: %s" % (m["name"], s[1]))
        elif w == "logn":
            h.log("%s says: %s = %d" % (m["name"], s[1], self.val(m, s[2])))

    # ------------------------------------------------------------ lamps
    def take(self, m, lamp, owner, rgb=None, blink=0, run=None):
        b = m["blocks"]
        name = b.name_of("blamp", lamp)
        if name is None:
            return None
        held = b.held.setdefault(lamp, {"rgb": None})
        held.update(owner=owner, run=bool(m["running"]) if run is None else run, fade=None)
        if rgb is not None:
            held["rgb"], held["blink"] = rgb, blink
        held.setdefault("blink", 0)
        self.paint_one(m, lamp, held, time.time())
        return held

    def give(self, m, lamp=None, owner=None, run_only=False):
        b = m["blocks"]
        for k in list(b.held):
            v = b.held[k]
            if (lamp is not None and k != lamp) or (owner is not None and v["owner"] != owner) or \
                    (run_only and not v["run"]):
                continue
            del b.held[k]
            if k in b.painted:
                del b.painted[k]
                self.host.paint(b.name_of("blamp", k), None)

    def paint_one(self, m, k, v, now):
        b = m["blocks"]
        rgb = v.get("rgb") or 0
        f = v.get("fade")
        if f:
            rgb = mix(f[0], f[1], (now - f[2]) / (f[3] - f[2]) if f[3] > f[2] else 1.0)
            if now >= f[3]:
                v["fade"], v["rgb"], rgb = None, f[1], f[1]
        if v.get("blink") and int(now * v["blink"] * 2) % 2:
            rgb = 0
        if b.painted.get(k) != rgb:
            b.painted[k] = rgb
            self.host.paint(b.name_of("blamp", k), rgb)

    def paint_shows(self, m, now):
        b = m["blocks"]
        for s, w in b.shows.items():
            t = (now - w["t0"]) * 1000.0 / w["ms"]
            t -= math.floor(t)
            n = len(w["ids"])
            cnt = int(t * (n + 1))
            for k, lamp in enumerate(w["ids"]):
                c, fx = w["c2"], w["fx"]
                if fx == 0:
                    c = 0
                elif fx == 1:
                    c = w["c1"]
                elif fx == 2:
                    head = int(t * n)
                    if (head - k) % n < w["size"]:
                        c = w["c1"]
                elif fx == 3:
                    c = mix(w["c2"], w["c1"], tri(t - float(k) / n))
                elif fx == 4:
                    c = w["c1"] if k < cnt else w["c2"]
                elif fx == 5:
                    c = w["c1"] if k < n - cnt else w["c2"]
                elif fx == 6:
                    c = mix(w["c2"], w["c1"], tri(t))
                held = b.held.get(lamp)
                if held is not None and held["owner"] == (OWN_SHOW, s):
                    held["rgb"], held["blink"] = c, 0

    # ------------------------------------------------------------ PAD-2369: the game's own light shows
    def game_show(self, m, name):
        """The game's own light show *name*, once, from its start; the lamps go back to the game when it is over."""
        b, h, t0 = m["blocks"], self.host, time.time()
        old = b.gshows.pop(name, None)
        if old is not None:
            old()

        def over():
            if b.gshows.pop(name, None) is not None:
                h.log("%s: the game's light show %s over, %.0f ms" % (m["name"], name, (time.time() - t0) * 1000.0))
        try:
            b.gshows[name] = h.game_show(name, over)
            h.log("%s: the game's light show %s started (%.0f ms to load)" % (
                m["name"], name, (time.time() - t0) * 1000.0))
        except Exception:
            b.gshows.pop(name, None)
            h.log("%s: the game's light show %s did not start: %s" % (m["name"], name, traceback.format_exc()))

    def game_shows_off(self, m):
        b = m["blocks"]
        for name in list(b.gshows):
            stop = b.gshows.pop(name)
            try:
                stop()
                self.host.log("%s: the game's light show %s stopped" % (m["name"], name))
            except Exception:
                self.host.log("%s: the game's light show %s did not stop: %s" % (
                    m["name"], name, traceback.format_exc()))

    # ------------------------------------------------------------ PAD-2369: drawn light shows
    def fx_stop(self, m):
        m["blocks"].fx = None
        self.give(m, owner=OWN_FX)

    def fx_start(self, m, t, now):
        """The drawn show *t* from its start: the placed lamps no block holds are taken, given back at its end."""
        b = m["blocks"]
        if not 0 <= t < len(b.fxt) or not b.fxt[t][1]:
            return
        self.fx_stop(m)
        took = 0
        for lamp, _x, _y in b.xy:
            if lamp not in b.held and self.take(m, lamp, OWN_FX, rgb=0, run=False) is not None:
                took += 1
        rep, steps = b.fxt[t]
        b.fx = DrawnShow(steps, rep, m["running"], now)
        self.host.log("%s: drawn light show %d, %d step(s) over %d placed lamps (%d taken), %s" % (
            m["name"], t + 1, len(steps), len(b.xy), took,
            "until the mode ends" if b.fx.forever else "more than once" if b.fx.left > 1 else "once"))

    def fx_tick(self, m, now):
        b = m["blocks"]
        fx = b.fx
        if fx is None or now - fx.painted < 0.035:
            return
        fx.painted = now
        fx.frames += 1
        t = fx.tick(now)
        if t is None:
            self.fx_stop(m)
            self.host.log("%s: drawn light show over, %.0f ms, painted %d times" % (
                m["name"], (now - fx.t0) * 1000.0, fx.frames - 1))
            return
        for k, (lamp, x, y) in enumerate(b.xy):
            held = b.held.get(lamp)
            c = fx.colour(x, y, k, t)
            if held is not None and held["owner"] == OWN_FX:
                held["rgb"] = c
        keep, lit = fx.gi(t)
        for lamp in b.gi:
            held = b.held.get(lamp)
            if keep:
                if held is not None and held["owner"] == OWN_FX:
                    self.give(m, lamp=lamp)
            elif held is None:
                self.take(m, lamp, OWN_FX, rgb=0xffffff if lit else 0, run=False)
            elif held["owner"] == OWN_FX:
                held["rgb"] = 0xffffff if lit else 0

    # ------------------------------------------------------------ the runtime's moments
    def started(self, m):
        """The mode starts: what was its last run starts again, then its start scripts."""
        b = m["blocks"]
        now = time.time()
        b.var = [v if b.kept[i] else b.start_of(i) for i, v in enumerate(b.var)]
        for i, k in enumerate(b.kept):        # PAD-2369: starting over is no change
            if not k:
                b.last[i] = b.var[i]
        b.hits.clear()
        b.left_done.clear()
        b.every_next = dict((i, now + h[1] / 1000.0) for i, (h, _b) in enumerate(b.scripts) if h[0] == "every")
        b.prog, b.panel_on = None, True
        if b.lit is not None:
            b.lit = None
            self.give(m, owner=OWN_LIT)
        self.hat(m, "start")
        if m.get("code_run") is not None:     # PAD-2495
            m["code_run"].api._t0 = now
            m["code_run"].next_tick = now + 0.1
            self.code(m, "start")

    def ended(self, m, why=""):
        """The mode ends: its end scripts, then what it took while it ran goes back."""
        b = m["blocks"]
        b.ending = True
        try:
            self.hat(m, "end")
            self.code(m, "end", why or "completion")
        finally:
            b.ending = False
        for s in [s for s, w in b.shows.items() if w["run"]]:
            del b.shows[s]
        self.game_shows_off(m)
        if b.fx is not None:                  # PAD-2369: it finishes the pass it is in
            b.fx.forever, b.fx.left = False, (1 if b.fx.forever else b.fx.left)
        self.give(m, run_only=True)
        if b.lines:
            b.lines.clear()
        b.award_until, b.prog, b.panel_on = 0.0, None, True
        self.let_go(m)

    # ------------------------------------------------------------ PAD-2369: menus, the gauge, clips, the flippers
    def let_go(self, m):
        """What the mode has on the screen, and the flippers, given back."""
        b = m["blocks"]
        if self.menu is not None and self.menu["m"] is m and self.menu["k"] >= 0:
            self.host.log("%s: menu %d closed" % (m["name"], self.menu["k"] + 1))
            self.menu_end()
        if self.gauge is not None and self.gauge[0] is m:
            self.gauge = None
            self.host.redraw()
        self.clip_off(m)
        if b.flip_off:
            b.flip_off = False
            self.host.log("%s: the flippers back on" % m["name"])
            self.host.flippers()

    def clip_off(self, m):
        if self.clip is not None and self.clip[0] is m:
            self.clip = None
            self.host.clip(m, None, False)
            self.host.log("%s: the clip off" % m["name"])
            self.host.redraw()

    def clip_over(self):
        """A clip played once has played."""
        if self.clip is not None:
            self.clip_off(self.clip[0])

    def flippers_off(self):
        """Whether a mode of ours wants the flippers off now."""
        return bool(self.menu is not None and self.menu["held"]) or any(m["blocks"].flip_off for m in self.modes)

    def menu_buttons(self):
        """Every button a menu of ours reads, once each."""
        out = []
        for m in self.modes:
            b = m["blocks"]
            for i in b.buttons if b.menus else ():
                n = b.name_of("bsw", i)
                if n and n not in out:
                    out.append(n)
        return out

    def menu_open(self, m, k):
        b, h = m["blocks"], self.host
        if not 0 <= k < len(b.menus) or not b.menus[k]["items"]:
            return
        if self.menu is not None:
            return h.log("%s: menu %d not opened: another is open" % (m["name"], k + 1))
        if not h.playing() or h.video_playing():
            return h.log("%s: menu %d not opened: %s" % (
                m["name"], k + 1, "a video mode is playing" if h.video_playing() else "no ball is in play"))
        btn = [b.name_of("bsw", i) for i in b.buttons]
        if len(btn) != 3 or None in btn:
            return h.log("%s: no buttons for a menu" % m["name"])
        mn = b.menus[k]
        held = mn["hold"] != HOLD_NONE
        self.menu = {"m": m, "k": k, "sel": max(0, min(len(mn["items"]) - 1, mn["sel"] - 1)), "btn": btn,
                     "until": time.time() + mn["secs"], "held": held}
        h.log('%s: menu %d "%s" open, %d choice(s), %s' % (
            m["name"], k + 1, mn["title"], len(mn["items"]),
            "the ball held (the flippers and coils off)" if held else "the flippers still flip"))
        if held:
            h.menu_hold(m, True)
            h.flippers()
        h.redraw()

    # PAD-2493: the list a start shot opens (starts_on = select). It is no mode's: k is -1, and done(place) gets the pick
    def list_open(self, m, title, items, rgb, btn, secs, held, done):
        self.menu = {"m": m, "k": -1, "sel": 0, "btn": btn, "until": time.time() + secs, "held": held,
                     "d": {"title": title, "items": items, "rgb": rgb}, "done": done}
        if held:
            self.host.menu_hold(m, True)
            self.host.flippers()
        self.host.redraw()

    def list_close(self, why):
        if self.menu is not None and self.menu["k"] < 0:
            self.host.log("%s: closed, nothing picked (%s)" % ("characters" if self.menu.get("chars") else "mode list", why))
            self.menu_end()

    def menu_of(self, mn):
        return mn["d"] if mn["k"] < 0 else mn["m"]["blocks"].menus[mn["k"]]

    def menu_end(self):
        mn, self.menu = self.menu, None
        if mn["held"]:
            self.host.menu_hold(mn["m"], False)
            self.host.flippers()
        self.host.redraw()

    def menu_pick(self):
        mn = self.menu
        m, k = mn["m"], mn["k"]
        if k < 0:
            self.menu_end()
            return mn["done"](mn["sel"])
        b = m["blocks"]
        b.picked[k] = mn["sel"] + 1
        self.host.log('%s: menu %d: picked %d "%s"' % (m["name"], k + 1, mn["sel"] + 1, b.menus[k]["items"][mn["sel"]]))
        self.menu_end()
        for h, body in b.scripts:
            if h[0] == "pick" and h[1] == k:
                self.run(m, body)

    def menu_takes(self, name):
        """A switch that is the open menu's button: no shot, combo or start of ours."""
        return self.menu is not None and name in self.menu["btn"]

    def menu_down(self, name):
        """A menu button pressed: True when the game must not see it."""
        mn = self.menu
        if mn is None or name not in mn["btn"]:
            return False
        at = mn["btn"].index(name)
        hide = at == 2 or mn["held"]
        if hide:
            self.swallowed.add(name)
        if at == 2:
            self.menu_pick()
        else:
            n = len(self.menu_of(mn)["items"])
            mn["sel"] = (mn["sel"] + (1 if at else n - 1)) % n
            self.host.redraw()
        return hide

    def menu_up(self, name):
        if name not in self.swallowed:
            return False
        self.swallowed.discard(name)
        return True

    def menu_tick(self, now):
        mn = self.menu
        if mn is None:
            return
        what = "characters" if mn.get("chars") else "mode list" if mn["k"] < 0 else "%s: menu %d" % (mn["m"]["name"], mn["k"] + 1)
        if self.host.video_playing():
            self.host.log("%s closed: a video mode plays" % what)
            self.menu_end()
        elif now >= mn["until"]:
            self.host.log("%s: the menu's time ran out" % what)
            self.menu_pick()

    def menu_view(self):
        """(title, [(choice, whether it is the one picked now)], colour, seconds left) of the open menu, or None."""
        mn = self.menu
        if mn is None:
            return None
        d = self.menu_of(mn)
        n, sel = len(d["items"]), mn["sel"]
        top = max(0, min(sel - MENU_ROWS // 2, n - MENU_ROWS))
        head = mn["chars"][sel] if mn.get("chars") else d["title"]            # PAD-2496: what the one shown does
        return (head, tuple((d["items"][i], i == sel) for i in range(top, min(n, top + MENU_ROWS))),
                d["rgb"], max(0, int(math.ceil(mn["until"] - time.time()))))

    def video_done(self, m, won, score, paid):
        """A video mode of this mode's was played to its end: its result, then the mode's When blocks for it."""
        b = m["blocks"]
        b.vres = (1 if won else 0, int(score), int(paid))
        self.host.log("%s: its video mode is over: %s, score %d, paid %d" % (
            m["name"], "won" if won else "lost", b.vres[1], b.vres[2]))
        self.hat(m, "vdone")

    def var_changes(self, m, up):
        """When a variable changes: every change since the last look, then the scripts."""
        b = m["blocks"]
        if not b.watching:
            return
        was, b.last = b.last, list(b.var)
        if not up:
            return
        run = bool(m["running"])
        hits = [body for h, body in b.scripts
                if h[0] == "vchg" and 0 <= h[1] < len(was) and was[h[1]] != b.last[h[1]]
                and (not h[2] or b.last[h[1]] == h[3]) and _when(h[4], run)]
        for body in hits:
            self.run(m, body)

    def any_shot(self, m, name=""):
        if m["running"]:
            self.hat(m, "anyshot")
        if m["running"]:
            self.code(m, "scored", name)

    def switch(self, name, ran):
        """A switch made while a ball is in play; *ran*: {mode file: it ran before the switch}."""
        now = time.time()
        for m in self.modes:
            b = m["blocks"]
            was = ran.get(m["file"], False)
            if m.get("code_run") is not None:      # PAD-2495: its hits while it runs were shot()'s
                if not was and not m["running"]:
                    self.code(m, "idle", name)
                continue
            try:
                sw = b.names["bsw"].index(name)
            except ValueError:
                sw = -1
            if was and sw >= 0:
                b.hits[sw] = b.hits.get(sw, 0) + 1
            for h, body in b.scripts:
                if h[0] == "shot" and h[1] == sw and sw >= 0 and _when(h[2], was):
                    self.run(m, body)
                elif h[0] == "switch" and _when(h[1], was):
                    self.run(m, body)
                elif h[0] == "dhit" and _when(h[1], was) and (sw, 1) in h[2] and not self.drops.knocking(name):
                    self.run(m, body)         # PAD-2789
                elif h[0] == "combo" and _when(h[3], was) and sw >= 0:
                    c, steps = h[1], h[4]
                    p = b.cstep[c]
                    if p < len(steps) and sw in steps[p]:
                        p += 1
                    elif sw in steps[0]:
                        p = 1
                    else:
                        continue
                    b.cat[c] = now
                    if p >= len(steps):
                        b.cstep[c] = 0
                        b.chain += 1
                        self.host.log("%s: combo %d made (chain %d)" % (m["name"], c + 1, b.chain))
                        self.run(m, body)
                    else:
                        b.cstep[c] = p
            if b.lit is not None and not m["running"] and sw == b.lit[0] and self.host.playing() \
                    and self.host.can_start(m):
                self.host.log("%s: its lit switch %s: start" % (m["name"], name))
                self.host.start(m, "its lit switch")

    # ------------------------------------------------------------ PAD-2133: saved progress
    def saved(self, p):
        """pbblocks.h pb_saved: what each mode's saved variables became is put in the store (a "saved" one as
        the player's it was read for, a "saved_all" one as everyone's), then, for another player p (0: none up)
        or after a Clear, they are read again."""
        st = self.store
        if st is None:
            return
        for m in self.modes:
            b = m["blocks"]
            if not b.skey:
                continue
            if b.sv_p != -9 and b.sv_stamp == st.stamp():
                for i, k in b.skey.items():
                    if i >= len(b.var) or b.var[i] == b.sv_last.get(i, 0):
                        continue
                    if b.reset[i] == R_SAVED and b.sv_p <= 0:
                        continue
                    st.put(k, 0 if b.reset[i] == R_SAVED_ALL else b.sv_p, b.var[i])
                    b.sv_last[i] = b.var[i]
            if p != b.sv_p or b.sv_stamp != st.stamp():
                for i, k in b.skey.items():
                    if i >= len(b.var):
                        continue
                    if b.reset[i] == R_SAVED_ALL:
                        b.var[i] = st.get(k, 0, b.start_of(i))
                    elif b.reset[i] == R_SAVED:
                        b.var[i] = st.get(k, p, b.start_of(i)) if p > 0 else b.start_of(i)
                    b.sv_last[i] = b.last[i] = b.var[i]     # PAD-2369: read, not changed
                if p > 0 and p != b.sv_p:
                    self.host.log("modes: %s: saved progress of player %d read" % (m["name"], p))
                b.sv_p, b.sv_stamp = p, st.stamp()
        st.tick()

    def game_end(self):
        """The game is over: the last player's saved values are put in the store, then none are read."""
        if self.store is None:
            return
        self.saved(self.host.player_up())
        for m in self.modes:
            m["blocks"].sv_p = -9
        self.saved(0)

    def ball_end(self):
        if self.ball_done:
            return
        self.ball_done = True
        self.ball_no += 1
        self.saver.over("the ball ended")      # PAD-2743
        self.saved(self.host.player_up())      # PAD-2133: what the ball's player saved, before and after its hats
        for m in self.modes:
            b = m["blocks"]
            b.cstep = [0] * len(b.cstep)
            b.chain = 0
            self.hat(m, "ballend")
            self.code(m, "ball", "end")
            self.let_go(m)                     # PAD-2369
        self.saved(self.host.player_up())

    def ball_start(self):
        """A ball starts. The game's modes count from the game's start (none running), so one the
        game starts with the ball, a moment before this, still counts as started."""
        self.ball_done = False
        self.last_balls = -1
        if self.gm_running is None and (self.coded or any(m["blocks"].names["bgm"] for m in self.modes)):
            self.gm_running = set()
        self.saved(self.host.player_up())      # PAD-2133: the ball's player's saved values
        for m in self.coded:
            self.code(m, "ball", "start")

    def ball_saved(self):
        """PAD-2743: the game gives a drained ball back, whoever's ball save it is."""
        for m in self.modes:
            for h, body in m["blocks"].scripts:
                if h[0] == "saved" and _when(h[1], bool(m["running"])):
                    self.run(m, body)
        self.saver.saved()

    def game_start(self):
        self.saver.over("a new game")
        self.played.clear()
        self.place_after = []
        self.gm_running = None
        self.ball_done = False
        for m in self.modes:
            b = m["blocks"]
            for k in list(b.painted):
                self.host.paint(b.name_of("blamp", k), None)
            self.let_go(m)
            b.clear_game()
        self.saved(self.host.player_up())      # PAD-2133: everyone's saved values, and player 1's
        for m in self.coded:
            self.code(m, "ball", "game")

    def tick(self):
        now = time.time()
        if now - self.painted_at < 0.02:
            return
        self.painted_at = now
        h = self.host
        in_game = h.in_game()
        balls = h.balls()
        if in_game and 0 <= balls < self.last_balls:
            for m in self.modes:
                self.hat(m, "drain")
                self.code(m, "ball", "drain")
        self.last_balls = balls
        if in_game and now - self.polled >= 0.1:
            self.polled = now
            self.poll_game_modes()
        if self.place_after:
            self.place_tick(in_game)
        if self.store is not None:             # PAD-2133: a change put in the store; another player up
            self.saved(h.player_up())
        self.drops.tick(now)                   # PAD-2691
        self.menu_tick(now)                    # PAD-2369
        self.saver.tick(now)                   # PAD-2743
        if self.coded:
            self.code_tick(now, in_game)
        up = h.player_up() > 0
        for m in self.modes:
            self.var_changes(m, up)
        for m in self.modes:
            b = m["blocks"]
            for k, end in enumerate(b.t_end):
                if end and now >= end:
                    b.t_end[k] = 0.0
                    h.log("%s: timer %d ran out" % (m["name"], k + 1))
                    for hh, body in b.scripts:
                        if hh[0] == "timer" and hh[1] == k:
                            self.run(m, body)
            for hh, _body in b.scripts:
                if hh[0] == "combo" and b.cstep[hh[1]] and (now - b.cat[hh[1]]) * 1000.0 > hh[2]:
                    b.cstep[hh[1]], b.chain = 0, 0
            if m["running"]:
                for i, (hh, body) in enumerate(b.scripts):
                    if not m["running"]:
                        break
                    if hh[0] == "every" and hh[1] > 0 and now >= b.every_next.get(i, now):
                        nxt = b.every_next.get(i, now) + hh[1] / 1000.0
                        b.every_next[i] = nxt if nxt >= now else now + hh[1] / 1000.0
                        self.run(m, body)
                    elif hh[0] == "left" and m["seconds"] > 0 and i not in b.left_done and m["left"] <= hh[1]:
                        b.left_done.add(i)
                        self.run(m, body)
            if b.award_until and now >= b.award_until:
                b.award_until = 0.0
                b.lines.pop(LINE_AWARD, None)
                b.lines.pop(LINE_AWARD_SUB, None)
                h.redraw()
            if b.lit is not None and not m["running"] and in_game and b.lit[1] not in b.held:
                self.take(m, b.lit[1], OWN_LIT, rgb=b.lit[2], blink=b.lit[3], run=False)
            self.paint_shows(m, now)
            self.fx_tick(m, now)               # PAD-2369
            for k, v in list(b.held.items()):
                self.paint_one(m, k, v, now)
        self.live_look()
        for m, w in self.watched:             # PAD-2392
            self.watch_say(m, w)

    def poll_game_modes(self):
        names = set()
        for m in self.modes:
            names.update(m["blocks"].names["bgm"])
        if not names and not self.coded:
            return
        on = set(self.host.game_modes())
        if not self.coded:                     # PAD-2495: code hears of every one of the game's modes
            on &= names
        if self.gm_running is not None:
            up = self.host.side()
            for n in sorted(on - self.gm_running):
                self.played[(up, n)] = True
                self.host.log("the game's %s started" % n)
                self.played_hat(n, 0)
            for n in sorted(self.gm_running - on):
                self.host.log("the game's %s ended" % n)
                self.played_hat(n, 1)
        self.gm_running = on

    # ------------------------------------------------------------ in the place of the game's modes (PAD-2042)
    def claims(self):
        """Whether any mode has a When the game starts one of its modes script."""
        return any(h[0] == "place" for m in self.modes for h, _b in m["blocks"].scripts) or any(
            m["code_run"].place_of for m in self.coded)

    def code_place(self, m, name):
        c = m.get("code_run")
        return c is not None and not c.off and name.lower() in [n.lower() for n in c.place_of]

    def takes_place(self, name):
        """PAD-2487: whether a script takes the place of the game's *name* (lower case)."""
        return any(h[0] == "place" and (m["blocks"].name_of("bgm", h[1]) or "").lower() == name
                   for m in self.modes if not m["running"] for h, _b in m["blocks"].scripts) or any(
                       self.code_place(m, name) for m in self.coded if not m["running"])

    def place(self, mode, add):
        """The game is adding one of its modes (game.modes.add(mode)); add is the queue's own add.
        The scripts that take its place run first: True when the game's mode is held off."""
        name = type(mode).__name__
        mine = []
        for m in self.modes:
            b = m["blocks"]
            for h, body in b.scripts:
                if h[0] == "place" and (b.name_of("bgm", h[1]) or "").lower() == name.lower():
                    mine.append((m, body))
            if self.code_place(m, name):
                mine.append((m, None))
        if not mine or not self.host.in_game():
            return False
        now = self.place_by.get(name.lower())
        if now is not None and (now["running"] or any(it[2] is now for it in self.place_after)):
            self.host.log("the game's %s: held off again, %s runs in its place" % (name, now["name"]))
            return True
        before = set(id(m) for m in self.modes if m["running"])
        self.placing = {"pass": False}
        try:
            for m, body in mine:
                if body is None:
                    self.code(m, "place", name)
                else:
                    self.run(m, body)
            passed = self.placing["pass"]
        finally:
            self.placing = None
        started = [m for m in self.modes if m["running"] and id(m) not in before]
        if started:
            self.place_by[name.lower()] = started[0]
        log = self.host.log
        if passed and started:
            log("the game's %s starts when %s ends (let run)" % (name, started[0]["name"]))
            self.place_after.append((mode, add, started[0], self.ball_no))
            return True
        if passed:
            log("the game's %s: let run now" % name)
            return False
        if started:
            log("the game's %s: not started, %s runs in its place" % (name, started[0]["name"]))
        else:
            log("the game's %s: not started (its place script started nothing and did not let it run)" % name)
        return True

    def place_tick(self, in_game):
        keep = []
        for it in self.place_after:
            mode, add, m, ball = it
            if m["running"]:
                keep.append(it)
            elif not in_game or ball != self.ball_no:
                self.host.log("the game's %s: not started after %s - the ball ended first"
                              % (type(mode).__name__, m["name"]))
            else:
                self.host.log("the game's %s starts after %s (let run)" % (type(mode).__name__, m["name"]))
                try:
                    add(mode)
                except Exception as e:        # noqa: BLE001
                    self.host.log("the game's %s did not start: %r" % (type(mode).__name__, e))
        self.place_after = keep

    def played_hat(self, name, ended):
        for m in self.modes:
            b = m["blocks"]
            self.code(m, "game_mode", name, not ended)
            for h, body in b.scripts:
                if h[0] == "played" and b.name_of("bgm", h[1]) == name and h[2] == ended:
                    self.run(m, body)

    # ------------------------------------------------------------ the screen
    def screen(self, m):
        """What the panel shows of the mode's blocks: (panel on, the number in place of its total or None,
        {line: (text, rgb)})."""
        b = m.get("blocks")
        if b is None:
            return True, None, {}
        lines = dict(b.lines)
        if self.gauge is not None and self.gauge[0] is m and self.host.text_only():       # PAD-2369
            _m, pips, rgb, lit = self.gauge
            lines[LINE_GAUGE] = (" ".join("O" * lit + "-" * (pips - lit)), rgb)
        return b.panel_on, b.prog, lines


class Saver(object):
    """PAD-2743: a mode's ball save with its light, its grace, its limit and its stop.  The game's own ball save does
    the saving: its timer is kept at what ours has left, light and grace together, and a longer one of the game's own
    goes on when ours is over.  The light is ours for as long as it runs: lit, blinking at the end, dark in the grace."""

    def __init__(self, blocks):
        self.b, self.on = blocks, False

    def lit(self):
        """Whether one is on, as the light says: the grace is not told."""
        return self.on and time.time() < self.end

    def start(self, m, s):
        _w, secs, flash, grace, _manual, keep, most, lamps = s
        h, now = self.b.host, time.time()
        if keep and self.lit():
            h.log("%s: ball save: one is running with %.1f s left, kept as it is" % (m["name"], self.end - now))
            return
        left = h.save_left()
        if left is None or secs < 1 or not h.in_game():
            h.log("%s: ball save refused: %s" % (m["name"], "no ball is in play" if left is not None else
                                                 "this game has no ball save to ask"))
            return
        if self.on:
            self.light(None)
        else:
            self.game_end = now + left                   # the game's own, which ours never cuts short
        names = [m["blocks"].name_of("blamp", i) for i in lamps]
        self.m, self.lamps = m, [n for n in names if n]
        self.flash, self.grace, self.most, self.n = flash / 1000.0, grace / 1000.0, most, 0
        self.end, self.on, self.state = now + secs, True, None
        self.ask(now)
        h.log("%s: ball save %d s, flashing its last %d ms, grace %d ms, light %s, %s" % (
            m["name"], secs, flash, grace, ", ".join(self.lamps) or "none",
            "at most %d saved" % most if most else "no limit"))
        self.tick(now)

    def ask(self, now):
        """The game's saver to what is left of ours, in its whole seconds."""
        want = int(max(self.end + self.grace, self.game_end) - now + 0.99)
        if self.b.host.save_left() != want:
            self.b.host.save_set(want)

    def stop(self, m):
        now = time.time()
        if not self.on:
            return
        if self.end > now + self.flash:
            self.end = now + self.flash
            self.ask(now)
        self.b.host.log("%s: ball save stopped: %d ms of its light left, then %d ms of grace" % (
            m["name"], max(0, self.end - now) * 1000, self.grace * 1000))
        self.tick(now)

    def light(self, how):
        for n in self.lamps:
            self.b.host.paint(n, how)

    def tick(self, now):
        if not self.on:
            return
        left = self.end - now
        if left + self.grace <= 0:
            self.over("its time is up")
            return
        if left > 0 and not left - 1 <= (self.b.host.save_left() or 0):
            self.ask(now)
        state = 0 if left <= 0 else 2 + int(now * 8) % 2 if left <= self.flash else 1
        if state != self.state:
            was, self.state = self.state, state
            if min(state, 2) != min(was if was is not None else -1, 2):
                self.b.host.log("ball save: the light %s" % ("is out", "is on", "blinks")[min(state, 2)])
            self.light(0xffffff if state in (1, 3) else 0)

    def saved(self):
        if not self.on:
            return
        self.n += 1
        self.b.host.log("ball save of %s: ball %d saved" % (self.m["name"], self.n))
        if self.most and self.n >= self.most:
            self.over("its limit is reached")
        else:
            self.ask(time.time())                        # some games end their save with the ball it gave back

    def over(self, why):
        if not self.on:
            return
        self.on = False
        self.light(None)
        rest = self.game_end - time.time()
        if why != "the ball ended" and self.b.host.save_left():
            self.b.host.save_set(max(0, int(rest + 0.99)))
        self.b.host.log("ball save of %s over (%s): %d saved" % (self.m["name"], why, self.n))


def _when(when, ran):
    return when == WHEN_ANY or (when == WHEN_RUNNING and ran) or (when == WHEN_IDLE and not ran)


def load(path, name="mode"):
    with open(path) as f:
        return Program(f.read(), name)


# ============================================================================ the host over padmodes_proc's runtime
class Drops(object):
    """PAD-2691: drop targets stood up, or knocked down.  One entry a coil, fired a third of a second apart so two never
    pull at once; a coil at most once a second.  One already where it was asked to be is left alone, and one that did
    not get there is tried again, three times in all.  Only with a ball in play and no tilt."""

    def __init__(self, host):
        self.h, self.q, self.last, self.gap = host, [], {}, 0.0
        self.said = False                     # PAD-2748: a switch not known yet was logged

    def ask(self, m, up, coil, down_is, sw):
        # the newest word on a target is the one that counts
        self.q = [d for d in self.q if d["coil"] != coil and not set(d["sw"]) & set(sw)]
        self.q.append({"m": m, "up": bool(up), "coil": coil, "down_is": bool(down_is), "sw": list(sw), "tries": 0, "due": 0.0})

    def knocking(self, name):
        """PAD-2789: a mode's own coil is knocking this target down: its switch is no ball's hit."""
        return any(not d["up"] and d["tries"] and name in d["sw"] for d in self.q)

    def state(self, sw, who):
        """PAD-2748: 0 every one of these targets is up, 2 every one is down, 1 some are; None: not known (said once)."""
        on = [(self.h.switch_on(n) if n else None, d) for n, d in sw]
        if not on or any(v is None for v, _d in on):
            if not self.said:
                self.said = True
                self.h.log("%s: a drop target's switch is not known yet: it is neither up nor down" % who)
            return None
        down = sum(bool(v) == bool(d) for v, d in on)
        return 2 if down == len(on) else 1 if down else 0

    def there(self, d):
        """True: its targets are where they were asked to be; None: nothing can tell."""
        on = [self.h.switch_on(n) if n else None for n in d["sw"]]
        if not on or None in on:
            return None
        return all((v == d["down_is"]) != d["up"] for v in on)

    def tick(self, now):
        if not self.q:
            return
        live = self.h.playing()
        for d in list(self.q):
            who, way = "%s: drop targets, coil %s: " % (d["m"]["name"], d["coil"]), "up" if d["up"] else "down"
            if not live:
                self.h.log(who + "left alone (no ball in play)")
                self.q.remove(d)
                continue
            if now < d["due"] or now < self.gap:
                continue
            there = self.there(d)
            if there or (there is None and d["tries"]):
                self.h.log(who + ("asked " if there is None else "" if d["tries"] else "already ") + way)
                self.q.remove(d)
            elif d["tries"] >= 3:
                self.h.log(who + "not %s after 3 tries" % way)
                self.q.remove(d)
            elif now - self.last.get(d["coil"], -9.0) >= 1.0:
                d["tries"] += 1
                d["due"], self.gap, self.last[d["coil"]] = now + 1.0, now + 0.3, now
                self.h.coil(d["m"], d["coil"], 0)


class Host(object):
    """What the blocks ask of the game, over PadRuntime (padmodes_proc.py) and its helpers *fn*."""

    def __init__(self, rt, fn):
        self.rt, self.fn = rt, fn

    def log(self, msg):
        self.fn["log"](msg)

    def playing(self):
        return self.rt.pad_playing()

    def in_game(self):
        g = self.rt.game
        try:
            return g.current_player() is not None and bool(getattr(self.rt, "ball_live", False))
        except Exception:
            return False

    def game_show(self, name, over):
        """PAD-2369: plays the game's own light show *name* with the game's player, over the lamps as they are;
        -> what stops it.  *over* is called when it has run through."""
        game = self.rt.game

        def relight():                        # the lamps the show left go back to what the game's modes want
            main = getattr(sys.modules.get("game.modes.main") or sys.modules.get("game.Main"), "Main", None)
            for g in (game, getattr(main, "instance", None)):
                if hasattr(g, "update_lamps"):
                    g.update_lamps()
                    return

        def done(*_a):
            relight()
            over()
        if name.startswith("seq_lightshow_"):                  # The Big Lebowski
            show = getattr(__import__("game.modes", fromlist=["Assets"]).Assets.instance, name).lightshow
        elif name.endswith((".lampshow", ".lightshow")):       # American Pinball, Alice Cooper
            try:
                from ApiLib.lightshow import LightShow
            except ImportError:                                # the game's lightshow, not the one beside this file
                import imp
                here = os.path.dirname(os.path.abspath(__file__))
                found = imp.find_module("lightshow", [p for p in sys.path if os.path.abspath(p or ".") != here])
                LightShow = imp.load_module("pad_game_lightshow", *found).LightShow
            show = LightShow(name, game)
        else:                                                  # Rick and Morty
            from procgame.LEDs import LEDshow
            show = LEDshow(game, actions=__import__("assets.lampshows." + name, fromlist=["actions"]).actions)
            show.play(callback=done)
            return show.stop
        show.add(False, done)                 # play() would drop the shows the game runs, on some of them

        def stop():
            show.stop()
            relight()
        return stop

    def can_start(self, m):
        return self.rt.pad_playing() and not self.rt.pad_blocked(m)

    def start(self, m, why):
        self.log("%s: started by %s" % (m["name"], why))
        self.rt.pad_earned(m, why)

    def stop(self, m, why):
        self.rt.pad_stop(m, why)

    def award(self, points):
        return self.fn["award"](self.rt.game, points)

    def balls(self):
        return self.fn["balls"](self.rt.game)

    def player(self):
        return self.fn["player"](self.rt.game) + 1

    def setting(self, m, key):
        """PAD-2367: the mode's own row: its number, or the choice's place."""
        f = self.fn.get("setting")
        return f(m, key) if f is not None and key else 0

    def all_played(self, m):
        """PAD-2367: how many of its start_all modes the player up has played."""
        f = self.fn.get("all_played")
        return f(m) if f is not None else 0

    def player_up(self):
        """PAD-2133: the player up (1..), or 0 when no game is on."""
        try:
            if self.rt.game.current_player() is None:
                return 0
            return max(0, self.player())
        except Exception:
            return 0

    def side(self):
        """Whose "played" marks: the player up's, or in a co-op or teams game their side's (PAD-2137)."""
        f = self.fn.get("side")
        return f(self.rt.game) if f is not None else self.player()

    def multiball(self, m, balls, save):
        have = max(1, self.balls())
        if balls > have:
            self.rt.pad_add_balls(m, balls - have)
        self.log("%s: multiball, %d balls asked for (%d in play), ball save %d s" % (m["name"], balls, have, save))
        if save > 0:
            self.rt.pad_ball_save(m, save, balls=max(2, balls))

    def hold(self, m, on):                     # PAD-2367
        self.rt.mix.hold(m, bool(on))

    def hear(self, m, every):
        self.rt.mix.hear(m, bool(every))

    def duck(self, m, keep):
        self.rt.mix.duck(m, keep)

    def ball_save(self, m, secs):
        self.rt.pad_ball_save(m, secs)

    def save_left(self):                       # PAD-2743: the game's own ball save: seconds left, None: it has none
        try:
            return self.fn["save_left"](self.rt.game)
        except Exception as e:                 # noqa: BLE001
            self.log("the game's ball save cannot be read: %r" % (e,))
            return None

    def save_set(self, secs):
        try:
            self.fn["save_set"](self.rt.game, secs)
        except Exception as e:                 # noqa: BLE001
            self.log("the game's ball save cannot be set: %r" % (e,))

    def game_sound(self, m, name):
        self.rt.pad_sound(m, "blocks", name)

    def file_sound(self, m, name):
        self.rt.pad_sound_file(m, "blocks", name)

    def music(self, m, name):
        rt = self.rt
        m.setdefault("music0", m.get("music"))
        if m.get("music_on"):
            rt.pad_music(m, False)
        m["music"] = name or m.get("music0")
        if m["music"]:
            rt.pad_music(m, True)

    def switch_on(self, name):                 # PAD-2691: is the switch made (P-ROC's "active"), None: not known
        try:
            sw = self.fn["item"](getattr(self.rt.game, "switches", None), name)
            return None if sw is None else bool(sw.is_active())
        except Exception:                      # noqa: BLE001
            return None

    def coil(self, m, name, ms):
        rt = self.rt
        c = rt._pad_coil_item(name)
        if c is None:
            self.log("%s: coil %s is not one of this game's coils" % (m["name"], name))
            return
        try:
            if ms > 0:
                ms = max(100, min(5000, ms))
                rt.mix.ours(True)              # PAD-2367: hold_ball lets the mode's own coil through
                c.patter(on_time=8, off_time=24, original_on_time=0, now=True)
                m["held"] = (c, time.time() + ms / 1000.0)
                self.log("%s: coil %s held %d ms" % (m["name"], c.name, ms))
            else:
                rt.mix.ours(True)
                c.pulse()
                self.log("%s: coil %s pulsed" % (m["name"], c.name))
        except Exception as e:                # noqa: BLE001
            self.log("%s: coil %s failed: %r" % (m["name"], name, e))
        finally:
            rt.mix.ours(False)

    def paint(self, name, rgb):
        """A lamp of the game's in our colour (0xRRGGBB), or handed back (None)."""
        g = self.rt.game
        item = self.fn["item"]
        led = item(getattr(g, "leds", None), name)
        try:
            if led is not None and getattr(g, "LEDs", None) is not None:
                ctl = g.LEDs
                if rgb is None:
                    ctl.disable(led.name, priority=self.fn["priority"])
                else:
                    ctl.enable(led.name, priority=self.fn["priority"], color="%06x" % rgb)
                return
            lamp = item(getattr(g, "lamps", None), name)
            if lamp is not None:
                if rgb:
                    lamp.enable()
                else:
                    lamp.disable()
                if rgb is None and hasattr(g, "update_lamps"):
                    g.update_lamps()
        except Exception as e:                # noqa: BLE001
            self.log("lamp %s failed: %r" % (name, e))

    def has_lamp(self, name):
        """PAD-2495: whether the game has that lamp."""
        g, item = self.rt.game, self.fn["item"]
        return item(getattr(g, "leds", None), name) is not None or item(getattr(g, "lamps", None), name) is not None

    def game_modes(self):
        return set(self.fn["running"](self.rt.game, self.rt))

    def live_switches(self, m, program):      # PAD-2746: a changed mode's switches and places, "" or why not
        return self.rt.pad_live_switches(m, program)

    def redraw(self):
        self.rt.panel_key = None

    # ------------------------------------------------------------ PAD-2369
    def online_add(self, m, count, n):
        self.fn["online"](m, count, n)

    def video_playing(self):
        return self.rt.pad_video is not None

    def flippers(self):
        self.rt.pad_flips()

    def menu_hold(self, m, on):
        self.rt.pad_menu_hold(m, on)

    def clip(self, m, name, loop):
        return self.rt.pad_block_clip(m, name, loop)

    def text_only(self):
        return self.fn["text_only"]()
