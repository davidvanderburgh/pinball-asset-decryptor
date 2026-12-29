"""What a Pinball Brothers machine has counted: its audits, as its service menu shows them (PAD-2628).

They are in the game's settings memory, ``nvram/<title>.nvr`` (128 KB, 4 KB a block): block 2, 1280 bytes, the title's own
counts first and every title's from 0x300, 32-bit little-endian.  A time is ``u16 hours, u8 minutes, u8 seconds``.  Block 0
is the directory: 32 bytes each, a block's number, its length and the 8-bit sum of its bytes.  The names are in the game
program; the same name is at the same place in every build of a title seen, so they are kept here.

Money is coins times what each slot is worth (block 1, the settings): the menu's TOTAL EARNINGS counts on when the coin
counts are cleared, because their worth is added to a total of its own first.
"""
import re
import struct

from ...core import audit_files as A
from ...core.machine_audits import derived
from .games import GAME_DB

#: parity: a Predator machine has no remote access (core/maker_machines.py), so there is no backup of it to read
NOT = ("predator",)
_FILE = re.compile(r"nvram/(\w+)\.nvr")
_BLOCK, _LEN, _SYSTEM = 0x2000, 1280, 0x300
#: in the settings block: coin units of each slot, and what a unit is worth in cents
_UNITS, _CENTS = 0x10EB, 0x10F3
_COINS = [0x00, 0x04, 0x08, 0x0C]
#: the worth of the coins whose counts were cleared
_KEPT_UNITS = 0x124
_BALLS = "balls played"                             # counted, and on no page of the menu
_EARNED = derived("TOTAL EARNINGS", "coin units")
_RECENT = derived("RECENT EARNINGS", "recent units")
_TIMES = {"TOTAL GAME TIME": 0x98, "BURNIN TIME": 0x114}



def _groups(at, limits, unit):
    names = ["%d-%d %s" % (lo, hi, unit) for lo, hi in zip(limits, limits[1:])] + ["ABOVE %d %s" % (limits[-1], unit)]
    return [(name, at + 4 * i) for i, name in enumerate(names)]


#: the games played by how long they took and by their score: the same groups in all three titles' programs
_GROUPS = (_groups(0xD0, [0, 60, 90, 120, 150, 180, 210, 240, 300, 360, 480, 600, 900], "SEC.")
           + _groups(0x9C, [0, 10, 20, 30, 40, 50, 75, 100, 150, 200, 300, 400, 500], "MIL."))
#: ``(name, place)`` of every title's counts, in the menu's order
_COMMON = [("COIN 1", 0x00), ("COIN 2", 0x04), ("COIN 3", 0x08), ("COIN 4", 0x0C), ("PAID CREDITS", 0x10),
           ("SERVICE CREDITS", 0x14), ("GAMES STARTED", 0x18), ("TOTAL PLAYS", 0x1C), ("MINUTES ON", 0x40),
           ("POWER UPS", 0x58), ("TOTAL FREE PLAYS", 0x20), ("REPLAY AWARDS", 0x24), ("SPECIAL AWARDS", 0x28),
           ("MATCH AWARDS", 0x2C), ("EXTRA BALLS", 0x38), ("HIGH SCORE CREDITS", 0x30), ("TILTS", 0x48),
           ("LEFT DRAINS", 0x4C), ("RIGHT DRAINS", 0x50), ("CENTER DRAINS", 0x54), ("MAJOR ERRORS", 0x64),
           ("MINOR ERRORS", 0x68), ("COIL IO ERRORS", 0x104), ("IO RESTARTS", 0x108), ("IO COMM ERRORS", 0x10C),
           ("VIDEO LOST", 0x110), ("ABORTED BALL SEARCHES", 0x94), ("LEFT FLIPS", 0x6C), ("RIGHT FLIPS", 0x70)]
#: the rows the menu prints with their share of the games played
_SHARES = ("TOTAL FREE PLAYS", "REPLAY AWARDS", "SPECIAL AWARDS", "MATCH AWARDS", "EXTRA BALLS", "HIGH SCORE CREDITS",
           "TILTS")
