"""PAD-2456: check the files a Send puts on the machine while the rest are still going.

Checking them after the upload left the machine's reader idle for the hours of a big Send, and then kept the Send
waiting on it with one of the machine's cores busy.  :class:`Arrivals` has a second connection read the files back
behind the upload, a big one in :data:`CHECK_SPAN` parts as those arrive (``padpieces check``, which reads what the
card holds, not what is still in memory).  At the end the Send's own connection takes from the other end of what is
left, so two cores work on it.

A checker that can't be reached is never a wrong file: what it leaves is asked over the Send's own connection.
"""

import contextlib
import os
import threading
import time

from . import send_pieces

#: a big file is checked in parts of this size (a multiple of a piece), small ones about this many bytes per command:
#: the bar moves, and both of the machine's cores have work until the end
CHECK_SPAN = 64 << 20
#: and no more than this many files per command
CHECK_FILES = 200


class Arrival:
    """One file on its way to the machine's *path*.  Called with how many of its first bytes are there for good
    (the ``arrived`` of the file object that is uploaded); 0 says it starts over."""

    def __init__(self, owner, name, path, size, sha1, words, final, repair, digest):
        self.owner, self.name, self.path, self.size, self.sha1 = owner, name, path, size, sha1
        self.words, self.final, self.repair = words, final, repair
        #: its pieces' sha1s, end to end, when it is checked in parts; None: whole, once it is all there
        self.digest = digest
        self.run = 0                            # which time it is being sent: answers about an earlier one don't count
        self.upto = self.left = self.checked = 0
        self.complete, self.ok = False, None    # ok: None until every part of it is answered

    def __call__(self, upto):
        self.owner._arrived(self, upto)

    def done(self):
        """All of it is there, its size, owner and mode set."""
        self.owner._complete(self)


