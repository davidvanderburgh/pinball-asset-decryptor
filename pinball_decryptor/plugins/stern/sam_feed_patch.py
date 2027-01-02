"""Puts the score feed (tools/sam_feed, PAD-2756) into a Stern SAM game file: sam_feed.c, and with initials sam_ask.c.

The game's places are found by their code, not by address, so one build serves every SAM title and version: each place
has to be found exactly once, and a file where one is not is refused (:class:`NotFound`) and left alone.

The program sits at the start of the file, which the CPU sees at 0x04000000 and runs from a copy at 0. The feed goes
into unused 0xFF filler, and a jump replaces the first two instructions of each hooked place; the feed runs those two
itself, so only instructions that work at any address are ever moved."""
import os
import re
import struct
from dataclasses import dataclass, field

FLASH = 0x04000000
#: the part of the file every SAM game keeps its program in, and the part the CPU always sees (the rest is banked)
PROGRAM, FIXED = 0x140000, 0x800000
LIVE, INITIALS = 1, 2
HEAD, ASK_HEAD = "<8I 13I 48s 16s", "<4I 27I"
MAGIC, ASK_MAGIC = 0x44454546, 0x4B534146
#: the processor's first serial port: the CPU board's SERIAL A plug (J4)
PORT_A = 0xFFFD0000
NOP = 0xE1A00000
#: the tune for "Send scores?" in the games that have no high score music: the number the game plays it by
TUNES = {"wof_500": 29}
#: the scheduler's ticks a second
TICK_HZ = 60
JUMP = 0xE51FF004                       # ldr pc, [pc, #-4]


class NotFound(ValueError):
    """This game's program does not look like the SAM games the feed knows."""


@dataclass
class Sites:
    """Where one game keeps what the feed needs. Program addresses are file offsets."""
    players: int = 0                    # RAM byte: how many play
    up: int = 0                         # RAM byte: whose turn it is
    score: int = 0
    kind: int = 0                       # 0: u32 each; 1: u32 + a byte of 4000000000s; 2: u64
    printf: int = 0                     # 0: The Walking Dead, whose own console is on another port
    flags: int = 0
    tick: int = 0
    open: int = 0
    is_open: int = 0
    sleep: int = 0
    page: int = 0
    fields: tuple = ()                  # player, award, letters, how many, alphabet, alphabet shown
    alphabets: tuple = ()
    audit: int = 0
    hsbuf: int = 0
    hsbuf_reg: int = 0
    hsdone: int = 0
    match: int = 0
    step: int = 0
    table: int = 0                      # file offset: the word in the table of pages that names the initials page's
    drawn: int = 0                      # ... and the function it names, a RAM address
    flippers: int = 0
    clear: int = 0
    flip: int = 0
    surface: int = 0
    start: int = 0
    play: int = 0
    clicks: tuple = (0, 0, 0)           # RAM: the sounds of the left flipper, the right one and Start on that page
    post: int = 0
    listeners: int = 0
    events: tuple = (0, 0)              # letters are about to be typed, they have been
    hooks: tuple = field(default=(), repr=False)


def _norm(w):
    """An instruction without what differs from build to build: a branch's distance, a literal's."""
    if w & 0x0E000000 == 0x0A000000:
        return w & 0xFF000000
    if w & 0x0F7F0000 == 0x051F0000:
        return w & 0xFFFFF000
    return w


_PLAYERS = (0xE92D4010, 0xE59F4000, 0xE5D43000, 0xE2433001, 0xE3530003, 0x9A000000)
_IS_OPEN = (0xE51F3000 | 0x800000, 0xE1D320B0, 0xE1A00800, 0xE1520820, 0x13A00000, 0x03A00001, 0xE1A0F00E)
_PRINTF = (0xE92D000F, 0xE92D4010, 0xE59F4000, 0xE59D1008, 0xE1A00004, 0xE28D200C, 0xEB000000, 0xE1A00004, 0xEB000000)
_STEP = (0xE5902000, 0xE1510002, 0x0A000000)