#: each title's own counts: where a run of them begins, and their names
_FEATURES = {
    "alien": [
        (0, "LEFT EJECT|LEFT ORBIT|LEFT RAMP|CENTRE RAMP|LEFT LOOP|AIRLOCK|CENTRE TARGET|RIGHT RAMP|"
             "RIGHT LANE|RIGHT ORBIT|SIDE LOOP|HIDDEN PASSAGE|DERELICT MODE START|DERELICT MODE WIN|"
             "ACID MODE START|ACID MODE WIN|JONESY MODE START|JONESY MODE WIN|TUNNEL MODE START|"
             "TUNNEL MODE WIN|COMBAT DROP MODE START|COMBAT DROP MODE WIN|APC MODE START|APC MODE WIN|"
             "BUG HUNT MODE START|BUG HUNT MODE WIN|NEST MODE START|NEST MODE WIN|SELF DESTRUCT START|"
             "LOADER BATTLE START|MODE START LIT|MODE STARTED|MODE WIN|ALIEN MOVIE SELECT|"
             "ALIENS MOVIE SELECT|LIFECYCLE COMPLETE"),
        (152, "MOTHER LIT|MOTHER AWARD|SKILL SHOTS|SKILL LEFT RAMP|SKILL RIGHT RAMP|SKILL LEFT INLANE|"
             "SKILL SPINNER|SKILL VENT|SKILL WEAPON|SKILL XENOMORPH|SUPER SKILL SHOTS|DROPSHIP COMPLETE|"
             "HYPERSLEEP LOCK LIT|HYPERSLEEP BALL LOCKED|HYPERSLEEP START|HYPERSLEEP JACKPOT|"
             "HYPERSLEEP SUPER JACKPOT|AMBUSH START|AMBUSH JACKPOT|AMBUSH SUPER JACKPOT|SENTRY GUNS START|"
             "SENTRY GUNS JACKPOT|SENTRY GUNS SUPER JPOT|SAVE NEWT START|SAVE NEWT GRATE SHOTS|"
             "SAVE NEWT NOT FOUND|SAVE NEWT FOUND|SAVE NEWT VICTORY SHOTS|NEWT SUPER JACKPOT|BONUS X ADVANCE|"
             "BONUS 2X|BONUS 4X|BONUS 6X|BONUS 8X|BONUS 10X|BONUS 12X|LEFT OUTER DRAIN|LEFT INNER DRAIN|"
             "REVIVE LEFT|REVIVE RIGHT|ALL OUT WAR QUALIFIED|ALL OUT WAR START"),
    ],
    "abba": [
        (0, "LEFT SAUCER|LEFT ORBIT|LEFT RAMP|SONG SCOOP|HELI TARGET|RIGHT RAMP|RIGHT ORBIT|"
             "MODE BOOST LEVEL 1|MODE BOOST LEVEL 2|MODE RING START|MODE RING WIN|MODE DQ START|MODE DQ WIN|"
             "MODE MIA START|MODE MIA WIN|MODE MONEY START|MODE MONEY WIN|MODE SOS START|MODE SOS WIN|"
             "MODE MC1 START|MODE MC1 WIN|MODE MC2 START|MODE MC2 WIN|MODE MC3 START|MODE MC3 WIN|"
             "MODE MC4 START|MODE MC4 WIN|MODE VOYAGE START|MODE VOYAGE WIN|MODE START LIT|MODE STARTED|"
             "SKILL SHOTS|SUPER SKILL SHOTS|TOUR LIT|TOUR SWE STARTED|TOUR SWE CONTINUE|TOUR SWE WIN|"
             "TOUR NORD STARTED|TOUR NORD CONTINUE|TOUR NORD WIN|TOUR EU STARTED|TOUR EU CONTINUE|"
             "TOUR EU WIN|TOUR AUS STARTED|TOUR AUS CONTINUE|TOUR AUS WIN|TOUR USA STARTED|TOUR USA CONTINUE|"
             "TOUR USA WIN|TOUR JAP STARTED|TOUR JAP CONTINUE|TOUR JAP WIN|MB DISCO START|"
             "MB ARRIVAL LOCK LIT|MB ARRIVAL BALL LOCKED|MB ARRIVAL BALL UNQUALIFIED|MB ARRIVAL START|"
             "MB ARRIVAL JACKPOT|MB ARRIVAL SUPER JACKPOT|MB WATERLOO LOCK LIT|MB WATERLOO BALL LOCKED|"
             "MB WATERLOO START|MB WATERLOO JACKPOT|MB WATERLOO SUPER JACKPOT|MB WATERLOO JACKPOT BOOST 1|"
             "MB WATERLOO JACKPOT BOOST 2|MB SUPERTROUPER START|MB SUPERTROUPER JACKPOT|"
             "MB SUPERTROUPER SUPER JACKPOT|MB VOYAGE START|MB VOYAGE JACKPOT|MB VOYAGE SUPER JACKPOT|"
             "MB FINAL CHALLENGE START|MB FINAL CHALLENGE WIN|INSTRUMENTS ALL COLLECTED|"
             "BANDMEMBERS ALL COLLECTED|DRESSES ALL COLLECTED|CHANCE AWARDS|EXTRA BALL COLLECTS|"
             "PLAYFIELD X PROGRESS|PLAYFIELD 2X|PLAYFIELD 3X|SOS LIT|SOS LEFT|SOS RIGHT"),
    ],
    "queen": [
        (0, "LEFT ORBIT|LEFT VUK|LEFT RAMP|CENTER SAUCER|RIGHT ORBIT|RIGHT RAMP|RIGHT VUK|RIGHT STANDUP|"
             "GUITAR EXIT|GUITAR LOCK|CAPTIVE BALL|LEFT DROP TARGET|CENTER DROP TARGET|RIGHT DROP TARGET|"
             "PIANO DROP 1|PIANO DROP 2|PIANO DROP 3|PIANO DROP 4"),
        (352, "PIANO STANDUP 1|PIANO STANDUP 2|PIANO STANDUP 3"),
        (72, "LEFT INLANE|RIGHT INLANE|TOP LANE 1|TOP LANE 2|TOP LANE 3|PIANO SKILL SHOT|OUTLANE SKILL SHOT|"
             "INLANE SKILL SHOT"),
        (392, "LEFT DROP SKILL SHOT|JOHN SUPER SKILL SHOT|FREDDIE SUPER SKILL SHOT|ROGER SUPER SKILL SHOT|"
             "BRIAN SUPER SKILL SHOT|CENTER DROP SKILL SHOT|RIGHT DROP SKILL SHOT|RIGHT TARGET SKILL SHOT"),
        (104, "START BALL SAVES|BONUS X ADVANCE|MULTIBALLS|EXTRA BALLS LIT|MAGIC LIT|MAGIC COLLECTED|COMBOS|"
             "FREDDIE COMBOS|PIANO POWER UP|BASS POWER UP|GUITAR POWER UP|DRUMS POWER UP|PIANO COLLECT|"
             "BASS COLLECT|GUITAR COLLECT|DRUMS COLLECT|INSTRUMENT 1X COLLECT|INSTRUMENT 2X COLLECT|"
             "INSTRUMENT 3X COLLECT|INSTRUMENT 4X COLLECT|BRIAN AUTOGRAPH|FREDDIE AUTOGRAPH|JOHN AUTOGRAPH|"
             "ROGER AUTOGRAPH|BRIAN SHOT MULTIPLIER|FREDDIE SHOT MULTIPLIER|JOHN SHOT MULTIPLIER|"
             "ROGER SHOT MULTIPLIER|POSTERS|ALBUM COVERS|TOUR PASSES|HUNTER MB STARTED|ENCORE MB LIT|"
             "ENCORE MB STARTED|STAGE SET MB STARTED|RED SPECIAL LOCK 1|RED SPECIAL LOCK 2|RED SPECIAL LOCK 3|"
             "RED SPECIAL LOCK 4|RED SPECIAL LOCK 5|RED SPECIAL LOCK 6|RED SPECIAL MB STARTED"),
        (380, "RED SPECIAL 1X JACKPOT|RED SPECIAL 2X JACKPOT|RED SPECIAL 4X JACKPOT"),
        (272, "WEMBLEY LOCK 1|WEMBLEY LOCK 2|WEMBLEY MB STARTED"),
        (364, "WEMBLEY MB JACKPOTS|WEMBLEY MB SUPER LIT|WEMBLEY MB SUPERS|WEMBLEY MB DOUBLE SUPERS"),
        (284, "ROADIE MB STARTED|ROADIE MB JACKPOTS|ROADIE MB SUPER JACKPOTS|ROADIE MB BALLS ADDED"),
        (424, "CHAMPION MB LIT|CHAMPION MB STARTED|CHAMPION MB JACKPOTS|CHAMPION MB SUPER JACKPOT LIT|"
             "CHAMPION MB SUPER JACKPOTS|CHAMPION MB CHAMPION JACKPOTS"),
        (300, "BALL SAVES|SHOOTER RETURNS|LEFT SLINGSHOT|RIGHT SLINGSHOT|QUEEN FRENZY STARTED|"
             "AUDIENCE JACKPOT|SONGS WON|SONGS TIMED OUT|SONG BONUSES|NO SONGS WON|SONG WON ONCE|"
             "SONG WON TWICE|SONG WON 3+ TIMES"),
    ],
}

