"""PAD-2605: "Test this card", a quick check of a card before it is flashed.  It ERASES the card.

Does the card hold the size it claims, and does it write at a fair speed?  Counterfeit cards claim more than they have:
past their real size they wrap round onto the start, or drop what is written.  Writing every byte would answer it, but
takes as long as the flash it is meant to save, so:

* every 512-byte sector written carries this run's random salt and its own place on the card, so whatever comes back
  says where it was meant to go;
* a MARK (64 KiB) is written every *step* across the claimed size, and one at its very end;
* then one SOLID run is written from the start, at least a step long, and timed.  It goes LAST on purpose: on a card
  that wraps at M, whatever M is, the first mark past M lands inside the first step and the run writes over it.  Evenly
  spaced marks alone would miss an M that is not a multiple of the step.  It also pushes the marks out of any small
  memory in the card or its reader;
* everything is read back on a fresh handle.

A flash still reads back every byte it writes; this never claims to have checked each one."""

import os
import struct
import sys
import time

from . import rawdevice as rd
from .rawdevice import FlashCancelled, FlashError, format_size

SECTOR = 512
MARK = 64 << 10
CHUNK = 4 << 20
SOLID = 512 << 20
#: a flush every so often, so the progress of a buffered write (Linux) is the card's and not the memory's
_DRAIN = 64 << 20
#: the solid run stops here on a crawling card, once it has covered a step: its speed is known by then
_ENOUGH_S = 60.0
#: what a mark counts for in the progress bar: far more than its 64 KiB, for a cheap card takes them one at a time
_MARK_WEIGHT = 1 << 20
#: how many marks in a row may fail before the rest are taken as failed too (each can take half a minute)
_GIVE_UP = 3
_STAMP = 24                 # salt (16) + place (8)


