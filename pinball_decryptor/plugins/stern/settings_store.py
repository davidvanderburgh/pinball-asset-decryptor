"""The operator settings a Stern machine plays by, read and written in its saved settings (PAD-2777).

Pure: bytes in, bytes out.  The machine's side is :mod:`.house_rules`.

The values are in ``/data/nv/<title>/LKRAM/<generation>`` (:mod:`.score_store` has the file's layout), in the block with
id 0xedfea13d on Spike 2 and 0x593f102b on Spike 3: u32 element size (8), u32 count, then an element per
setting, ``u32 value | u8 check | 3 bytes nobody reads``.  The check is the inverted sum of the value's four bytes.  The
element's place is the ``id`` of the setting's record in ``NVM/<generation>``, which is keyed by ``SHA1(menu caption)``
and has its smallest and largest value (:func:`.machine_settings.parse_store`).  So a setting is found by the words on
the machine's own menu, the same on every game.

The game plays from LKRAM and copies it to NVM, so the values are LKRAM's: NVM can be one save behind.
"""
import struct

from .machine_settings import caption_key, parse_store
from .score_store import SCORE_ID, SPIKE3_ID, StoreError, blocks, check_file, seal

SETTINGS_IDS = (0xEDFEA13D, 0x593F102B)
_ELEMENT = 8


class Settings:
    def __init__(self, live, copy):
        self.live = bytearray(live)
        check_file(self.live, "settings file")
        try:
            self._records = parse_store(copy)
        except ValueError:
            raise StoreError("the settings store has a layout this app doesn't know") from None
        for ident, at, end in blocks(self.live):
            if ident in SETTINGS_IDS and end - at >= 8:
                size, count = struct.unpack_from("<II", self.live, at)
                if size == _ELEMENT and at + 8 + size * count <= end:
                    self._at, self._count = at + 8, count
                    break
        else:
            raise StoreError("the settings file has no settings this app can read")

    def _where(self, caption):
        """Where *caption*'s value is, or None when this game has no such setting."""
        rec = self._records.get(caption_key(caption))
        if rec is None:
            return None
        if not 0 < rec["id"] < self._count:
            raise StoreError("the settings store and the settings file don't match")
        at = self._at + rec["id"] * _ELEMENT
        if self.live[at + 4] != _check(self.live[at:at + 4]):
            raise StoreError("a setting's check does not hold")
        return at

    def get(self, caption):
        """What the machine plays with, or None when this game has no such setting."""
        at = self._where(caption)
        return None if at is None else struct.unpack_from("<i", self.live, at)[0]

    def limits(self, caption):
        """``(smallest, largest)`` the machine's menu lets one pick, or None."""
        rec = self._records.get(caption_key(caption))
        return None if rec is None else tuple(struct.unpack("<2i", struct.pack("<2I", rec["min"], rec["max"])))

    def put(self, caption, value):
        """Set *caption*, kept within what the machine's menu allows.  The value it got, or None for a setting this
        game doesn't have."""
        at = self._where(caption)
        if at is None:
            return None
        low, high = self.limits(caption)
        value = max(low, min(high, int(value))) if low <= high else int(value)
        struct.pack_into("<i", self.live, at, value)
        self.live[at + 4] = _check(self.live[at:at + 4])
        return value

    def scores(self):
        """The high score table's bytes, to show that a change leaves them alone."""
        return b"".join(bytes(self.live[at:end]) for ident, at, end in blocks(self.live) if ident in (SCORE_ID, SPIKE3_ID))

    def file(self):
        """The live file to write."""
        return seal(self.live)


def _check(value):
    return ~sum(value) & 0xFF
