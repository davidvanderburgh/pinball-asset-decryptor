"""PAD-2424: the factory settings of a Stern S.A.M. game (2006-2014).

The code update is a plain ARM image loaded at 0x04000000, so a pointer is a
file offset plus that.  Its operator settings are one array of 32-byte
records, the same record the Spike 1 games kept
(:mod:`.spike1_adjustments`)::

    +0  RAM slot      +4  default      +8  min        +0xC max
    +0x10 step        +0x14 scale      +0x18 names    +0x1C type

``names`` points at one string pointer per language, English first.  There
are no symbols: the table is found through the name every game has,
``BALLS PER GAME``, walking its records both ways.  Record 0 is a filler
called ``INVALID``.

A machine with no saved settings copies the defaults out of the table.  A
changed default is the same size, and only the update's own checksums move
(:func:`...pinmame_classic.sam_sound.fix_checksums`).
"""
from __future__ import annotations

import struct

from ...core import adj_records as AR
from .spike1_adjustments import _label_from_name

BASE = 0x04000000
STRIDE = 32
_REC = struct.Struct("<IiiiiiII")
_RAM = (0x02100000, 0x02200000)
ANCHOR = b"BALLS PER GAME\0"
_FIELD = {"default": 4, "min": 8, "max": 12}

#: The one type whose captions are certain; the rest show their number.
_TYPE_YES_NO = 9


class SamAdjustmentError(AR.AdjError):
    """No settings table; the message is for the log and the tab."""


class SamAdjustments:
    """The settings table of the game file *data*."""

    def __init__(self, data):
        self.data = bytes(data)
        self.records = self._find()

    # -- finding the table ------------------------------------------------
    def _name(self, ptr):
        """The English string of the name list at *ptr*, or None."""
        off = ptr - BASE
        if not 0 < off <= len(self.data) - 4:
            return None
        at = struct.unpack_from("<I", self.data, off)[0] - BASE
        if not 0 < at < len(self.data):
            return None
        end = self.data.find(b"\0", at, at + 80)
        text = self.data[at:end] if end > at else b""
        if not text or any(c < 32 or 127 <= c < 0xA0 for c in text):
            return None
        return text.decode("latin-1")

    def _record(self, off):
        if not 0 <= off <= len(self.data) - STRIDE:
            return None
        ram, default, lo, hi, step, _scale, names, typ = _REC.unpack_from(
            self.data, off)
        if not _RAM[0] <= ram < _RAM[1]:
            return None
        name = self._name(names)
        if name is None:
            return None
        return {"offset": off, "label": name, "default": default, "min": lo,
                "max": hi, "step": step, "type": typ & 0xFFFF}

    def _refs(self, off):
        """Every word-aligned place in the file that points at *off*."""
        want, at = struct.pack("<I", off + BASE), -1
        while True:
            at = self.data.find(want, at + 1)
            if at < 0:
                return
            if at % 4 == 0:
                yield at

    def _find(self):
        text = -1
        while True:
            text = self.data.find(ANCHOR, text + 1)
            if text < 0:
                raise SamAdjustmentError("This game file's settings table "
                                         "wasn't found.")
            for names in self._refs(text):
                for ref in self._refs(names):
                    at = ref - 0x18
                    if self._record(at) is None:
                        continue
                    while self._record(at - STRIDE):
                        at -= STRIDE
                    out = []
                    while True:
                        rec = self._record(at)
                        if rec is None:
                            break
                        out.append(rec)
                        at += STRIDE
                    if len(out) >= 20:
                        return out

    # -- the tab's rows ---------------------------------------------------
    def _named(self):
        """``[(row, record)]`` of every setting an operator can change."""
        rows, recs = [], []
        for i, r in enumerate(self.records):
            if r["label"] == "INVALID" or not (
                    r["min"] <= r["default"] <= r["max"]) \
                    or r["min"] == r["max"]:
                continue
            yes_no = r["type"] == _TYPE_YES_NO and (r["min"], r["max"]) == (
                0, 1)
            rows.append({
                "id": i, "label": _label_from_name(r["label"]),
                "default": r["default"], "min": r["min"], "max": r["max"],
                "step": r["step"] or 1,
                "labels": ["No", "Yes"] if yes_no else None, "status": None})
            recs.append(r)
        # the key is made of the label, so a preset carries to the titles that
        # have the same setting and touches no other era's
        for row in AR.unique_names(rows):
            row["name"] = "SAM_" + row["name"].upper()
        return list(zip(rows, recs))

    def rows(self):
        """One row per setting, in the shape
        :meth:`.spike1_adjustments.Spike1Adjustments.rows` gives."""
        return [row for row, _rec in self._named()]

    # -- the bake ---------------------------------------------------------
    def patched(self, values, ranges=None, log=None):
        """``(settings written, new file bytes)`` with *values* ``{name:
        default}`` and *ranges* ``{name: (min, max)}`` in the table and the
        checksums right.  A name this game doesn't have is skipped; a value
        outside its range is pulled into it."""
        from ..pinmame_classic import sam_sound
        image = bytearray(self.data)
        trailer = sam_sound.has_trailer(self.data)
        changes, n = [], 0
        for row, rec in self._named():
            name = row["name"]
            new = {}
            rng = (ranges or {}).get(name)
            if rng is not None:
                lo, hi = int(rng[0]), int(rng[1])
                if lo > hi:
                    raise SamAdjustmentError(
                        "%s: %d to %d is not a range" % (row["label"], lo, hi))
                new["min"], new["max"] = lo, hi
            if name in (values or {}):
                lo = new.get("min", rec["min"])
                hi = new.get("max", rec["max"])
                new["default"] = max(lo, min(hi, int(values[name])))
            if not new:
                continue
            n += 1
            for field, value in new.items():
                at = rec["offset"] + _FIELD[field]
                old = bytes(image[at:at + 4])
                now = struct.pack("<i", value)
                if now != old:
                    image[at:at + 4] = now
                    changes.append((at, at + 4, sum(now) - sum(old)))
            if log and "default" in new:
                shown = (row["labels"][new["default"]] if row["labels"]
                         else new["default"])
                log("  %s: %s" % (row["label"], shown))
        if changes:
            try:
                sam_sound.fix_checksums(image, changes, trailer)
            except sam_sound.SamSoundError as e:
                raise SamAdjustmentError(str(e))
        return n, bytes(image)


def is_sam_file(path):
    """Whether *path* is a SAM code update (or a zip of one), by its name,
    size and checksum family; never opens a card image."""
    from ..pinmame_classic import sam
    try:
        return sam.identify(path) is not None
    except OSError:
        return False


def read_rows(path):
    from . import sam_audio
    data, _match = sam_audio.read_image(path)
    return SamAdjustments(data).rows()


def bake_file(path, values, ranges=None, log=None):
    """Write *values* into the built game file *path*, in place.  -> how
    many settings were written."""
    import os
    with open(path, "rb") as f:
        data = f.read()
    n, new = SamAdjustments(data).patched(values, ranges, log)
    if new != data:
        tmp = path + ".part"
        with open(tmp, "wb") as f:
            f.write(new)
        os.replace(tmp, path)
    return n