HEADLINE = [("TOTAL PLAYS", "Games played"), ("TOTAL EARNINGS", "Earnings"), ("AVG. BALL TIME", "Average ball time"),
            ("TIME PER CREDIT", "Average game time")]


def _features(title):
    return [(name, at + 4 * i) for at, names in _FEATURES.get(title, ()) for i, name in enumerate(names.split("|"))]


def _figures(d, title):
    """``{key: figure}`` of one settings memory.  ValueError for a file that is not one, or whose counts fail their sum."""
    if len(d) < _BLOCK + _LEN:
        raise ValueError("not a settings memory")
    entry = next((e for e in struct.iter_unpack("<I4xQQB7x", d[:0x400]) if e[0] == 2), None)
    if entry is None or entry[2] != _LEN or entry[3] != sum(d[_BLOCK:_BLOCK + _LEN]) & 0xFF:
        raise ValueError("no list of audits")

    def count(at):
        return struct.unpack_from("<I", d, _BLOCK + at)[0]

    def seconds(at):
        h, m, s = struct.unpack_from("<HBB", d, _BLOCK + at)
        return h * 3600 + m * 60 + s

    out = {name: count(_SYSTEM + at) for name, at in _COMMON + _GROUPS}
    out["MINUTES ON"] *= 60                         # kept as seconds
    out[_BALLS] = count(_SYSTEM + 0x44)
    out.update({name: seconds(_SYSTEM + at) for name, at in _TIMES.items()})
    recent = sum(count(_SYSTEM + at) * d[_UNITS + i] for i, at in enumerate(_COINS))
    units = recent + count(_SYSTEM + _KEPT_UNITS)
    out["coin units"], out["recent units"] = units, recent
    out[_RECENT] = recent * d[_CENTS]
    out[_EARNED] = units * d[_CENTS]
    out.update({"game: " + name: count(at) for name, at in _features(title)})
    return out


