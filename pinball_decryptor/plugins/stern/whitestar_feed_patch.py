"""Puts the score feed (tools/whitestar_feed/whitestar_feed.asm, PAD-2756) into a Whitestar CPU chip (U210, 128 KB).

The game's places are found by their code, not by address, so one build serves every title and version: each has to be
found exactly once, and a chip where one is not is refused (:class:`NotFound`) and left alone.

The CPU always sees the chip's last 32 KB at $8000; the other 96 KB show through a 16 KB window at $4000. The feed goes
into unused 0xFF filler, and the timer interrupt's vector points at a few bytes that run it and then go on to the
game's own handler. Nothing of the game's own code is changed.

With the initials a second piece (whitestar_initials.asm) goes into another gap. The game's own routine for calling code in
another bank runs it, from four places of the game's end, each long enough for that call (:class:`Pages`). A third (whitestar_question.asm), which that one
calls, asks "Send scores?" first."""
import json
import os
import re
from dataclasses import dataclass

SIZE, FIXED, BANK = 0x20000, 0x18000, 0x4000
FIRQ = 0x1FFF6                          # the vector
#: the checksum's own bytes: the sum of the whole chip is SUM, 0xFF; ADJUST makes it so
ADJUST, SUM = 0x1FFED, 0x1FFEE
#: memory no Whitestar game was seen using, 38 bytes of it; the first one the game's code does not name
SPARE, USED = (0x1530, 0x1508, 0x1560, 0x10A0, 0x10C8, 0x0C50, 0x0C80, 0x0CB0, 0x0CE0), 38
#: and with the initials: 4 bytes more there, and 64 for the letters, beside it
USED_INITIALS, LETTERS, LETTERS_USED = 42, (0x0C7A, 0x0C10, 0x0CBE, 0x0CAE, 0x0C81), 64
BAUD = 57600
PIN = 0x20                              # J3 pin 11, in $200b
_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "resources", "whitestar_feed",
                     "feed.json")


class NotFound(ValueError):
    """This chip does not look like the Whitestar games the feed knows."""


class PinUsed(NotFound):
    """The game drives J3 pin 11 itself."""


class NoRoom(NotFound):
    """The game fills its chip: there is no gap the feed fits in."""


class NoInitials(NotFound):
    """The feed fits this chip, asking for the initials does not."""


@dataclass
class Sites:
    scores: int = 0                     # RAM: player 1's score, 5 bytes of BCD
    up: int = 0                         # RAM: whose turn it is (0: no game), the ball, how many play
    shadow: int = 0                     # RAM: what the game last wrote to the driver board's $200b
    firq: int = 0                       # the game's own timer handler
    spare: int = 0
    pages: object = None                # with the initials: Pages


@dataclass
class Pages:
    """The game's high score page. ``names`` are the words whitestar_initials.asm is given; the rest are places in the chip."""
    names: dict
    page: int                           # the bank it is in, None: always there
    switches: bool                      # the far call switches the bank, and back, even to the one that is showing
    limit: int                          # ldx's countdown stored, the count cleared
    rank: int                           # the place in the table looked up, to copy the letters there
    champ: int                          # a champion's first two letters copied
    end: int                            # a new game allowed again: every page is done
    question: object = None             # what whitestar_question.asm is given, None: this chip has no such places


def _one(name, pattern, d, start=0):
    found = {m.group(1) for m in re.finditer(pattern, d[start:], re.S)}
    if len(found) != 1:
        raise NotFound("%s: %d places" % (name, len(found)))
    return int.from_bytes(found.pop(), "big")


def checksum_ok(d):
    return sum(d) & 0xFFFF == d[SUM] << 8 | 0xFF


def _named(d, at, size):
    """Whether the program names any of the *size* bytes of memory at *at*."""
    return re.search(rb"[\x8e\xce\xb6\xf6\xb7\xf7\xbe\xbf\xfe\xff\xfc\xfd\x7f\x7d\x7c\x7a\xcc\xc3]" + b"\\x%02x" % (at >> 8) +
                     b"[\\x%02x-\\x%02x]" % (at & 0xFF, (at & 0xFF) + size - 1), d, re.S)


