"""PAD-2368: the points of a pinHeck game's own modes, changed by .stock files.

The game's program has one AddScore call for each award, in the handler of the mode that gives it.  A changed mode's
calls are pointed at a few instructions of ours in the free flash, which work the award out anew and go on to AddScore.
Nothing runs besides that, and no other award changes.

SITES: the calls of each mode, by hand: the program names no mode, but a handler plays its mode's clips (video() with a
three-character name), and those show the mode's name on the DMD.  A mode is here only when its clips say which it is.
What a switch pays by itself (1,500, 2,500, ... in the switch's own handler) is no mode's.

shots_off is left out: these handlers also move the ball on (eject it, start the timer), so a switch hidden from one
could strand a ball.
"""
import struct

FLASH = 0x9D000000
#: the largest points_x: the games' largest award (10,000,000) times this still fits AddScore's 32 bits
X_MAX = 200
POINTS_MAX = 2000000000
#: where AddScore's second argument makes the score ten times the award (five times while the game says so)
TIMES_TEN = ("DOM_V006",)

SITES = {
    "JET_V004": {
        "spell_astro": [0x16CE4],
        "spell_elroy": [0x18530, 0x18628],
        "spell_rosie": [0x1A2E4],
        "spell_judy": [0x1A5D8, 0x1A6E0],
        "spell_george": [0x1BA0C, 0x1BA3C, 0x1BB24, 0x1BD94],
        "spell_jane": [0x1C4FC],
        "spell_orbitty": [0x1D674],
        "jet_screamer": [0x2006C, 0x2060C, 0x21540, 0x25204, 0x25840, 0x2642C],
        "cogswell_multiball": [0x2229C, 0x23424],
        "jetsons_multiball": [0x27910, 0x29434],
        "skill_shot": [0x15DC0, 0x15EF0, 0x16028],
        "extra_ball": [0x20DD8, 0x20E08, 0x20E38],
    },
    "DOM_V006": {
        "noid_battle": [0x11978, 0x119F0, 0x11BE0, 0x11BF0, 0x11C70, 0x11D20, 0x11E00, 0x11E58, 0x11E70, 0x11E88,
                        0x11F0C, 0x12098, 0x2233C],
        "make_the_pizzas": [0x205E4, 0x2069C, 0x206F0, 0x20708, 0x2077C, 0x20794, 0x2084C, 0x20854],
        "lost_topping": [0x233BC, 0x23A38],
        "pizza_dispatch": [0x1CDF8],
        "multiball_jackpot": [0x25AB4],
        "skill_shot": [0x1E258, 0x1E478],
        "mystery_award": [0x217C0],
        "extra_ball": [0x27BBC, 0x27BE4, 0x27C0C],
        "end_of_ball_bonus": [0x14494],
    },
    "RZO_V026": {
        "living_dead_girl": [0x28198, 0x282A8, 0x283A0, 0x320A4, 0x381F4, 0x3CA1C],
        "crew_collect": [0x1B6E0, 0x1B8B4, 0x1B9C4, 0x1BAD4, 0x1BBF0, 0x39ED4],
        "boombox_blast": [0x23DF0],
        "bucket_bash": [0x23EE8],
        "robot_rumble": [0x23FDC],
        "robot_army": [0x2E3DC, 0x2E458, 0x2E4D4, 0x2E550, 0x2E5CC],
        "satan_battle": [0x26610, 0x267D4, 0x31E90],
        "video_mode": [0x186AC, 0x18EEC, 0x19040],
        "get_out": [0x24FA8],
        "car_parts": [0x351E8],
        "top_off": [0x34B58],
        "goober": [0x32F10],
        "killer_combo": [0x3BF7C, 0x3BFB4],
        "murder_ride": [0x46054],
        "super_pops": [0x2C810, 0x2C844],
        "amp_it_up": [0x36278, 0x362F0],
        "multiball_jackpots": [0x25BC4, 0x25EDC],
        "skill_shot": [0x3651C, 0x3657C, 0x365E0],
        "extra_ball": [0x3CD20, 0x3CD50, 0x3CD80],
        "end_of_ball_bonus": [0x13180],
    },
}