def read_tar(raw, game=""):
    out = {}
    for name, data in A.files(raw, _FILE).items():
        title = _FILE.fullmatch(name).group(1)
        try:
            out[title] = _figures(data, title)
        except ValueError:
            continue
    return out


def _table(title):
    rows = [("", [_EARNED, "TOTAL EARNINGS", A.CENTS]), ("", [_RECENT, "RECENT EARNINGS", A.CENTS])]
    for name, _at in _COMMON:
        if title == "alien" and name == "MATCH AWARDS":     # its menu has none
            continue
        rows.append(("System", [name, name, A.HOURS if name == "MINUTES ON" else A.COUNT]))
        if name in _SHARES:
            rows.append(("System", [name, name + " (% of games)", A.PERCENT, "TOTAL PLAYS"]))
    rows += [("System", r) for r in (
        ["TOTAL GAME TIME", "TOTAL GAME TIME", A.HOURS], ["TOTAL GAME TIME", "AVG. BALL TIME", A.CLOCK, _BALLS],
        ["TOTAL GAME TIME", "TIME PER CREDIT", A.CLOCK, "TOTAL PLAYS"], ["BURNIN TIME", "BURNIN TIME", A.HOURS])]
    rows += [("System", [name, name, A.COUNT]) for name, _at in _GROUPS]
    return A.unique(rows + [("Game", ["game: " + name, name, A.COUNT]) for name, _at in _features(title)])


def tar_tables(raw, game=""):
    return {title: _table(title) for title in read_tar(raw, game)}


def label(title):
    return GAME_DB.get(title, {}).get("display", "")


def report(figures, table=None):
    return A.report(figures, table or _table(""), "TOTAL PLAYS")