def find(d, initials=False):
    """The :class:`Sites` of a stock chip *d*."""
    if len(d) != SIZE or d[SUM + 1] != 0xFF or not checksum_ok(d):
        raise NotFound("not a 128 KB Whitestar CPU chip")
    s = Sites(firq=int.from_bytes(d[FIRQ:FIRQ + 2], "big"))
    if s.firq < 0x8000 or d[FIXED + s.firq - 0x8000] != 0x34:
        raise NotFound("timer handler")
    s.scores = _one("scores", rb"\x86\x05\x3d\xc3(..)", d)
    base = re.escape(s.scores.to_bytes(2, "big"))
    s.up = _one("player up", rb"\x8e" + base + rb"\xb6(..)\x27.\x4a\xc6\x05\x3d\x3a\xbf", d)
    s.shadow = _one("driver board", rb"\xb7\x20\x0b\xb7(..)", d, FIXED)
    # what it sets the board's outputs to at power-up: a game that leaves the pin alone leaves it high (Monopoly does not)
    if not _one("outputs", rb"\x86(.)\xb7\x20\x0b\xb7", d, FIXED) & PIN:
        raise PinUsed("J3 pin 11")
    for s.spare in SPARE:
        if not _named(d, s.spare, USED_INITIALS if initials else USED):
            break
    else:
        raise NotFound("spare memory")
    if initials:
        try:
            s.pages = _pages(d, s)
        except NotFound as e:
            raise NoInitials(str(e)) from None
    return s


def _only(name, pattern, d):
    found = list(re.finditer(pattern, d, re.S))
    if len(found) != 1:
        raise NotFound("%s: %d places" % (name, len(found)))
    return found[0]


def _pages(d, s):
    w = lambda b: int.from_bytes(b, "big")
    there = lambda v: re.escape(v.to_bytes(2, "big"))
    cpu = lambda at: at - FIXED + 0x8000 if at >= FIXED else at % BANK + 0x4000
    n = {"SCORES": s.scores, "CUR": s.up, "RAM": s.spare}
    far = _only("far call", rb"(?:\x34\x01)?\xfd..\xbf..\x10\xbf..(?:\x35\x02\xb7..)?\xae\xe4\x10\xae\x81\xa6\x80\xaf\xe4(\xb1|\xf6)", d)
    n["FAR"] = cpu(far.start())
    # the ranked players, one after the other: whose page, for which place; no new game meanwhile; the page
    walk = _only("walk", rb"\x8e..\xbf(..)\x8e..\xbf(..)\xa6\x84\x27.\xb6(..)\x8a\x10\xb7\3(?:\x7f..\xbd(..))?\xbd(..)", d)
    n["PPTR"], n["RPTR"], n["TYPING"], _whose, n["PAGE"] = (w(x or b"") for x in walk.groups())
    page = walk.start() // BANK if walk.start() < FIXED and n["PAGE"] < 0x8000 else None
    rank = _only("rank", rb"\xbe" + there(n["RPTR"]) + rb"\xa6\x84\x4a\xc6\x0a\x3d\x8e..\x3a", d)
    limit = _only("limit", rb"\x8e\x99\x64.{5,45}?(\xbf(..)\x7f(..))\x8e(..)\x86\x41\xb7", d)
    n["TIMER"], n["COUNT"], n["BUF"] = map(w, limit.groups()[1:])
    n["SLEEP"] = _one("pause", rb"\xbd(..)\x01\xb6" + there(n["COUNT"]) + rb"\xb1..\x24", d)
    # behind the copy into the table: a pause or not, and the end
    tail = re.compile(rb"(?:\x23\xf0|\xed\x08)((?:\xbd" + there(n["SLEEP"]) + rb"\xa8)?\x39)", re.S).search(d, rank.end(), rank.end() + 50)
    if not tail:
        raise NotFound("the page's end")
    n["TAIL"] = cpu(tail.start(1))
    # whose page it is, where the game sets that first (Austin Powers); nothing elsewhere: the page's last rts
    n["WHOSE"] = w(walk.group(4)) if walk.group(4) else cpu(tail.end(1) - 1)
    champ = _only("champion", rb"\xfc" + there(n["BUF"]) + rb"\xfd(..)\xb6" + there(n["BUF"] + 2) + rb"\xb7", d)
    n["CHAMP"] = w(champ.group(1))
    # the page opens when there is such a player; most keep the number in front of the letters
    before = d[champ.start() - 256:champ.start()]
    who = (re.findall(rb"\xb6(" + there(n["CHAMP"] - 1) + rb")\x10?\x27", before, re.S) or
           re.findall(rb"\xb6(..)\x10\x27", before[-50:], re.S))
    if len(who) != 1:
        raise NotFound("champion: %d players" % len(who))
    n["WHO"] = w(who[0])
    for n["NAMES"] in LETTERS:
        if not _named(d, n["NAMES"], LETTERS_USED) and not (
                n["NAMES"] - USED_INITIALS < s.spare < n["NAMES"] + LETTERS_USED):
            break
    else:
        raise NotFound("spare memory")
    typing = there(n["TYPING"])
    end = _only("end", rb"\xb6" + typing + rb"\x84\xef\xb7" + typing, d[FIXED:])
    return Pages(n, page, far.group(1) == b"\xf6", limit.start(1), rank.start(),
                 champ.start(), FIXED + end.start(), _question(d, n, page))


