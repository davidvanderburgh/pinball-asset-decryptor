"""A Pinball Brothers machine's high score tables over remote access (PAD-2798): Alien, Queen and ABBA.

They are in ``<game folder>/nvram/<title>.nvr``, 128 KB: a directory of 32 entries of 32 bytes (u32 type, a byte whose
high half is the version, u64 length at 0x10, a byte at 0x18 that is the sum of the area), each area at its type x
0x1000.  Type 8 is the main table: five lines of a 5-byte BCD score and three letters, then a u16 that counts down to the
operator's reset.  Type 17 is the champions: every game its own places, the letters first and then the figures.  The game
resets an area whose sum is wrong.

The game program has the main table's own lines; those of the champions are in its code, so they are written here.
"""
import struct

from ...core import machine_scores, score_files
from ...core.maker_machines import PB_GAMEDIR

_MAIN, _CHAMPS = 8, 17
_MAIN_SHAPE = (2, 42)                               # version, length
_SCORE = "score"

#: each title's champions: the area's (version, length) and for each (name, where its letters are, where its figure is,
#: what the figure is, the game's own letters and figure).  A figure in words is a count of them: a byte ("B") or u16
CHAMPS = {
    "alien": ((2, 36), [
        ("EGG CHAMPION", 0, 18, "B eggs", "FED", 3),
        ("LIFECYCLE CHAMPION", 3, 19, "B lifecycles", "OSR", 3),
        ("WEAPONS MASTER", 6, 20, "B weapons", "JAR", 3),
        ("SELF DESTRUCT CHAMPION", 9, 21, _SCORE, "BCD", 5000000),
        ("LOADER BATTLE CHAMPION", 12, 26, _SCORE, "HEL", 5000000),
        ("ALL OUT WAR CHAMPION", 15, 31, _SCORE, "PAX", 10000000)]),
    "abba": ((1, 48), [
        ("CHALLENGE CHAMP", 0, 18, _SCORE, "DAJ", 5000000),
        ("ARRIVAL CHAMP", 3, 23, _SCORE, "MAZ", 5000000),
        ("WATERLOO CHAMP", 6, 28, _SCORE, "PET", 5000000),
        ("SUPER TROUPER CHAMP", 9, 33, _SCORE, "JAN", 5000000),
        ("VOYAGE CHAMP", 12, 38, _SCORE, "JOE", 5000000),
        ("DISCO CHAMP", 15, 43, _SCORE, "BCD", 5000000)]),
    "queen": ((1, 110), [
        ("ALBUM COLLECTOR", 0, 36, "H albums", "A S", 3),
        ("AUTOGRAPH COLLECTOR", 3, 38, "H autographs", "MAZ", 3),
        ("MASTER BACKLINER", 6, 40, "H instruments", "BCD", 3),
        ("COMBO CHAMPION", 9, 42, "H combos", "D J", 3),
        ("POSTER COLLECTOR", 12, 44, "H posters", "JOE", 3),
        ("MASTER ROADIE", 15, 46, "H tour passes", "DDT", 3),
        ("AUTOGRAPH MULTIBALL CHAMP", 18, 48, _SCORE, "ABB", 10000000),
        ("ENCORE MULTIBALL CHAMP", 21, 53, _SCORE, "FSP", 10000000),
        ("RED SPECIAL MULTIBALL CHAMP", 24, 58, _SCORE, "RSS", 10000000),
        ("ROADIE MULTIBALL CHAMP", 27, 63, _SCORE, "LFS", 10000000),
        ("STAGE MULTIBALL CHAMP", 30, 68, _SCORE, "JUL", 10000000),
        ("WEMBLEY MULTIBALL CHAMP", 33, 73, _SCORE, "DEB", 10000000),
        ("BOHEMIAN RHAPSODY CHAMP", 78, 81, _SCORE, "FER", 10000000),
        ("QUEEN FRENZY CHAMP", 86, 89, _SCORE, "PET", 10000000),
        ("AUTOGRAPH HUNT CHAMP", 94, 97, _SCORE, "SYN", 10000000),
        ("CHAMPION OF THE WORLD", 102, 105, _SCORE, "WOW", 10000000)]),
}
MAIN = {"queen": "TOP PERFORMERS", "alien": "TOP MARINES"}