class Arrivals:
    """The files one Send expects on *machine*.  Only :meth:`settle` and :meth:`finish` act on what the reading
    found, on the Send's thread: a file is renamed into place, put right, or ends the Send.

    *temps*: the Send's list of files to remove when it fails; those renamed into place are taken off it.
    ``PAD_SEND_CHECK_AFTER=1``: nothing is read before :meth:`finish`, and files are hashed whole."""

    WHAT = "Checking the files that arrived"
    TRIES = 6                                   # connections in a row that brought no answer before it stops dialling
    WAIT = 5.0

    def __init__(self, machine, temps=None, cancel=None):
        self.machine, self.cancel = machine, cancel or (lambda: False)
        self.temps = [] if temps is None else temps
        self.after = os.environ.get("PAD_SEND_CHECK_AFTER", "0") == "1"
        self._cv = threading.Condition()
        self._queue, self._out, self._entries = [], [], []
        self._lane = self._thread = self._helper = None
        self._since = 0.0
        self._stopped = self._finishing = self._alone = False

    # ---- what is on its way
    def expect(self, name, path, size, sha1, words, final=None, repair=None, digests=None):
        """A file about to go to *path* that must hash to *sha1*.  *name* goes into *words* when it doesn't, unless
        *repair* puts it right; it is renamed to *final* once checked.  *digests*: gives ``(sha1, piece sha1s)``."""
        from .remote_send import RAW_MIN
        digest = None
        if digests is not None and size >= RAW_MIN and not self.after and "\n" not in path and self._parts():
            whole, digest = digests()
            if whole != sha1:
                digest = None
        entry = Arrival(self, name, path, size, sha1, words, final, repair, digest)
        with self._cv:
            self._entries.append(entry)
        return entry

    def _parts(self):
        if self._helper is None:
            self._helper = bool(self.machine.pieces_ready())
        return self._helper

    def _arrived(self, entry, upto):
        with self._cv:
            if upto <= 0:
                self._forget(entry)
            elif entry.digest is not None and entry.ok is not False:
                # the last part waits for done(): the file's size is checked with it
                while entry.upto + CHECK_SPAN < min(upto + 1, entry.size):
                    self._add(entry, entry.upto, CHECK_SPAN, False)
                    entry.upto += CHECK_SPAN
        if entry.upto:
            self._begin()

    def _complete(self, entry):
        with self._cv:
            entry.complete = True
            if entry.ok is False:
                return
            if entry.digest is None:
                self._add(entry, None, entry.size, True)
            while entry.digest is not None and entry.upto < entry.size:
                n = min(CHECK_SPAN, entry.size - entry.upto)
                self._add(entry, entry.upto, n, entry.upto + n >= entry.size)
                entry.upto += n
        self._begin()

    def _begin(self):
        """Have the second connection read, from the first part that is there: a Send can be one big file."""
        if not self.after and not self._alone and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._work, name="pad-send-arrivals", daemon=True)
            self._thread.start()

    def _forget(self, entry):
        entry.run += 1
        entry.upto = entry.left = entry.checked = 0
        entry.ok = None
        self._queue = [i for i in self._queue if i[0] is not entry]

    def _add(self, entry, off, n, last):
        entry.left += 1
        self._queue.append((entry, entry.run, off, n, last))
        self._cv.notify_all()

    def busy(self):
        """Whether the second connection has files to read: other reading in the background waits meanwhile."""
        with self._cv:
            return self._lane is not None and bool(self._queue or self._out)

    # ---- the reading
    def _take(self, back):
        """The next items for one command, all in parts or all whole, from the queue's front or its *back*.  Under
        the lock."""
        if not self._queue:
            return []
        order = self._queue[::-1] if back else self._queue
        parts, batch, size = order[0][2] is not None, [], 0
        for item in order:
            if (item[2] is not None) != parts:
                continue
            if batch and (size + item[3] > CHECK_SPAN or len(batch) >= CHECK_FILES):
                break
            batch.append(item)
            size += item[3]
        taken = {id(i) for i in batch}
        self._queue = [i for i in self._queue if id(i) not in taken]
        return batch

    @staticmethod
    def _ask(conn, batch, helper=None):
        """``{index in batch: right or wrong}`` of the items *conn* could answer."""
        if batch[0][2] is None:
            got = conn.file_sha1s([i[0].path for i in batch])
            return {k: tuple(got[i[0].path]) == ("file", i[0].sha1)
                    for k, i in enumerate(batch) if got.get(i[0].path)}
        got = conn.check_ranges([(off, n, e.path) for e, _run, off, n, _last in batch], helper) or {}
        out, piece = {}, send_pieces.PIECE
        for k, (e, _run, off, n, last) in enumerate(batch):
            if (e.path, off) in got:
                size, sums = got[(e.path, off)]
                at = off // piece * 20
                out[k] = (sums == e.digest[at:at + (n + piece - 1) // piece * 20]
                          and (not last or size == e.size))
        return out

    def _answer(self, batch, got, sure):
        """Take *got* in.  What has no answer goes back; asked over the Send's own connection (*sure*) it is hashed
        whole next, and is wrong when that brought nothing either."""
        with self._cv:
            back = []
            for k, item in enumerate(batch):
                e, run, off, n, _last = item
                if run != e.run or e.ok is False:
                    continue
                right = got.get(k)
                if right is None and not sure:
                    back.append(item)
                elif right is None and off is not None:
                    self._forget(e)
                    e.digest = None
                    self._add(e, None, e.size, True)
                elif not right:
                    e.ok = False
                    self._queue = [i for i in self._queue if i[0] is not e]
                else:
                    e.left -= 1
                    e.checked += n
                    if e.complete and not e.left:
                        e.ok = True
            self._queue[:0] = [i for i in back if i[0].ok is not False]
            self._out = [] if not sure else self._out
            self._cv.notify_all()

    def _work(self):
        fails = 0
        try:
            while True:
                with self._cv:
                    while not self._queue and not self._stopped and not self._finishing:
                        self._cv.wait()
                    if self._stopped or not self._queue:
                        return
                batch, got = [], {}
                try:
                    if self._lane is None:
                        lane = self.machine.check_lane()
                        if lane is None:
                            self._alone = True
                            return
                        with self._cv:
                            self._lane = lane
                    lane = self._lane
                    with self._cv:
                        batch = self._out = self._take(False)
                        self._since = time.monotonic()
                    if not batch:
                        continue
                    got = self._ask(lane, batch, getattr(self.machine, "_pieces", None))
                except Exception:                       # noqa: BLE001 - asked again, or over the Send's own connection
                    pass
                self._answer(batch, got, False)
                if got:
                    fails = 0
                    continue
                # the connection dropped (the Send's own likely did too, and dials again), or its helper is gone
                fails += 1
                self._drop()
                if fails >= self.TRIES:
                    self._alone = True
                    return
                with self._cv:
                    if self._cv.wait_for(lambda: self._stopped or self._finishing, self.WAIT):
                        return
        finally:
            self._drop()

    def _drop(self):
        with self._cv:
            lane, self._lane = self._lane, None
        if lane is not None:
            with contextlib.suppress(Exception):
                lane.close()

    def _overdue(self):
        """A connection that has gone quiet under a read is given up on (its read ends there)."""
        with self._cv:
            late = self._out and time.monotonic() - self._since > 120 + sum(i[3] for i in self._out) / (1 << 20)
        if late:
            self._drop()

    # ---- the Send's thread: acting on it
    def check(self):
        """Raise for a file that arrived wrong and can't be put right."""
        with self._cv:
            bad = [e for e in self._entries if e.ok is False and e.repair is None]
        if bad:
            from .remote_send import SendError
            raise SendError(bad[0].words % ", ".join([e.name for e in bad if e.words == bad[0].words][:3]))

    def _place(self):
        with self._cv:
            good = [e for e in self._entries if e.ok]
            self._entries = [e for e in self._entries if not e.ok]
        moves = [e for e in good if e.final is not None]
        if moves:
            self.machine.commit([(e.path, e.final) for e in moves], [], [])
            for e in moves:
                self.temps.remove(e.path)

    def settle(self):
        """Act on what has been answered: checked files go into place, one that can be put right is, and a wrong one
        ends the Send."""
        self._overdue()
        self._place()
        self.check()
        with self._cv:
            mend = [e for e in self._entries if e.ok is False and e.complete]
        for e in mend:
            e.repair()                                  # checks what it wrote
            e.ok = True
        if mend:
            self._place()

    def finish(self, progress=None):
        """Every file expected so far is checked and settled: the Send waits here for what is left."""
        with self._cv:
            entries = list(self._entries)
            self._finishing = True
            self._cv.notify_all()
        total, said = sum(e.size for e in entries), None

        def tell():
            nonlocal said
            done = sum(e.size if e.ok is not None else min(e.checked, e.size) for e in entries)
            if progress is not None and total and done != said:
                said = done
                progress(done, total, self.WHAT)

        try:
            while True:
                tell()
                self.settle()
                if self.cancel():
                    from .remote_send import SendError
                    raise SendError("Send canceled.")
                with self._cv:
                    batch = self._take(True)
                    if not batch:
                        if not self._out:
                            break
                        self._cv.wait(0.2)
                        continue
                self._answer(batch, self._ask(self.machine, batch), True)
            self.settle()
            tell()
            if self._thread is not None:
                self._thread.join(10)                   # it ends with nothing left to read
        finally:
            with self._cv:
                self._finishing = False

    def stop(self, keep=False):
        """Give the second connection up.  *keep*: the Send ended early, and files already checked still go into
        place while the machine is there."""
        with self._cv:
            self._stopped = True
            self._queue = []
            self._cv.notify_all()
        self._drop()                                    # a read under way ends there
        if self._thread is not None:
            self._thread.join(5)
        if keep and getattr(self.machine, "_alive", lambda: True)():
            with contextlib.suppress(Exception):
                self._place()