#: the switches read into memory, 8 columns of them: where the first goes, in the zero page
SWITCHES = (rb"\xb6\x34\x00\x84\xfb[\xaa\xba]\xe0\xc6\x02\xf7\x33\x00\x43\x97(.)",
            rb"\xb6\x34\x00\xc6\x02\xf7\x33\x00\xf7..\x97.\x43\xd6(.)",
            rb"\xb6\x34\x00\xf6..\x58.{5,40}?\x43\xe6\x88(.)\xa7\x88\1")
START = 6                               # the Start button's column
#: how far in front of "no game is being played" the Start button's routine asks whether someone is typing
ASKS = 0x120


def _question(d, n, page):
    """The places "Send scores?" needs, or None: the initials do without it then."""
    at = (FIXED - 0x8000 if page is None else page * BANK - 0x4000) + n["PAGE"]
    # the page starts its music first of all
    tune = re.compile(rb"(?:\x86(.))?\xbd([\x80-\xff].)", re.S).match(d, at)
    queue = {m.group(1) for m in re.finditer(rb"\x8e(..)\xe6\x84\x26.\x8e..\xe6\x84\x27", d, re.S)}
    column = {m.group(1) for p in SWITCHES for m in re.finditer(p, d, re.S)}
    typing = b"\xb6" + re.escape(n["TYPING"].to_bytes(2, "big"))
    # Start: a new game when none is being played, nothing when the next bit is set
    press = [m.start() for m in re.finditer(typing + rb"\x85\x08\x10\x26..\x85\x02\x26", d[FIXED:], re.S)]
    if not tune or len(queue) != 1 or len(column) != 1 or len(press) != 1:
        return None
    press = FIXED + press[0]
    # Austin Powers never asks there whether someone is typing: the Start that answers would be a new game
    asks = re.search(typing + rb"\x85\x10", d[press - ASKS:press], re.S)
    return {"NAMES": n["NAMES"], "RAM": n["RAM"], "SLEEP": n["SLEEP"], "TUNE": int.from_bytes(tune.group(2), "big"),
            "TUNEN": (tune.group(1) or b"\0")[0], "QUEUE": int.from_bytes(queue.pop(), "big"),
            "START": column.pop()[0] + START, "PRESS": None if asks else press}