class _Program:
    def __init__(self, data):
        self.w = struct.unpack("<%dI" % (PROGRAM // 4), bytes(data[:PROGRAM]).ljust(PROGRAM, b"\xff"))
        self.n = [_norm(w) for w in self.w]
        self.calls = {}
        for i, w in enumerate(self.w):
            if w & 0x0F000000 == 0x0B000000:
                self.calls.setdefault(self.call(i * 4), []).append(i * 4)

    def call(self, a):
        """The function the ``bl`` at *a* calls, or None."""
        w = self.w[a // 4]
        if w & 0x0F000000 != 0x0B000000:
            return None
        off = w & 0xFFFFFF
        return a + 8 + 4 * (off - ((off & 0x800000) << 1))

    def literal(self, a):
        w = self.w[a // 4]
        if w & 0x0F7F0000 != 0x051F0000:
            return None
        t = a + 8 + (w & 0xFFF if w & 0x800000 else -(w & 0xFFF))
        return self.w[t // 4] if 0 <= t < PROGRAM and t % 4 == 0 else None

    def jump(self, a):
        """Where the unconditional ``b`` at *a* goes, or None."""
        off = self.w[a // 4] & 0xFFFFFF
        return a + 8 + 4 * (off - ((off & 0x800000) << 1)) if self.w[a // 4] >> 24 == 0xEA else None

    def find(self, words):
        first, n = words[0], len(words)
        return [i * 4 for i, w in enumerate(self.n) if w == first and tuple(self.n[i:i + n]) == tuple(words)]

    def start(self, a):
        while a > 0 and self.w[a // 4] & 0xFFFF4000 != 0xE92D4000:
            a -= 4
        return a


def _one(found, what):
    if len(found) != 1:
        raise NotFound("the game's %s: %s" % (what, "not found" if not found else "found %d times" % len(found)))
    return found[0]


def movable(w):
    """True when the instruction *w* does the same anywhere: no branch, and nothing that reads or writes the PC."""
    kind = w >> 25 & 7
    if w >> 28 == 15 or kind >= 5:                          # branches, coprocessor, swi
        return False
    if kind == 4:                                           # ldm / stm
        return w >> 16 & 15 != 15 and not (w >> 20 & 1 and w & 0x8000)
    if w >> 16 & 15 == 15 or w >> 12 & 15 == 15:
        return False
    return kind in (1, 2) or w & 15 != 15


def _rotated(w):
    v, r = w & 0xFF, (w >> 8 & 15) * 2
    return (v >> r | v << (32 - r)) & 0xFFFFFFFF if r else v


def _page_fields(p, at):
    """Follow the code after the page's opening at *at* as it runs for three letters (the ``eq`` paths are the ten
    letter ones, and the page not opening): ``([(kind, offset, value or None, address)], where it waits)``."""
    reg, base, out, a, steps = {}, p.w[at // 4 + 1] >> 12 & 15, [], at + 4, 0
    while steps < 80:
        steps += 1
        w, here = p.w[a // 4], a
        a += 4
        cond = w >> 28
        if cond not in (1, 14):                             # ne and always run, eq does not
            continue
        if w & 0x0F000000 == 0x0A000000:
            off = w & 0xFFFFFF
            a = here + 8 + 4 * (off - ((off & 0x800000) << 1))
            continue
        if w & 0x0F000000 == 0x0B000000:
            if reg.get(0) is not None and p.call(here) in p.is_open:
                return out, here
            reg[0] = None
            continue
        rn, rd = w >> 16 & 15, w >> 12 & 15
        if w & 0x0FE00000 == 0x03A00000:
            reg[rd] = _rotated(w)
        elif w & 0x0FE00000 in (0x02800000, 0x02400000):
            sign = 1 if w & 0x00800000 else -1
            reg[rd] = None if reg.get(rn) is None else reg[rn] + sign * _rotated(w)
        elif w & 0x0FF00FF0 == 0x01A00000:
            reg[rd] = reg.get(w & 15)
        elif w & 0x0F500000 in (0x05000000, 0x05400000):
            if rn == base:
                out.append(("b" if w & 0x00400000 else "w", w & 0xFFF, reg.get(rd), here))
        elif w & 0x0F5000F0 == 0x014000B0:
            if rn == base:
                out.append(("h", (w >> 4 & 0xF0) | w & 15, reg.get(rd), here))
        elif w & 0x0F7F0000 == 0x051F0000:
            reg[rd] = p.literal(here)
        elif w & 0x0FF00000 != 0x03500000:                  # not a compare: whatever it makes is not known here
            reg[rd] = None
    raise NotFound("the game's initials page: its code goes on too long")


def _question(p, s):
    """What the "SEND SCORES?" page needs: it stands in for the initials page, and uses what that one uses."""
    what = "the game's initials page: its program is not the one this feed knows"
    # the start of the RAM part's contents in the file: it is set up beside that RAM's address
    ram = next((i for i in range(1, 0x200) if p.w[i] == 0x01000000), None)
    body = next((t for t in map(p.jump, range(s.open, s.open + 0x20, 4)) if t is not None), None)
    if ram is None or body is None:
        raise NotFound(what)
    ram = p.w[ram - 1]

    def at(v):
        return v - 0x01000000 + ram if 0x01000000 <= v < 0x01100000 else -1

    tables = set()
    for a in range(max(0, body - 0x4F0), body + 0x100, 4):
        v = p.literal(a)
        if v is None or not FLASH <= v < FLASH + PROGRAM - 0x800 or v % 4:
            continue
        word = v - FLASH + s.page * 8
        f = at(p.w[word // 4])
        if 0 <= f < PROGRAM - 0x1000 and f % 4 == 0 and p.w[word // 4 + 1] == 0xF40002 and p.w[f // 4] >> 16 == 0xE92D:
            tables.add(word)
    s.table = _one(sorted(tables), "table of pages")
    s.drawn = p.w[s.table // 4]
    first = at(s.drawn)
    last = next((a for a in range(first + 0x300, first + 0x1000, 4) if p.w[a // 4] & 0xFFFF8000 == 0xE8BD8000), None)
    if last is None:
        raise NotFound(what)

    def called(a):                                          # a program in RAM: its calls are from there
        t = p.call(a)
        return None if t is None else (t + s.drawn - first) & 0xFFFFFFFF

    def code(v):                                            # the place in the file of a function it calls
        return at(v) if v >= 0x01000000 else v

    calls = [a for a in range(first, last, 4) if called(a) is not None]
    if len(calls) < 8:
        raise NotFound(what)
    # the flippers are read twice alike: push {r4, lr}; mov r4, r0; bl; strb r0, [r4, #1]; strb r0, [r4]
    init = code(called(calls[2]))
    reads = [0xE92D4010, 0xE1A04000, 0xE5C40001, 0xE5C40000]
    if not 0 <= init < PROGRAM - 20 or [p.w[init // 4 + i] for i in (0, 1, 3, 4)] != reads:
        raise NotFound(what)
    s.flippers = (p.call(init + 8) + called(calls[2]) - init) & 0xFFFFFFFF
    # Start's count is set to 0, and every picture starts black
    zero = p.w[calls[3] // 4 + 2]
    s.start, s.clear = p.literal(calls[3] + 4) or 0, called(calls[4])
    if zero & 0xFFF00FFF != 0xE5C00000 or not s.start:
        raise NotFound(what)
    clear = code(s.clear)
    s.surface = p.literal(clear) or 0
    if p.literal(clear + 4) != 0x01080000 or p.w[clear // 4 + 2] & 0xFFF0FFFF not in (0xE5900000, 0xE1D000B0) \
            or p.w[clear // 4 + 3] & 0xFFF0FFFF != 0xE0800600:
        raise NotFound(what)
    shown = [a for a in calls[5:] if p.w[a // 4 - 1] == 0xE3A00001]
    s.flip = called(_one(shown, "initials page"))
    # its sounds, in the order of its program: the countdown, left, right, select
    sounds, reg = [], {}
    for a in range(calls[4], last, 4):
        w = p.w[a // 4]
        if p.literal(a) is not None:
            reg[w >> 12 & 15] = p.literal(a)
        elif w & 0xFFF00FFF == 0xE1D000B0 and reg.get(w >> 16 & 15, s.surface) != s.surface:
            if reg[w >> 16 & 15] not in sounds:
                sounds.append(reg[w >> 16 & 15])
    if len(sounds) != 4 or sounds[2] != sounds[1] + 2:
        raise NotFound(what)
    s.clicks = tuple(sounds[1:])
    s.play = _one(list({called(a) for a in calls[5:] if p.w[a // 4 - 1] & 0xFFF0FFFF == 0xE1D000B0}),
                  "initials page's sounds")
    # around it the game says so to all its parts, and its music listens: mov r0, #event; mov r1, details; bl
    before = s.hsbuf - 0x48
    after = next((a for a in range(s.hsdone + 8, s.hsdone + 0x28, 4) if p.call(a) is not None), None)
    first, then = p.w[before // 4 - 2], p.w[s.hsdone // 4]
    if after is None or p.call(before) is None or p.call(before) != p.call(after) \
            or first & 0xFFFFFF00 != 0xE3A00000 or then != first + 1:
        raise NotFound("the game's initials page: its music is not where this feed knows")
    s.listeners = p.literal(p.call(before) + 0x20) or 0      # past "is there such an event?"
    if p.w[p.call(before) // 4 + 9] & 0xFFF00FFF != 0xE7900100 or not s.listeners:
        raise NotFound("the game's initials page: its music is not where this feed knows")
    s.post, s.events = p.call(before), (first & 0xFF, then & 0xFF)


def find(data):
    """The :class:`Sites` in a game file's bytes; :class:`NotFound` when a place is missing or not alone."""
    p = _Program(data)
    s = Sites()
    # how many play and whose turn it is: two copies of the same little function, told apart by the byte they read
    both = p.find(_PLAYERS)
    count = _one([a for a in both if (p.literal(a + 4) or 0) >> 16 == 0x211], "number of players")
    s.players = p.literal(count + 4)
    s.up = p.literal(_one([a for a in both if a != count], "player up") + 4)
    # the audit that adds up the final scores at the end of a game
    audits = []
    for c in p.calls.get(count, ()):
        a = p.start(c)
        body = range(a, a + 0x120, 4)
        tables = [v for v in map(p.literal, body) if v and v >> 16 == 0x211]
        if c - a == 8 and tables and len(p.calls.get(a, ())) == 1 and any(
                p.w[x // 4] & 0xFFFFFF00 == 0xE3A00000 for x in body):
            audits.append((a, max(tables)))
    s.audit, s.score = _one(audits, "final scores")
    words = p.w[s.audit // 4:s.audit // 4 + 72]
    if not any(w & 0xFFF00FF0 == 0xE7900100 for w in words[:20]):
        s.kind = 1 if any(w & 0xFFF00FFF == 0xE5D00004 for w in words) else 2
    # after it: ..., the high scores, the match
    run, a = [], p.calls[s.audit][0]
    while p.call(a) is not None:
        run.append(p.call(a))
        a += 4
    if len(run) < 3:
        raise NotFound("the game's end of game steps: not found")
    high, s.match = run[-2], run[-1]
    if sum(p.w[a // 4] & 0xFFF00FFF == 0xE3800040 for a in range(high, high + 0x100, 4)) != 1:
        raise NotFound("the game's high scores: it does not hold Start off while letters are typed")
    p.is_open = p.find(_IS_OPEN)
    # the page a high scorer types their letters on: opened with (page, 0, 0), its fields filled in, then waited for
    pages = []
    for a in range(high, high + 0x800, 4):
        w = p.w[a // 4 - 3:a // 4 + 2]
        if p.call(a) is None or w[0] & 0xFFFFFF00 != 0xE3A00000 or w[1] != 0xE3A01000 or w[2] != 0xE1A02001 \
                or w[4] & 0xFFF00FFF != 0xE2500000:
            continue
        got, wait = _page_fields(p, a)
        kinds = "".join(sorted(k for k, *_ in got))
        if kinds == "bbhhww":
            pages.append((a, w[0] & 0xFF, got, wait))
    at, s.page, got, wait = _one(pages, "initials page")
    s.open, s.is_open = p.call(at), p.call(wait)
    who, many = [g for g in got if g[0] == "b"]
    award, letters = sorted(g for g in got if g[0] == "w")
    abc, shown = sorted(g for g in got if g[0] == "h")
    if many[2] != 3 or abc[2] is None or shown[2] is None:
        raise NotFound("the game's initials page: not the page this feed knows")
    s.fields = (who[1], award[1], letters[1], many[1], abc[1], shown[1])
    s.alphabets = (abc[2], shown[2])
    s.hsbuf, s.hsbuf_reg = letters[3] - 4, p.w[letters[3] // 4] >> 16 & 15
    s.hsdone = wait + 12
    s.sleep = _one(list({p.call(x) for x in range(wait - 12, wait, 4) if p.call(x) is not None}), "sleep")
    if p.w[wait // 4 + 1] != 0xE31000FF or p.w[wait // 4 + 2] >> 24 != 0x1A:
        raise NotFound("the game's initials page: its wait is not the one this feed knows")
    # the scheduler's step, and the tick it waits for
    step = _one(p.find(_STEP), "scheduler")
    s.tick = p.literal(step - 4) or 0
    s.step = _one([f for f in [next((p.call(a) for a in range(step + 12, step + 32, 4) if p.call(a) is not None),
                                    None)] if f is not None], "scheduler step")
    # "is a game on", as the game asks before it adds points
    ask = _one([i * 4 for i, w in enumerate(p.w) if w == 0xE31C0E21], "play state")
    s.flags = _one([v for v in map(p.literal, range(ask - 0x20, ask, 4)) if v is not None], "play state")
    # the game's own printf to SERIAL A. The Walking Dead's is on the port its node boards use, and leaves A alone
    prints = p.find(_PRINTF)
    if prints or PORT_A in p.w:
        s.printf = _one(prints, "serial port")
    _question(p, s)
    s.hooks = (s.audit, s.hsbuf, s.hsdone, s.match, s.step)
    for h in s.hooks:
        if not (movable(p.w[h // 4]) and movable(p.w[h // 4 + 1])):
            raise NotFound("the game's code at 0x%x: it cannot be moved" % h)
    return s


def blob_path(name="sam_feed.bin"):
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "resources", "sam_feed", name)


def _program(name, magic, entries):
    """One of the feed's programs, and where the places it lists at its start are."""
    with open(blob_path(name), "rb") as f:
        blob = bytearray(f.read())
    got, size, *entry = struct.unpack_from("<%dI" % (2 + entries), blob)
    if got != magic or size != len(blob):
        raise ValueError("the score feed program is damaged")
    return blob, entry


def _room(data, size, taken=(0, 0)):
    """Where *size* bytes of filler are: after the program, else at the end of the part of the file that is always
    there (Family Guy's gap after its program is too small)."""
    for start, stop in ((0x80000, PROGRAM), (FIXED - 0x10000, min(FIXED, len(data)))):
        gaps = []
        for m in re.finditer(rb"\xff{%d,}" % size, bytes(data[start:stop])):
            at = (start + m.start() + 16 + 15) // 16 * 16   # clear of what is before it, whose own end can be 0xFF
            if taken[0] - 16 < at + size and at < taken[1] + 16:
                at = (taken[1] + 16 + 15) // 16 * 16        # the image has nothing there yet
            if at + size <= start + m.end():
                gaps.append((m.end() - m.start(), at))
        if gaps:
            return max(gaps)[1]
    raise NotFound("this game file has no room for the score feed")


def _marked(image):
    """True when a feed is in the file already: its first word, at one of the places :func:`_room` gives."""
    word = struct.pack("<I", MAGIC)
    return any(m.start() % 16 == 0 for a, b in ((0x80000, PROGRAM), (FIXED - 0x10000, FIXED))
               for m in re.finditer(re.escape(word), bytes(image[a:b])))


def _text(s, size):
    s = "".join(c for c in str(s) if " " <= c <= "~" and c not in '"\\')
    return s.encode("ascii")[:size - 1]


def patch(image, game, port, initials=False, live=False, tick_hz=TICK_HZ):
    """Put the feed into *image* (a bytearray of the whole game file, its checksums still to be made again).
    *game* and *port* are the names in each report. Returns ``[(start, end, how much the sum of its bytes changed)]``,
    as ``sam_sound.fix_checksums`` takes it."""
    if _marked(image):
        raise NotFound("this game file has the score feed already. Extract the game's original file")
    s = find(image)
    # a game that never uses SERIAL A itself has the feed program that does
    blob, entry = _program("sam_feed.bin" if s.printf else "sam_feed_port.bin", MAGIC, 6)
    at = _room(image, len(blob))
    changed = []

    def put(where, new):
        changed.append((where, where + len(new), sum(new) - sum(image[where:where + len(new)])))
        image[where:where + len(new)] = new

    def hook(blob, at, entry, site):
        """The jump at *site* to *entry* of the program *blob*, which takes over the two instructions it replaces."""
        first = entry + _nops(blob, entry)
        blob[first:first + 8] = image[site:site + 8]
        _go_on(blob, first, site + 8)
        return site, struct.pack("<II", JUMP, FLASH + at + entry)

    jumps, letters = [], 0
    jumps.append(hook(blob, at, entry[0], s.audit))
    if initials:
        jumps.append(hook(blob, at, entry[1], s.match))
    if live:
        jumps.append(hook(blob, at, entry[2], s.step))
    if initials:
        jumps.append(hook(blob, at, entry[3], s.hsbuf))
        struct.pack_into("<I", blob, entry[3] + 16, NOP | s.hsbuf_reg)       # mov r0, the page
        jumps.append(hook(blob, at, entry[4], s.hsdone))
        tune = TUNES.get(port[:7])                       # its French, German and Italian files too
        ask, (page, letters) = _program("sam_ask_tune.bin" if tune else "sam_ask.bin", ASK_MAGIC, 2)
        there = _room(image, len(ask), (at, at + len(blob)))
        _go_on(ask, page, s.drawn)
        jumps.append((s.table, struct.pack("<I", FLASH + there + page)))
        struct.pack_into(ASK_HEAD, ask, 0, ASK_MAGIC, len(ask), page, letters, s.tick, s.open, s.is_open,
                         s.sleep, s.page, *s.fields, *s.alphabets, s.flippers, s.clear, s.flip, s.surface, s.start,
                         s.play, *s.clicks, s.post, s.listeners, tune or s.events[0], s.events[1], FLASH + at + entry[5])
        letters += FLASH + there
    options = (LIVE if live else 0) | (INITIALS if initials else 0)
    struct.pack_into(HEAD, blob, 0, MAGIC, len(blob), *entry, s.players, s.up, s.score, s.kind, s.printf, s.flags,
                     s.tick, s.sleep, letters, s.fields[0], s.fields[2], options, 2 * tick_hz, _text(game, 48),
                     _text(port, 16))
    put(at, bytes(blob))
    if initials:
        put(there, bytes(ask))
    for site, new in jumps:
        put(site, new)
    return changed


def _go_on(blob, after, to):
    """Point the first jump after *after* that has no place to go yet to *to*."""
    struct.pack_into("<I", blob, blob.index(struct.pack("<II", JUMP, 0), after) + 4, to)


def _nops(blob, hook):
    """From a hook's start to the two words it keeps for the instructions its jump replaced."""
    return blob.index(struct.pack("<II", NOP, NOP), hook) - hook
