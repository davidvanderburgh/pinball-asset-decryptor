"""PAD-2280: a Replace tab's list while the Extract that fills it still runs.

The run keeps a record of its files (:class:`...core.extract_feed.ExtractFeed`).
Once it has listed a kind of file, that kind's tab opens: the files still to
come are rows like the others, marked "Waiting", and each one fills in as it
lands.  A replacement can be picked for any of them, and Play on a waiting row
puts its file next in line and plays it when it is there.

:class:`LiveExtractMixin` is what the Audio, Video, Images and Text tabs share.
A tab sets ``LIVE_KIND`` and the ``_live_*`` hooks at the end of the class.
"""

import os
import threading
import time

from ..core import extract_feed

WAITING = "Waiting…"
# files nobody listed first (a music bank's songs) come in bunches: one new
# look at the folder answers for all that landed within this many ms
RESCAN_MS = 1500
READ_S = .2                 # rows are filled in this often as files are read


def _same(a, b):
    return bool(a and b) and (os.path.normcase(os.path.abspath(a))
                              == os.path.normcase(os.path.abspath(b)))


class LiveExtractMixin:
    LIVE_KIND = ""
    LIVE_SHOWS_WAITING = True   # False: a file is listed only once it is there

    LIVE_COUNTS = False         # True: the tab shows how many have landed

    _live_feed = None           # the run this tab's list was last read under
    _live_waiting = frozenset()  # the listed rels whose files are still to come
    _live_reading = frozenset()  # landed, and their rows not filled in yet
    _live_play = None           # (rel, side) to play when it lands
    _live_restored = 0          # feed.restored as the picks were last read
    _live_asked = frozenset()   # landed rels that already had us look again
    _live_quiet = False         # the next scan leaves the list standing
    _live_quiet_id = None       # ... and this is that scan's id
    _live_reload = False        # its end reads the saved picks again
    _live_job = None
    _live_early = False         # the list was read before the run gave its own
    _live_opening = False       # the first scan for this run is under way

    # -- asked by the tab ---------------------------------------------------
    def _live_on(self):
        """An Extract is filling the folder this list shows."""
        feed = self._live_feed
        return feed is not None and not feed.finished

    def _is_waiting(self, rel):
        return rel in self._live_waiting

    def _live_expected(self, path):
        """The files still to come, asked before the folder is walked."""
        feed = extract_feed.active_feed(path)
        return ([] if feed is None or not self.LIVE_SHOWS_WAITING else
                [r for r in feed.rows(self.LIVE_KIND) if r.waiting])

    def _live_rels(self, feed):
        """The files of the run this tab should have a row for by now."""
        return {r.rel for r in feed.rows(self.LIVE_KIND)
                if self.LIVE_SHOWS_WAITING or not r.waiting}

    def _live_slots(self, slots, expected):
        """*slots* off the disk with the files still to come beside them.  A
        file an earlier Extract left under the same name is still to come."""
        if not expected:
            return slots
        by_rel = {s.rel_path: s for s in slots}
        for row in expected:
            if row.waiting or row.rel not in by_rel:
                slot = self._live_slot(row)
                slot.planned = True
                by_rel[row.rel] = slot
        return sorted(by_rel.values(), key=lambda s: s.rel_path.lower())

    def _live_take_quiet(self, scan_id):
        """True when the scan starting as *scan_id* must leave the list as it
        is until its answer is in."""
        quiet, self._live_quiet = self._live_quiet, False
        self._live_quiet_id = scan_id if quiet else None
        return quiet

    def _live_populate(self, slots, scan_id, scan_dir):
        """A scan's answer is about to be shown.  True when it was a quiet
        one: the selection and what is playing stay."""
        feed = self._live_feed = extract_feed.active_feed(scan_dir)
        waiting = set()
        if feed is not None:
            waiting = {r.rel for r in feed.rows(self.LIVE_KIND) if r.waiting}
            self._live_restored = feed.restored
        # read before the run said what it will write (the locked tab was
        # clicked): an earlier Extract's files, to be read again once it has
        self._live_early = (feed is not None
                            and self.LIVE_KIND not in feed.open_kinds())
        for s in slots:
            if getattr(s, "planned", False) and s.rel_path not in waiting:
                self._live_filled(s)
        self._live_opening = False
        have = {s.rel_path for s in slots}
        self._live_waiting = waiting & have
        self._live_reading = frozenset()        # the walk filled them in
        if feed is not None:
            # listed or written while the folder was being walked
            missed = self._live_rels(feed) - have
            if missed - self._live_asked:
                self._live_look_soon(missed)
        if self._live_reload:
            self._live_reload = False
            self._live_set_dir("")      # its picks are read from the folder
        self._live_count()
        quiet = self._live_quiet_id == scan_id
        self._live_quiet_id = None
        return quiet

    def _live_ask(self, rel, side):
        """*rel* is being opened, to play *side* when given.  True when its
        file is still to come: it goes next in line and plays once there."""
        self._live_play = None
        if not self._is_waiting(rel):
            return False
        if side:
            self._live_play = (rel, side)
            self._live_feed.want(rel)
        return True

    def _live_invalidate(self):
        """The Extract is over and the list on screen was read while it ran:
        read it again without taking it away.  False: nothing to keep."""
        feed = self._live_feed
        if (feed is None or not _same(self._live_dir(), feed.folder)
                or self.window.current_tab_key() != self.key):
            return False
        self._live_again(reload=True)
        return True

    # -- the run's news -------------------------------------------------------
    def on_extract_progress(self, feed, fresh):
        """MainWindow.on_extract_progress: *fresh* files landed (or the lists
        changed, or the run ended)."""
        path = self._live_path()
        if not _same(path, feed.folder):
            if feed is self._live_feed:
                self._live_count(over=True)     # the tab moved to another folder
            return
        if feed.finished:
            self._live_count(over=True)
            if feed is self._live_feed and not feed.success:
                # cancelled or failed: the tab closes, and opens on a fresh read
                self._live_forget()
                if not extract_feed.is_incomplete(feed.folder):
                    self._live_open()
            return
        if feed is not self._live_feed:
            # another run: what this tab shows is the last extract's
            self._live_feed = feed
            self._live_waiting = frozenset()
            self._live_reading = frozenset()
            self._live_asked = frozenset()
            self._live_opening = False
            self._live_set_dir("")
        if self.LIVE_KIND not in feed.open_kinds():
            return
        if not self._live_dir():
            self._live_open()
            return
        if self._live_early:
            self._live_early = False
            self._live_again(reload=True)
            return
        if feed.restored != self._live_restored:
            self._live_restored = feed.restored
            self._live_again(reload=True)
        rows = {r.rel: r for r in feed.rows(self.LIVE_KIND)}
        fresh = set(fresh)                      # read in the list's order, not the set's
        landed = [r for r in rows if r in fresh and r in self._live_waiting]
        self._live_waiting = set(self._live_waiting) - set(landed)
        self._live_reading = self._live_reading | set(landed)
        if landed:
            threading.Thread(target=self._live_read, args=(feed, landed),
                             daemon=True, name="live-extract").start()
        gone = {r for r in self._live_waiting if r not in rows}
        new = {r for r in self._live_rels(feed)
               if r not in self._live_asked and not self._live_has(r)}
        if gone:
            self._live_waiting -= gone
            self._live_lost(gone)
            self._live_count()
        if gone or new:
            self._live_look_soon(new, RESCAN_MS if self._live_waiting else 1)

    def _live_look_soon(self, new, ms=RESCAN_MS):
        """Look at the folder again for *new* files (or some that went)."""
        self._live_asked = self._live_asked | new
        if self._live_job is None:
            self._live_job = self.ctx.loop.after(ms, self._live_look)

    def _live_read(self, feed, rels):
        """(A worker.)  What the landed files say of themselves, handed on a
        few times a second: hundreds of clips can land at once."""
        out, sent = [], time.monotonic()
        for rel in rels:
            if out and time.monotonic() - sent > READ_S:
                self.ctx.loop.post(self._live_landed, feed, out)
                out, sent = [], time.monotonic()
            path = os.path.join(feed.folder, *rel.split("/"))
            try:
                out.append((rel, os.path.getsize(path), self._live_info(path)))
            except Exception:                       # noqa: BLE001
                out.append((rel, 0, None))
        self.ctx.loop.post(self._live_landed, feed, out)

    def _live_landed(self, feed, read):
        if feed is not self._live_feed:
            return
        self._live_reading = self._live_reading - {r[0] for r in read}
        for rel, size, info in read:
            if self._is_waiting(rel):
                continue
            side = None
            if self._live_play and self._live_play[0] == rel:
                side, self._live_play = self._live_play[1], None
            self._live_fill(rel, size, info, side)
        self._live_count()

    def _live_count(self, over=False):
        """Say how many of the run's files have landed and show their details
        (PAD-2346), or nothing once it is over."""
        if not self.LIVE_COUNTS:
            return
        text = ""
        if self._live_on() and not over:
            landed, total = self._live_feed.counts(self.LIVE_KIND)
            if total:
                text = "%d of %d extracted" % (
                    max(0, landed - len(self._live_reading)), total)
        if (self.get("arrived") or "") != text:
            self.set(arrived=text)

    def _live_look(self):
        self._live_job = None
        if self._live_quiet_id is not None:     # the last look is still busy
            self._live_job = self.ctx.loop.after(RESCAN_MS, self._live_look)
        elif self._live_on() and self._live_dir():
            self._live_again()

    def _live_again(self, reload=False):
        self._live_reload = self._live_reload or reload
        self._live_quiet = True
        self._live_scan()

    def _live_open(self):
        if (not self._live_opening
                and self.window.current_tab_key() == self.key):
            self._live_opening = True
            self._live_scan()

    def _live_forget(self):
        self._live_opening = False
        self._live_feed = None
        self._live_count()
        self._live_waiting = self._live_reading = frozenset()
        self._live_play = None
        self._live_set_dir("")

    def _live_lost(self, gone):
        """Planned files the run could not make: their rows go, and a
        replacement picked for one is said out loud."""
        if self._live_play and self._live_play[0] in gone:
            self._live_play = None
        for rel in sorted(gone):
            if self._live_pick(rel):
                self.log('"%s" could not be extracted, so the replacement '
                         "picked for it was left out." % rel, "warning")

    # -- each tab's own ---------------------------------------------------------
    def _live_path(self):
        """The project folder the tab works on now."""
        raise NotImplementedError

    def _live_dir(self):
        """The folder the list was read from, "" for none."""
        return self._scan_dir

    def _live_set_dir(self, value):
        self._scan_dir = value

    def _live_scan(self):
        self._scan_async()

    def _live_has(self, rel):
        return rel in self._by_rel

    def _live_pick(self, rel):
        return None

    def _live_slot(self, row):
        """A slot for a planned :class:`...core.extract_feed.FeedRow`."""
        raise NotImplementedError

    def _live_filled(self, slot):
        """A planned *slot* whose file came while the scan ran: its details
        are still to be read off it."""
        slot.planned = False
        slot.info = None
        try:
            slot.size = os.path.getsize(slot.abs_path)
        except OSError:
            pass

    def _live_info(self, path):
        """(A worker.)  The details a row shows, read off the file."""
        return None

    def _live_fill(self, rel, size, info, side):
        """Put a landed file's details in its row; play *side* when given."""