def _gaps(d, start, end, size):
    """(size, offset) of the 0xFF filler between *start* and *end*, largest first, without its first byte: that one may
    belong to what is in front of it."""
    return sorted(((len(m.group()) - 1, start + m.start() + 1) for m in
                   re.finditer(rb"\xff{%d,}" % (size + 1), d[start:end])), reverse=True)


def _made():
    with open(_FILE, encoding="utf-8") as f:
        return json.load(f)


def _body(org, s, game, port, live):
    made = _made()
    if s.pages:
        made = made["initials"]["feed"]
    code = bytearray.fromhex(made["code"])
    for name, value in (("ORG", org), ("SCORES", s.scores), ("CUR", s.up), ("RAM", s.spare), ("SHADOW", s.shadow)):
        for at, more in made["fixes"][name]:
            code[at:at + 2] = (value + more & 0xFFFF).to_bytes(2, "big")
    if not live:
        for at in made["live"]:
            code[at] = 0
    return bytes(code) + ('"game":"%s","port":"%s","game_number":' % (game, port)).encode("ascii") + b"\x81\x00"


#: the high score page names the place the player took; one without a place gets the first below the table's five
RANKED = 6


#: the values that are one byte of a piece; the others are addresses
ONE_BYTE = ("PAGEB", "SKIP", "RANKED", "QUESTB", "TUNEN")


def _filled(made, values):
    """The bytes of a piece with the game's own *values* in them."""
    code = bytearray.fromhex(made["code"])
    for name, places in made["fixes"].items():
        size = 1 if name in ONE_BYTE else 2
        for i, more in places:
            code[i:i + size] = (values[name] + more).to_bytes(size, "big")
    return code