A0, A1, T0, T1, T2, T3, T4, HOP = 4, 5, 8, 9, 10, 11, 12, 0


def _i(op, rs, rt, imm):
    return op << 26 | rs << 21 | rt << 16 | imm & 0xFFFF


def _r(fn, rs=0, rt=0, rd=0, op=0):
    return op << 26 | rs << 21 | rt << 16 | rd << 11 | fn


def _li(rt, v):
    return [_i(15, 0, rt, v >> 16), _i(13, rt, rt, v)]              # lui, ori


def _mul(rd, rs, rt):
    return _r(2, rs, rt, rd, op=28)


def stub(add_score, points=None, x=None, exact=False):
    """The words an award of a changed mode goes through: a0 in, the new award in a0, on to AddScore with everything
    else as the game left it.  An award of 0 stays 0; the others are whole tens, 10 at the least.  *exact*: a fixed award
    also drops the game's own multiplier flag (a1), so the player gets the number in the file."""
    if points is not None:
        out = _li(T0, max(10, points // 10 * 10)) + [_r(0x0B, T0, A0, A0)]          # movn a0, t0, a0
        if exact:
            out.append(_r(0x21, 0, 0, A1))                                          # a1 = 0
    else:
        out = _li(T0, max(1, round(x * 1000))) + [
            _i(9, 0, T1, 1000), _r(0x21, A0, 0, T4),                                # t1 = 1000, t4 = the game's award
            _r(0x1B, A0, T1), _r(0x12, rd=T2), _r(0x10, rd=T3),                     # a0 / 1000, a0 % 1000
            _mul(T2, T2, T0), _mul(T3, T3, T0),
            _r(0x1B, T3, T1), _r(0x12, rd=T3), _r(0x21, T2, T3, A0),                # a0 = a0 * x
            _i(9, 0, T1, 10), _r(0x1B, A0, T1), _r(0x12, rd=A0), _mul(A0, A0, T1),  # whole tens
            _r(0x0A, 0, T4, T1), _r(0x0A, T1, A0, A0)]                              # 0 only when the game's was
    return out + [2 << 26 | add_score >> 2 & 0x3FFFFFF, HOP]


def block(stem):
    """A port's "stock" block."""
    return {"modes": {m: {"points": ["%X" % (FLASH + a) for a in s]} for m, s in SITES[stem].items()},
            "points_max": POINTS_MAX, "points_x_max": X_MAX}


def apply(out, own, stem, add_score):
    """*out* (the modes PRG, a bytearray) with the calls of the modes *own* names ([(mode, points, x)]) going through
    their stubs, added at its end.  ValueError when a call is not where it should be."""
    for mode, points, x in own:
        while len(out) % 4:
            out.append(0)
        at = FLASH + len(out)
        words = stub(add_score, points, x, stem in TIMES_TEN)
        out += struct.pack("<%dI" % len(words), *words)
        for a in SITES[stem][mode]:
            w = struct.unpack_from("<I", out, a)[0]
            if w >> 26 not in (2, 3) or w & 0x3FFFFFF != add_score >> 2 & 0x3FFFFFF:
                raise ValueError("%s: %X is not one of the game's AddScore calls" % (mode, FLASH + a))
            struct.pack_into("<I", out, a, w & 0xFC000000 | at >> 2 & 0x3FFFFFF)
    return out


def restore(prg, stem, add_score):
    """The calls of every mode back on the game's AddScore (*prg*: a bytearray)."""
    for sites in SITES[stem].values():
        for a in sites:
            w = struct.unpack_from("<I", prg, a)[0]
            if w >> 26 in (2, 3):
                struct.pack_into("<I", prg, a, w & 0xFC000000 | add_score >> 2 & 0x3FFFFFF)
    return prg