class Store:
    """The score areas of a machine's nvram file; ValueError when it is not one this reads."""

    def __init__(self, data, title):
        self.data = bytearray(data)
        self.shape, self.champs = CHAMPS[title]
        if len(data) < 0x20000:
            raise ValueError("the settings file is cut short")
        self.area(_MAIN, _MAIN_SHAPE)
        self.area(_CHAMPS, self.shape)

    def _entry(self, kind):
        for at in range(0, 0x400, 32):
            if struct.unpack_from("<I", self.data, at)[0] == kind:
                return at
        raise ValueError("it has no score table yet")

    def area(self, kind, shape):
        at = self._entry(kind)
        if (self.data[at + 4] >> 4, struct.unpack_from("<Q", self.data, at + 16)[0]) != shape:
            raise ValueError("this game version's table has another layout")
        d = self.data[kind * 0x1000:kind * 0x1000 + shape[1]]
        if self.data[at + 24] != sum(d) & 255:
            raise ValueError("the table is damaged")
        return d

    def _put(self, kind, d):
        self.data[kind * 0x1000:kind * 0x1000 + len(d)] = d
        self.data[self._entry(kind) + 24] = sum(d) & 255

    def main(self):
        d = self.area(_MAIN, _MAIN_SHAPE)
        return [(d[o + 5:o + 8].decode("latin-1"), int(d[o:o + 5].hex())) for o in range(0, 40, 8)]

    def put_main(self, lines):
        d = self.area(_MAIN, _MAIN_SHAPE)
        d[:40] = b"".join(bytes.fromhex("%010d" % score) + who.ljust(3).encode("latin-1") for who, score in lines)
        self._put(_MAIN, d)

    def champ(self, i):
        _name, who, at, what, _own, _figure = self.champs[i]
        d = self.area(_CHAMPS, self.shape)
        figure = int(d[at:at + 5].hex()) if what is _SCORE else struct.unpack_from("<" + what[0], d, at)[0]
        return d[who:who + 3].decode("latin-1"), figure

    def put_champ(self, i, initials, figure=None):
        _name, who, at, what, _own, _figure = self.champs[i]
        d = self.area(_CHAMPS, self.shape)
        d[who:who + 3] = initials.ljust(3).encode("latin-1")
        if figure is not None and what is _SCORE:
            d[at:at + 5] = bytes.fromhex("%010d" % figure)
        elif figure is not None:
            struct.pack_into("<" + what[0], d, at, figure)
        self._put(_CHAMPS, d)


def _teach(program):
    from .settings import high_scores
    got = high_scores(program)
    if not got:
        raise ValueError("no high scores in it")
    return got[1]


#: a game of a multi-boot card has a folder of its own
WHERE = PB_GAMEDIR + '; readlink -f "$G"'


class Scores(machine_scores.Tables):
    # the letters a player can pick on the machine: no digits
    names = machine_scores.names(3, "A-Z .&'-", "Type 1 to 3 letters. A space and . - & ' work too.")

    def __init__(self, machine, title, say=None):
        super().__init__()
        self.title = title
        if title not in CHAMPS:
            raise score_files.error("This app doesn't know this game's score tables.")
        self.file = "nvram/%s.nvr" % title
        self.was = score_files.fetch(machine, self._cd(), self.file)
        if self.file not in self.was:
            raise score_files.error("This machine has no saved scores yet. Let the game start once, then try again.")
        try:
            self.store = Store(self.was[self.file], title)
            self.store.main()
        except ValueError as e:
            raise score_files.error("This app can't read this machine's score tables (%s)." % e) from None
        # as the table has them: three letters, the spaces too
        self.own = [(who.ljust(3), score) for who, score in score_files.learn(
            machine, '"$(%s; echo "$G/pinprog")"' % PB_GAMEDIR, _teach, say)]

    @staticmethod
    def _cd():
        return PB_GAMEDIR + '; cd "$G"'

    def tables(self):
        out = [(MAIN.get(self.title, "HIGHEST SCORES"),
                [([who.rstrip()], score, (who, score) in self.own) for who, score in self.store.main()])]
        for i, (name, _who, _at, what, own, figure) in enumerate(self.store.champs):
            got = self.store.champ(i)
            more = [] if what is _SCORE else [{"shown": "%d %s" % (got[1], what[2:])}]
            out.append((name, [([got[0].rstrip()], got[1], got == (own, figure), *more)]))
        return out

    def rename(self, table, line, initials):
        if table:
            return self.store.put_champ(table - 1, initials[0])
        lines = self.store.main()
        lines[line] = (initials[0], lines[line][1])
        self.store.put_main(lines)

    def remove(self, table, line):
        if table:
            return self.store.put_champ(table - 1, *self.store.champs[table - 1][4:])
        lines = self.store.main()
        del lines[line]
        who, score = self.own[-1]
        self.store.put_main(lines + [(who, score_files.last_line(score, [s for _w, s in lines]))])

    def write(self, machine):
        score_files.write(machine, self._cd(), {self.file: bytes(self.store.data)}, self.was)