class _Pattern:
    """The bytes this run writes at any place on the card."""

    def __init__(self):
        self.salt = os.urandom(16)
        body = bytearray(os.urandom(CHUNK))
        for i, b in enumerate(self.salt):
            body[i::SECTOR] = bytes([b]) * (CHUNK // SECTOR)
        self._body = bytes(body) * 2

    def at(self, pos, length):
        at = pos % CHUNK            # by its place, so a mark inside the solid run holds the run's own bytes
        buf = bytearray(self._body[at:at + length])
        n = length // SECTOR
        places = struct.pack("<%dQ" % n, *range(pos, pos + length, SECTOR))
        for i in range(8):
            buf[16 + i::SECTOR] = places[i::8]
        return bytes(buf)

    def place_of(self, sector):
        """Where this run wrote *sector*, or None when it did not."""
        if len(sector) < _STAMP or sector[:16] != self.salt:
            return None
        return struct.unpack("<Q", sector[16:_STAMP])[0]


class _Findings:
    def __init__(self):
        self.shifts = set()         # claimed place minus the place found there, for sectors of this run
        self.lost = False           # something came back that this run did not write
        self.found_at = {}          # a bad mark's place -> the place its first bad sector carries, or None

    def look(self, pattern, pos, want, got, mark=False):
        """True when *got* is what was written at *pos*."""
        if got == want:
            return True
        for i in range(0, len(want), SECTOR):
            have = got[i:i + SECTOR]
            if have == want[i:i + SECTOR]:
                continue
            place = pattern.place_of(have)
            if place is None or place == pos + i:
                self.lost, place = True, None
            else:
                self.shifts.add(abs(place - (pos + i)))
            if mark:
                self.found_at.setdefault(pos, None if place is None else place - i)
        return False

    def fail(self, pos, mark=False):
        self.lost = True
        if mark:
            self.found_at.setdefault(pos, None)


def _plan(size, solid):
    """``(places of the marks, length of the step, longest solid run)``."""
    sec = 4096
    step = max(1 << 20, min(solid, size // 256) >> 20 << 20)
    last = (size - MARK) // sec * sec
    marks = list(range(0, last, step)) + [last]
    return marks, step, min(solid, size // sec * sec)


def _verdict(size, marks, step, solid_end, solid_ok, bad, found):
    """``(verdict, real size or None)`` from what came back; "good" is only about the size and the data."""
    if solid_ok and not bad:
        return "good", None
    if found.shifts and not found.lost:
        real = min(found.shifts)
        past = next((m for m in marks if m >= real), None)
        # a card that wraps says so the same way everywhere, and its first mark past the end holds the start
        if (real < size and all(s % real == 0 for s in found.shifts)
                and (real < solid_end or found.found_at.get(past) == past - real)):
            return "fake", real
    if solid_ok and bad:
        first = marks.index(min(bad))
        if set(marks[first:]) == set(bad) and first and size - marks[first - 1] > 2 * step:
            return "fake", (marks[first - 1] + marks[first]) // 2
    return "bad", None


def _detail(e):
    return rd._card_error_detail(e)


def _still_there(device_path):
    """Whether the card answers at all: one pulled out mid-test is not a bad card."""
    try:
        with rd.RawDeviceFile(device_path) as dev:
            return len(dev._aligned_read(0, 4096)) == 4096
    except OSError:
        return False


def _gone(e):
    return FlashError("The card stopped answering, so the test could not finish (%s). Check that it is still in the "
                      "reader, then test it again. What was on it may be erased." % _detail(e))


def _forget_cached(dev):
    """Linux keeps what it wrote in memory; read the card, not that."""
    if sys.platform.startswith("linux"):
        try:
            os.posix_fadvise(dev.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except (OSError, AttributeError):
            pass


def _blank(device_path, size):
    """The start and the end of the card to zeros, best effort: it then reads as blank, not as a broken old card."""
    n = min(1 << 20, size // 4096 * 4096)
    done = False
    try:
        with rd.RawDeviceFile(device_path, writable=True, flash=True) as dev:
            dev._write_aligned(0, bytes(n))
            dev.flush()
            done = True
            dev._write_aligned((size - n) // 4096 * 4096, bytes(n))     # a card that lies about its end may refuse
            dev.flush()
    except OSError:
        pass
    return done


def test_card(device_path, *, log=None, progress=None, cancel=None, solid=SOLID, clock=time.monotonic):
    """Test the card at *device_path*, ERASING it.

    Returns ``{"verdict", "claimed", "real", "write_mb_s", "read_mb_s", "blank"}``: the verdict is "good", "slow", "fake" (holds
    less than it claims, about *real* bytes) or "bad" (does not keep what is written).  :class:`FlashError` when it
    could not be tested, :class:`FlashCancelled` when stopped.  The card is left blank and in its reader."""
    refused = rd.system_disk_refusal(device_path)
    if refused:
        raise FlashError(refused)
    size = rd.device_size(device_path)
    if not size:
        raise FlashError("The card's size could not be read, so it was not tested. Check that it is in the reader.")
    if size < 4 * MARK:
        raise FlashError("This card says it holds only %s, so it was not tested." % format_size(size))
    if log is not None:
        log("Testing %s (%s). This erases it." % (device_path, format_size(size)), "info")
    run = None
    try:
        with rd._disk_offline_for_write(device_path, log), rd._locked_volumes(device_path, log):
            run, blank = _Run(device_path, size, solid, progress, cancel, clock), False
            try:
                result = run.test()
            finally:
                if run.touched:
                    blank = _blank(device_path, size)
            result["blank"] = blank
    except PermissionError as e:
        raise FlashError(str(e)) from e
    except OSError as e:
        if run is not None and run.touched:
            raise _gone(e) from e
        raise FlashError("The card could not be opened for the test (%s)." % _detail(e)) from e
    if log is not None:
        log(result_text(result), "success" if result["verdict"] == "good" else
            "warning" if result["verdict"] == "slow" else "error")
    return result


test_card.__test__ = False          # its name starts with "test": pytest must not collect it


class _Run:
    def __init__(self, device_path, size, solid, progress, cancel, clock):
        self.path, self.size, self.clock = device_path, size, clock
        self.marks, self.step, self.solid = _plan(size, solid)
        self.pattern, self.found = _Pattern(), _Findings()
        self.bad = []
        self.touched = False
        self._progress, self._cancel = progress, cancel
        self._done = 0
        self.failed_write = False
        self._total = 2 * (len(self.marks) * _MARK_WEIGHT + self.solid)

    def _tick(self, n, text):
        self._done += n
        if self._progress is not None:
            self._progress(min(self._done, self._total), self._total, text)

    def _check_cancel(self):
        if self._cancel is not None and self._cancel():
            raise FlashCancelled("The test was stopped. What was on the card is gone." if self.touched else
                                 "The test was stopped before anything was written.")

    def test(self):
        with rd.RawDeviceFile(self.path, writable=True, flash=True) as dev:
            self._check_cancel()
            # what the next flash would skip as "already on this card" is about to go (PAD-1584, PAD-2457)
            record = rd.CardRecord.for_card(dev)
            if record is not None:
                record.forget()
            self._write_marks(dev)
            solid_end, write_rate = self._write_solid(dev)
        with rd.RawDeviceFile(self.path) as dev:
            _forget_cached(dev)
            self._read_marks(dev)
            solid_ok, read_rate = self._read_solid(dev, solid_end)
        if (self.bad or not solid_ok) and not _still_there(self.path):
            raise _gone(OSError("it no longer reads"))
        verdict, real = _verdict(self.size, self.marks, self.step, solid_end, solid_ok, self.bad, self.found)
        if verdict == "good" and write_rate and write_rate < rd.SLOW_CARD_MB_S * 1e6:
            verdict = "slow"
        return {"verdict": verdict, "claimed": self.size, "real": real,
                "write_mb_s": write_rate / 1e6 if write_rate else None,
                "read_mb_s": read_rate / 1e6 if read_rate else None}

    # ---- writing -------------------------------------------------------
    def _write_marks(self, dev):
        failed = 0
        for i, pos in enumerate(self.marks):
            self._check_cancel()
            if failed < _GIVE_UP:
                try:
                    if not i:
                        self.touched = True
                        rd._unmark_card(dev)
                    dev._write_aligned(pos, self.pattern.at(pos, MARK))
                    failed = 0
                except OSError as e:
                    if not i:
                        self.touched = False
                        raise FlashError(
                            "Nothing could be written to this card (%s). If it has a lock switch, slide it off Lock. "
                            "Otherwise try another card reader." % _detail(e)) from e
                    failed += 1
            self._tick(_MARK_WEIGHT, "Checking the size")
        dev.flush()

    def _write_solid(self, dev):
        # past the first step, and the mark at its end
        need = min(self.solid, self.step + CHUNK)
        t0, pos, dirty = self.clock(), 0, 0
        while pos < self.solid:
            self._check_cancel()
            n = min(CHUNK, self.solid - pos)
            try:
                dev._write_aligned(pos, self.pattern.at(pos, n))
            except OSError as e:
                if not _still_there(self.path):
                    raise _gone(e) from e
                self.found.fail(pos)
                self.failed_write = True
                break
            pos, dirty = pos + n, dirty + n
            if dirty >= _DRAIN:
                dev.flush()
                dirty = 0
            spent = self.clock() - t0
            self._tick(n, "Writing" + (" - %s" % speed_text(pos / spent / 1e6) if spent > 0.5 else ""))
            if pos >= need and spent > _ENOUGH_S:
                break
        dev.flush()
        spent = self.clock() - t0
        if pos < self.solid:                        # cut short: the read back is shorter by as much
            self._total -= 2 * (self.solid - pos)
        return pos, (pos / spent if spent > 0 and pos else None)

    # ---- reading back --------------------------------------------------
    def _read_marks(self, dev):
        failed = 0
        for pos in self.marks:
            self._check_cancel()
            if failed < _GIVE_UP:
                try:
                    got = dev._aligned_read(pos, MARK)
                    failed = 0
                    if not self.found.look(self.pattern, pos, self.pattern.at(pos, MARK), got, mark=True):
                        self.bad.append(pos)
                except OSError:
                    failed += 1
                    self.found.fail(pos, mark=True)
                    self.bad.append(pos)
            else:
                self.found.fail(pos, mark=True)
                self.bad.append(pos)
            self._tick(_MARK_WEIGHT, "Checking the size")

    def _read_solid(self, dev, end):
        ok, spent, read = not self.failed_write, 0.0, 0
        for pos in range(0, end, CHUNK):
            self._check_cancel()
            n = min(CHUNK, end - pos)
            t0 = self.clock()
            try:
                got = dev._aligned_read(pos, n)
            except OSError:
                self.found.fail(pos)
                return False, None
            spent += self.clock() - t0
            read += n
            if not self.found.look(self.pattern, pos, self.pattern.at(pos, n), got):
                ok = False
            self._tick(n, "Reading it back")
        return ok, (read / spent if spent > 0 else None)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def size_text(n):
    """A card's size the way it is printed on cards: "31.9 GB", "128 GB"."""
    if n < 10 ** 9:
        return format_size(n)
    gb = n / 1e9
    return "%.0f GB" % gb if gb >= 99.95 else "%.1f GB" % gb


def speed_text(mb_s):
    return "%.0f MB/s" % mb_s if mb_s >= 10 else "%.1f MB/s" % mb_s


def result_text(result, noun="card"):
    """What the test found, for the person holding the card.  *noun* is what the dialog calls it."""
    v = result["verdict"]
    if v == "fake":
        return "Don't use this %s. It says it holds %s but really holds about %s." % (
            noun, size_text(result["claimed"]), size_text(result["real"]))
    if v == "bad":
        return "Don't use this %s. It did not keep what was written to it." % noun
    speed = speed_text(result["write_mb_s"] or 0)
    if v == "slow":
        return ("This %s holds %s, as it says, but it is slow: it writes at %s. It works, but a flash takes a long "
                "time. A slow card reader can cause this too." % (noun, size_text(result["claimed"]), speed))
    if not result["write_mb_s"]:
        return "This %s is good. It holds %s, as it says." % (noun, size_text(result["claimed"]))
    return "This %s is good. It holds %s, as it says, and writes at %s." % (
        noun, size_text(result["claimed"]), speed)
