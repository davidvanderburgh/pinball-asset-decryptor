"""What a Whitestar or Data East game plays, for the Emulate tab's Sound and video log (PAD-2809, PAD-2812).

The game asks its sound board for sounds by number, and PinMAME hands the bytes over.  A
byte of 0xFC and up picks the table the numbers after it are in: 0xFE the second one,
0xFC and 0xFD the first (measured by playing a board whose tables held one sound each).
The older board of Data East's games has one table, and every byte is a number in it.
The names are the ones Extract gives the files.
"""

import ctypes

from . import sound_chips, sound_pipeline

#: an effect of more recordings than this is a little score: only its longest is named
MANY = 3


class Commands:
    """The bytes sent to the sound board since the last look.  PinMAME keeps only the
    last few, so look often."""

    def __init__(self, lib):
        self._new = lib.PinmameGetNewSoundCommands
        self._new.argtypes, self._new.restype = [ctypes.c_void_p], ctypes.c_int
        self._buf = (ctypes.c_int * (4 * max(16, lib.PinmameGetMaxSoundCommands())))()

    def read(self):
        return [self._buf[i] & 0xFF for i in range(max(0, self._new(self._buf)))]


class Heard:
    """Makes the log's lines of the bytes the game sends."""

    def __init__(self, zip_path, one_table=False):
        self._one_table = one_table
        board = sound_chips.read_board(zip_path)
        self._table = 0
        self._play = {}                     # (table, number) -> its lines
        for entry in board.entries.values():
            if entry.is_song:
                self._put(entry, [{"k": "music", "f": entry.stem}])
        by_entry = {}
        for rel, rec in sound_pipeline._names(board).items():
            for entry in rec.entries:
                if not entry.is_song:
                    by_entry.setdefault(id(entry), (entry, []))[1].append((rec.seconds, rel))
        for entry, recs in by_entry.values():
            if len(recs) > MANY:
                recs = [max(recs)]
            self._put(entry, [{"k": "sound", "f": rel.rsplit("/", 1)[-1][:-4]} for _secs, rel in recs])

    def _put(self, entry, lines):
        for command in entry.commands:
            self._play[command] = lines

    def feed(self, data):
        out = []
        for byte in data:
            if byte >= 0xFC and not self._one_table:
                self._table = 1 if byte & 2 else 0
            else:
                out += [dict(line, ch=self._table) for line in self._play.get((self._table, byte), ())]
        return out
