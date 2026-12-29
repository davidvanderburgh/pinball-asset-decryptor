"""PAD-2612: how much of a Send has landed on the machine, for the picture beside the progress bar
(webui/static/js/core/sendpicture.js).

The changed files are laid end to end and cut into cells as a card is (:class:`~.card_map.CardMap`): ``w`` sent over the
network, ``t`` already on the machine (in its place, or copied there from elsewhere on its card), ``-`` still to come.
The engines say which bytes of which file are there just before they move the bar, so the picture and the bar agree.

An engine finds the picture on its machine (:func:`picture_of`), so nothing that sends without one needs to know."""

import time

from .card_map import THERE, WAITING, WRITTEN, CardMap

CELLS = 118             # the dots of the machine (sendpicture.js MACHINE)
SHOW_S = 0.1            # a file on its way moves at most this often


class SendMap(CardMap):
    """The picture of one Send.  Until :meth:`plan` says what goes, it is an empty machine (phase ``compare``)."""

    def __init__(self, emit=None, clock=time.monotonic):
        super().__init__(CELLS, emit=emit, kind="send", cells=CELLS)
        self.phase = "compare"
        self._clock, self._shown = clock, None
        self._clear()

    def _clear(self):
        self._files = {}                                # {path: [index, offset, size, sent, kept]}
        self.file, self.frac = -1, 0.0
        self.sent = self.kept = 0

    def plan(self, files):
        """What goes, ``[(path, size)]`` in the order it is sent.  Again for a Send that starts over."""
        files = [(path, int(size)) for path, size in files if size]
        total = sum(size for _path, size in files)
        self._clear()
        if not total:
            return
        super().__init__(total, emit=self._emit, kind="send", cells=CELLS)
        self.phase = "send"
        at = 0
        for i, (path, size) in enumerate(files):
            self._files[path] = [i, at, size, 0, 0]
            at += size
        self._tell(True)

    def landed(self, path, off, n):
        """*n* bytes of *path* at *off* went over the network and are on the machine."""
        self._add(path, off, n, True)

    def held(self, path, off, n):
        """*n* bytes of *path* at *off* were on the machine already."""
        self._add(path, off, n, False)

    def upto(self, path, done):
        """The first *done* bytes of *path* are over (an upload counts from its start).  Never goes back: an upload
        started again after a dropped connection counts from 0."""
        f = self._files.get(path)
        if f:
            self._add(path, f[3], done - f[3], True)

    def _add(self, path, off, n, sent):
        f = self._files.get(path)
        n = min(n, f[2] - f[3] - f[4]) if f else 0      # a file put right after its check is all there already
        if n <= 0:
            return
        f[3 if sent else 4] += n
        moved = False
        if sent:
            self.sent += n
            moved, self.file = self.file != f[0], f[0]
            self.frac = f[3] / (f[2] - f[4])            # of what crosses the network
        else:
            self.kept += n
            if self.file == f[0]:
                self.frac = f[3] / max(1, f[2] - f[4])
        before = list(self.cells)
        for c, _part in self._parts(f[1] + off, n):
            self._wrote[c] = self._wrote[c] or sent

        def turn(c):
            self.cells[c] = WRITTEN if self._wrote[c] else THERE
        self._land(f[1] + off, n, turn)
        self._tell(moved or before != self.cells)

    def finish(self):
        """The Send is done: the whole machine is lit.  With nothing to send it had everything already."""
        rest = WRITTEN if self._files else THERE
        self.cells = [rest if c == WAITING else c for c in self.cells]
        self.file = -1
        self._tell(True)

    def snapshot(self):
        return dict(super().snapshot(), file=self.file, frac=round(self.frac, 3))

    def _tell(self, now):
        t = self._clock()
        if now or self._shown is None or t - self._shown >= SHOW_S:
            self._shown = t
            self.show()


class _NoPicture:
    """A Send nobody is watching."""

    def plan(self, files):
        pass

    def landed(self, path, off, n):
        pass

    held = landed

    def upto(self, path, done):
        pass


_NONE = _NoPicture()


def picture_of(machine):
    """The picture of the Send to *machine*, or one that does nothing."""
    return getattr(machine, "picture", None) or _NONE