def _largest_gap(out, need):
    """``(offset, address, bank)`` of the largest gap of *out* with *need* bytes; the bank is None for what is always there."""
    gaps = [(size, at, at // BANK if at < FIXED else None) for start, stop in
            [(n * BANK, (n + 1) * BANK) for n in range(6)] + [(FIXED, ADJUST)] for size, at in _gaps(out, start, stop, need)]
    if not gaps:
        return None
    _size, at, bank = max(gaps, key=lambda g: g[0])
    return at, at - FIXED + 0x8000 if bank is None else at % BANK + 0x4000, bank


def _put_question(out, p, made, mine):
    """"Send scores?" into gaps of *out*: its address and bank, or None without the room."""
    code = made["question"]
    gap = p.question and _largest_gap(out, len(code["code"]) // 2)
    if not gap:
        return None
    at, org, bank = gap
    was = bytes(out)
    code = _filled(code, p.question)
    out[at:at + len(code)] = code
    press = p.question["PRESS"]
    if press is not None:
        # lda TYPING; bita #$10; beq 1f; lda #2 (that is nothing, for Start); 1: bita #8; rts
        ask = out[press:press + 3] + b"\x85\x10\x27\x02\x86\x02\x85\x08\x39"
        room = _gaps(bytes(out), FIXED, ADJUST, len(ask))
        if not room:
            out[:] = was
            return None
        spot = room[0][1]
        out[spot:spot + len(ask)] = ask
        out[press:press + 5] = b"\xbd" + (spot - FIXED + 0x8000).to_bytes(2, "big") + b"\x12\x12"
    return org, 0x38 | (bank if bank is not None else mine)


def _put_initials(out, p):
    """The pieces that ask for the initials into gaps of *out*, and the calls to them into the game."""
    made = _made()["initials"]
    size = len(made["ask"]["code"]) // 2
    gap = _largest_gap(out, size)
    if not gap:
        raise NoInitials("no gap of %d bytes" % size)
    at, org, bank = gap
    # a call names a bank even for what is always there: the one that is showing, so that nothing is switched
    mine = bank if bank is not None else p.page or 0
    page = p.page if p.page is not None else mine
    values = dict(p.names, PAGEB=0x38 | page, SKIP=3 if mine != page or p.switches else 0, RANKED=RANKED, QUEST=0, QUESTB=0)
    out[at:at + size] = b"\0" * size                # taken, for the question's gap
    question = _put_question(out, p, made, mine)
    if question:
        values.update(QUEST=question[0], QUESTB=question[1])
    code = _filled(made["ask"], values)
    if not question:                                     # no room: straight to the initials, as if it was yes
        call = made["ask"]["fixes"]["QUEST"][0][0] - 3
        code[call:call + 6] = b"\x12" * 6
    out[at:at + size] = code
    for i, (place, pad) in enumerate(((p.end, 2), (p.rank, 0), (p.champ, 0), (p.limit, 0))):
        call = b"\xbd" + p.names["FAR"].to_bytes(2, "big") + (org + 3 * i).to_bytes(2, "big") + bytes([0x38 | mine])
        out[place:place + 6 + pad] = call + b"\x12" * pad


def _text(v):
    return re.sub(r'[^ !#-\[\]-~]', " ", v).strip()


def put_in(d, game, port, live=True, initials=False):
    """The stock chip *d* with the feed in it, and its :class:`Sites`. *game* and *port* are how the lines name it;
    *live* adds the lines sent during a game, *initials* asks every player for theirs after it."""
    s = find(d, initials)
    game, port = _text(game), _text(port)
    size = len(_body(0, s, game, port, live))
    w = lambda v: v.to_bytes(2, "big")
    out = bytearray(d)
    save, back = b"\x34\x76", b"\x35\x76\x7e" + w(s.firq)          # pshs/puls d,x,y,u; jmp the game's own
    gaps = _gaps(d, FIXED, ADJUST, size + 10)
    if gaps:
        at = gaps[0][1]
        org = at - FIXED + 0x8000
        stub = save + b"\xbd" + w(org + 10) + back
        out[at:at + len(stub) + size] = stub + _body(org + len(stub), s, game, port, live)
        entry = org
    else:                                           # in the window: show its bank, and the game's again after
        # the bank's two copies lie side by side: the bank itself, and the bits beside it
        low = _one("bank", rb"\xb6(..)\x84\x3f\x8a\x38\xb7\x32\x00", d, FIXED)
        high = low + 1
        if b"\xb6" + w(high) + b"\x84" not in d[FIXED:]:
            raise NotFound("bank")
        banks = max((g[0], n, g[1]) for n in range(6) for g in _gaps(d, n * BANK, (n + 1) * BANK, size) or [(0, 0)])
        jump = _gaps(d, FIXED, ADJUST, 32)
        if not banks[0] or not jump:
            raise NoRoom("no gap of %d bytes" % size)
        _n, bank, body = banks
        org = body - bank * BANK + 0x4000
        out[body:body + size] = _body(org, s, game, port, live)
        both = b"\xb6" + w(low) + b"\xba" + w(high)
        stub = (save + both + b"\x84\xf8\x8a" + bytes([bank]) + b"\xb7\x32\x00\xbd" + w(org) +
                both + b"\xb7\x32\x00" + back)
        at = jump[0][1]
        out[at:at + len(stub)] = stub
        entry = at - FIXED + 0x8000
    out[FIRQ:FIRQ + 2] = w(entry)
    if s.pages:
        _put_initials(out, s.pages)
    _fix_sum(out)
    return bytes(out), s


def _fix_sum(out):
    """The game checks its own chip at power-up: what the feed added to the sum comes off ADJUST, and off filler when
    that one byte is not enough."""
    want = out[SUM] << 8 | 0xFF
    over = sum(out) - want & 0xFFFF                 # how much has to come off
    for at in [ADJUST] + [i for g in _gaps(bytes(out), 0, ADJUST, 40) for i in range(g[1] + 1, g[1] + g[0])]:
        if not over:
            return
        take = min(over, out[at])
        out[at] -= take
        over -= take
    if over:
        raise NoRoom("nowhere to put the checksum right")
