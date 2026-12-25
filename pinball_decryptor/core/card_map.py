"""PAD-2347: where on the card a flash or a card save has got to, for the picture beside the progress bar
(webui/static/js/core/cardpicture.js).

The card is cut into :data:`CELLS` equal cells.  The code that moves the bytes says what it did with each chunk and the
map keeps one character per cell:

    ``.``  free space this run never touches        ``-``  still to do
    ``w``  written (or, for a save, copied)          ``t``  already on the card, left as it was
    ``W``  written, and read back                    ``T``  already there, and read back

A cell changes only once EVERY byte due in it is done, so the picture is never ahead of the bar.  What leaves here is
always the whole picture, not a change to it: the elevated helper's progress file only ever holds its latest state
(core/elevated_flash.py), so a change could be missed and a picture cannot."""

import bisect

CELLS = 168             # 14 columns of 12 on the page (cardpicture.js ROWS)
FREE, WAITING, WRITTEN, THERE = ".", "-", "w", "t"
_CHECKED = {WRITTEN: "W", THERE: "T"}


class CardMap:
    """The picture of one run.  *size* is the bytes the picture covers and *ranges* ``[(offset, length)]`` the parts this
    run goes over (None: all of it); the rest is drawn as *rest*.  *emit* is given the picture (:meth:`snapshot`) at
    each change.  *kind* is ``"flash"`` or ``"save"``."""

    def __init__(self, size, ranges=None, emit=None, kind="flash", rest=FREE, cells=CELLS):
        self.size = max(1, int(size))
        self.kind = kind
        self.phase = "write"
        self.at = 0
        self._emit = emit
        n = max(1, min(cells, self.size))
        self._edges = [c * self.size // n for c in range(n + 1)]
        self._due = [0] * n
        for off, length in ([(0, self.size)] if ranges is None else ranges):
            for c, part in self._parts(off, length):
                self._due[c] += part
        self._left = list(self._due)
        self._wrote = [False] * n
        self._unread = [False] * n
        self.cells = [WAITING if due else rest for due in self._due]
        self._linear = 0

    def _parts(self, pos, length):
        """``(cell, bytes)`` for each cell the span touches."""
        end = min(pos + length, self.size)
        c = bisect.bisect_right(self._edges, pos) - 1
        while pos < end:
            stop = min(end, self._edges[c + 1])
            yield c, stop - pos
            pos = stop
            c += 1

    def _land(self, pos, length, turn):
        for c, part in self._parts(pos, length):
            if self._left[c] <= 0:
                continue
            self._left[c] -= part
            self.at = c
            if self._left[c] <= 0:
                turn(c)

    def wrote(self, pos, length, held=False, unread=False):
        """The chunk at *pos* is on the card (or in the saved image).  *held*: the card had it already; *unread*: known
        without reading it (PAD-2457)."""
        if unread:
            for c, _part in self._parts(pos, length):
                self._unread[c] = True
        if not held:
            for c, _part in self._parts(pos, length):
                self._wrote[c] = True

        def turn(c):
            self.cells[c] = WRITTEN if self._wrote[c] else THERE
        self._land(pos, length, turn)
        self.show()

    def start_check(self, ranges=None):
        """The read-back starts: over the same parts again, or only over *ranges* (PAD-2457: what was written).  What was
        compared on the card while writing counts as checked; what was left unread does not."""
        self.phase = "check"
        self.at = 0
        self._left = list(self._due)
        if ranges is not None:
            self._left = [0] * len(self._due)
            for off, length in ranges:
                for c, part in self._parts(off, length):
                    self._left[c] += part
            for c, cell in enumerate(self.cells):
                if (cell == THERE and self._due[c] and not self._left[c]
                        and not self._unread[c]):
                    self.cells[c] = _CHECKED[cell]
        self._linear = 0
        self.show()

    def checked(self, pos, length):
        """The chunk at *pos* was read back and matches."""
        def turn(c):
            self.cells[c] = _CHECKED.get(self.cells[c], self.cells[c])
        self._land(pos, length, turn)
        self.show()

    # -- a run that knows how much is done but not where on the card (a stick copied file by file, partclone) --
    def _to(self, done, total, step):
        upto = int(self.size * min(max(done, 0), total) // total) if total and total > 0 else 0
        if upto > self._linear:
            at, self._linear = self._linear, upto
            step(at, upto - at)

    def fill_to(self, done, total, held=False):
        """*held*: what was done since the last call was there already."""
        self._to(done, total, lambda pos, length: self.wrote(pos, length, held))

    def check_to(self, done, total):
        self._to(done, total, self.checked)

    # -- out --
    def snapshot(self):
        return {"kind": self.kind, "phase": self.phase, "cells": "".join(self.cells), "at": self.at}

    def show(self):
        if self._emit is None:
            return
        try:
            self._emit(self.snapshot())
        except Exception:                               # noqa: BLE001 - a picture never stops the write it shows
            self._emit = None


def card_kw(on_card):
    """``{"on_card": cb}`` for a call that takes one, nothing when no picture is wanted."""
    return {} if on_card is None else {"on_card": on_card}
