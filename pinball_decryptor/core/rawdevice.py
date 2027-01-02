r"""Sector-aligned raw-device I/O and whole-image flashing (manufacturer-agnostic).

Two consumers share this, which is why it lives in ``core`` rather than under a
plugin (a plugin importing another plugin's package — e.g. ``stern`` — would drag
in that plugin's heavy engine deps):
  * Stern Spike 2's Direct-SD path points the pure-Python ext4 reader /
    size-neutral patcher at the **physical card** instead of a card *image*.
  * Any plugin with ``capabilities.flash_image`` (Stern, CGC) raw-copies a
    pre-built ``.img``/``.raw`` onto a card via :func:`flash_image_to_device`.

The file-based Extract/Write open the card *image* with ``open(path, "rb")``;
Direct-SD instead points the same pure-Python ext4 reader / size-neutral patcher
at the **physical card** (``\\.\PHYSICALDRIVEn`` on Windows, ``/dev/sdX`` on
Linux/macOS).  Block devices require every read/write to be aligned to the
device's logical sector size, so a plain ``open()`` (which issues arbitrary
offsets/lengths) fails.  :class:`RawDeviceFile` presents the usual
byte-addressable ``seek``/``read``/``write`` interface that ``Ext4Reader`` and
``engine`` expect, doing sector-aligned reads — and read-modify-write for
unaligned writes — underneath.

Why this works for size-neutral writes without taking the disk offline: every
byte we patch lives in the **ext4** data partition, which Windows has no
filesystem driver for, so it is not a mounted volume.  Windows blocks raw writes
only to sectors that belong to a *mounted* volume; the (FAT) boot partition we
never touch.  So an Administrator handle can patch the ext sectors in place.

Reading a physical drive always needs Administrator (Windows) / root (POSIX);
the GUI gates the Direct-SD buttons on that before these are reached.
"""

import contextlib
import hashlib
import os
import re
import shutil
import struct
import subprocess
import queue
import sys
import threading
import time

from . import card_mark, ext4_used
from .card_map import THERE, CardMap

# Open block devices in binary mode; O_BINARY only exists on Windows.
_O_BINARY = getattr(os, "O_BINARY", 0)
# Cap each underlying device read/write at 8 MB (a sector multiple) so a single
# os.read/os.write stays well within driver limits while still streaming fast.
_IO_CHUNK = 8 << 20
# Bulk-flash read buffer (a sector multiple).  16 MB keeps the syscall count low
# on multi-GB card images without holding much memory.
_FLASH_CHUNK = 16 << 20
# Linux writes to /dev/sdX land in the page cache, which soaks up gigabytes
# before the card has seen them: the flash percentage raced ahead (10% in the
# first seconds) and then sat at 100% for minutes while the final fsync
# drained it (PAD-302).  Flushing every this-many bytes keeps the cache - and
# so the progress error - to a couple of seconds of card writing.
_FLASH_DRAIN = 64 << 20
# Chunks read ahead on a thread of their own while the current one is written
# or compared (PAD-1577): the image's disk (often D:, a spinning disk) and the
# card work at the same time instead of in turn.  0 reads in line, as before.
_READ_AHEAD = 2


class _ReadAhead:
    """``(pos, buf)`` for every chunk of *spans* ``[(offset, length)]``, in
    order, read by ``read(pos, n)`` on a background thread up to *depth*
    chunks ahead of the loop taking them (PAD-1577).

    A read that comes back empty is handed on as ``(pos, b"")`` and ends its
    span (the next span is still read).  An exception the read raises is
    raised in the taking thread, where the read would have raised it.  Use it
    as a context manager: leaving the ``with`` early (a cancel, a mismatch,
    an error) stops the thread and waits for it, so the file or card it reads
    is never closed under a read still running."""

    _END = object()

    def __init__(self, spans, read, step, depth=None):
        self._spans = list(spans)
        self._read = read
        self._step = step
        self._depth = _READ_AHEAD if depth is None else depth
        self._stop = threading.Event()
        self._thread = None
        self._q = None

    def _chunks(self):
        for start, length in self._spans:
            pos, end = start, start + length
            while pos < end:
                buf = self._read(pos, min(self._step, end - pos))
                yield pos, buf
                if not buf:
                    break
                pos += len(buf)

    def _put(self, item):
        while not self._stop.is_set():
            try:
                self._q.put(item, timeout=0.1)
                return True
            except queue.Full:
                pass
        return False

    def _run(self):
        try:
            for item in self._chunks():
                if self._stop.is_set() or not self._put(item):
                    return
        except BaseException as e:          # handed to the taking thread
            self._put((self._END, e))
            return
        self._put((self._END, None))

    def __enter__(self):
        if self._depth > 0:
            self._q = queue.Queue(maxsize=self._depth)
            self._thread = threading.Thread(
                target=self._run, name="pad-read-ahead", daemon=True)
            self._thread.start()
        return self

    def __iter__(self):
        if self._thread is None:
            yield from self._chunks()
            return
        while True:
            item = self._q.get()
            if item[0] is self._END:
                if item[1] is not None:
                    raise item[1]
                return
            yield item

    def __exit__(self, *_exc):
        if self._thread is not None:
            self._stop.set()
            self._thread.join()
            self._thread = None


def _file_reader(f, overlay=None, marks=()):
    """``read(pos, n)`` on file object *f* for :class:`_ReadAhead`, with
    *overlay* (:func:`_apply_overlay`) put in place and any *marks*
    (:func:`card_mark.find`) of a card it was copied from zeroed."""
    def read(pos, n):
        f.seek(pos)
        buf = f.read(n)
        if marks and buf:
            buf = card_mark.blank(buf, pos, marks)
        if overlay is not None and buf:
            buf = _apply_overlay(buf, pos, overlay)
        return buf
    return read


def _chunk_digest(buf):
    """What a chunk written to the card is remembered by (PAD-1583): the
    verify compares the card's read-back against it instead of reading the
    image a second time."""
    return hashlib.sha256(buf).digest()


def _hashing_reader(read, hashes):
    """*read* ``(pos, n)`` that also files each chunk's
    :func:`_chunk_digest` in *hashes* under its offset.  It runs on the
    read-ahead thread (PAD-1583), so the hash is taken while the card is
    busy with the chunk before, and costs the write nothing."""
    def hashed(pos, n):
        buf = read(pos, n)
        if buf:
            hashes[pos] = _chunk_digest(buf)
        return buf
    return hashed


def _unchanged_note(n):
    """The progress line's word on what a write left alone (PAD-1584)."""
    return (" (%s already on the card)" % format_size(n)) if n else ""


def _first_difference(got, exp):
    """Index of the first byte where *got* and *exp* differ (the shorter
    one's length when one is a prefix of the other)."""
    n = min(len(got), len(exp))
    return next((i for i in range(n) if got[i] != exp[i]), n)


# ---- what was last written to a card (PAD-1584) ---------------------------
#
# A write keeps every chunk's hash (PAD-1583); after a write that finished,
# they are remembered here, against the card.  The next write onto that card
# then knows which chunks the new image has changed.  Those are written
# straight away.  Every other chunk is READ OFF THE CARD and compared byte
# for byte with the image, and only a chunk that is the same on the card is
# left alone.  So the record only says where to look: what is skipped is
# what the card was seen to hold, never what the record says it holds, and a
# stale or wrong record costs time, never a wrong card.
#
# PAD-2457 goes one step further for a card that can prove nothing touched it
# since: a chunk in a partition :mod:`card_mark` vouches for, that was read
# back or compared last time, is left alone WITHOUT being read, and the verify
# reads back only what this write wrote.  "Check the whole card" (*full_check*)
# trusts nothing: every kept chunk is compared, and the whole card read back.

#: Cards remembered (the newest first).  A record is a few dozen KB.
_RECORD_KEEP = 12


def write_every_chunk():
    """True when ``PAD_WRITE_EVERY_CHUNK=1``: every chunk of a write goes onto
    the card, even one the card already holds (PAD-1584), as before."""
    return os.environ.get("PAD_WRITE_EVERY_CHUNK", "").strip() not in (
        "", "0")


def _card_record_path():
    """The file the cards' records are kept in: ``PAD_CARD_RECORD`` if set,
    else machine-local app data (the cards are in this PC's reader)."""
    p = os.environ.get("PAD_CARD_RECORD", "").strip()
    if p:
        return p
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser(
            "~/.local/state")
    return os.path.join(base, "pinball_decryptor", "card_writes.json")


def _load_card_records():
    import json
    try:
        with open(_card_record_path(), "r", encoding="utf-8") as f:
            recs = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for r in recs if isinstance(recs, list) else []:
        try:
            chunks = [(int(p), int(n), bytes.fromhex(d))
                      for p, n, d in r["chunks"]]
        except (KeyError, TypeError, ValueError):
            continue
        if not chunks:
            continue
        rec = {"size": r.get("size"), "chunks": sorted(chunks)}
        try:
            if r.get("mark"):               # PAD-2457; older records have none
                rec.update(
                    mark=bytes.fromhex(r["mark"]), at=int(r["at"]),
                    layout=[[int(v) for v in p] for p in r["layout"]],
                    witness={int(k): str(v) for k, v in r["witness"].items()},
                    unsure={(int(p), int(n)) for p, n in r["unsure"]},
                    checked=r.get("checked"))
        except (AttributeError, KeyError, TypeError, ValueError):
            rec = {"size": rec["size"], "chunks": rec["chunks"]}
        out.append(rec)
    return out


def _save_card_records(recs):
    import json
    path = _card_record_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([_record_json(r) for r in recs[:_RECORD_KEEP]], f)
        os.replace(tmp, path)
    except OSError:
        pass                    # only a hint: a write never fails over it


def _record_json(r):
    out = {"size": r["size"],
           "chunks": [[p, n, d.hex()] for p, n, d in r["chunks"]]}
    if r.get("mark"):
        out.update(mark=r["mark"].hex(), at=r["at"], layout=r["layout"],
                   witness={str(k): v for k, v in r["witness"].items()},
                   unsure=sorted(r["unsure"]), checked=r["checked"])
    return out


def _record_key(rec):
    """What a record is told apart by: the mark on its card (PAD-2457), or
    the card's size and its first chunk when it has none."""
    return rec.get("mark") or (rec["size"], rec["chunks"][0])


class CardRecord:
    """The chunks last written to the card in a reader (PAD-1584):
    ``{(offset, length): digest}``.  :meth:`for_card` finds it by reading
    the card's first recorded chunk and checking its hash, so a card that
    was rewritten elsewhere, or another card of the same size, is not taken
    for it.

    A card found by the mark on it (:mod:`card_mark`, PAD-2457) also has
    :attr:`safe` ``[(start, end)]``, the parts nothing has written to since;
    :meth:`trusts` says which chunks need no look at all."""

    def __init__(self, rec, safe=()):
        self._rec = rec
        self.chunks = {(p, n): d for p, n, d in rec["chunks"]}
        self.safe = list(safe)
        self.checked = rec.get("checked")

    @classmethod
    def for_card(cls, dev):
        """The record of the card open in *dev*, or None."""
        size = dev.size
        read = {}
        try:
            marks = card_mark.find(dev._aligned_read)
        except OSError:
            marks = []
        recs = _load_card_records()
        for rec in recs:
            if (rec["size"] == size and rec.get("mark")
                    and marks == [(rec["at"], rec["mark"])]):
                return cls(rec, cls._safe(dev, rec))
        for rec in recs:
            if rec["size"] != size:
                continue
            pos, length, digest = rec["chunks"][0]
            if (pos, length) not in read:
                try:
                    buf = dev._aligned_read(pos, length)
                except OSError:
                    buf = b""
                buf = card_mark.blank(buf, pos, marks)
                read[pos, length] = (_chunk_digest(buf)
                                     if len(buf) == length else None)
            if read[pos, length] == digest:
                return cls(rec)
        return None

    @staticmethod
    def _safe(dev, rec):
        """The parts of the marked card in *dev* nothing has written to since
        *rec*: each partition whose witness still matches, less its head."""
        try:
            parts = card_mark.layout(dev._aligned_read)
            if parts != rec["layout"]:
                return []
            now = card_mark.witnesses(dev._aligned_read, parts)
        except (OSError, struct.error):
            return []
        return [(off + card_mark.HEAD, off + length)
                for _t, off, length in parts
                if off in now and now[off] == rec["witness"].get(off)]

    def _vouched(self, pos, length):
        return ((pos, length) not in self._rec.get("unsure", ())
                and any(lo <= pos and pos + length <= hi
                        for lo, hi in self.safe))

    def trusts(self, pos, length, digest):
        """True when the card holds this chunk and need not be read to know
        it (PAD-2457): it was checked, and nothing wrote there since."""
        return (bool(self.safe) and digest is not None
                and self.chunks.get((pos, length)) == digest
                and self._vouched(pos, length))

    def says_changed(self, pos, length, digest):
        """True when the record has a different hash for this chunk: the
        card held other bytes there, so it is written without a look."""
        was = self.chunks.get((pos, length))
        return was is not None and was != digest

    @staticmethod
    def remember(size, digests, old=None, written=None, seal=None,
                 unsure=(), checked=None):
        """Remember *digests* ``[(offset, length, digest)]`` as what the card
        of *size* holds now, in place of the record *old* it had.  With
        *written* ``[(offset, length)]`` (a menu-only write) *digests* are
        only those ranges: the rest of *old* is kept, less its chunks they
        overlap.

        *seal* is what :func:`_seal_card` puts on the card with it: its mark,
        and the layout and witnesses the next write goes by.  *unsure* are the
        chunks ``(offset, length)`` nobody read back, and *checked* the day
        the whole card was last read."""
        chunks = list(digests)
        unsure = set(unsure)
        if written is not None:
            if old is None:
                return
            def hit(p, n):
                return any(p < o + w and o < p + n for o, w in written)
            kept = [(p, n, d) for (p, n), d in old.chunks.items()
                    if not hit(p, n)]
            chunks += kept
            unsure.update((p, n) for p, n, _d in kept
                          if not old._vouched(p, n))
        if not chunks:
            return
        rec = {"size": size, "chunks": sorted(chunks)}
        if seal is not None:
            rec.update(seal, unsure=unsure, checked=checked)
        drop = {_record_key(rec)}
        if old is not None:
            drop.add(_record_key(old._rec))
        _save_card_records([rec] + [r for r in _load_card_records()
                                    if _record_key(r) not in drop])

    def forget(self):
        """Drop this record (a write onto the card did not finish)."""
        key = _record_key(self._rec)
        recs = _load_card_records()
        keep = [r for r in recs if _record_key(r) != key]
        if len(keep) != len(recs):
            _save_card_records(keep)


def _held_by_card(dev, pos, buf, digest, record):
    """True when the card already holds *buf* at *pos* (PAD-1584): never for
    a chunk *record* says changed (it is written without a look), else the
    card's own bytes there are read and compared.  A chunk that is not whole
    sectors, or that the card fails to read, is written."""
    if record is None or len(buf) % dev.sector:
        return False
    if record.says_changed(pos, len(buf), digest):
        return False
    try:
        return dev._aligned_read(pos, len(buf)) == buf
    except OSError:
        return False


def _merged(spans):
    out = []
    for off, length in sorted(spans):
        if out and off <= out[-1][0] + out[-1][1]:
            out[-1][1] = max(out[-1][1], off + length - out[-1][0])
        else:
            out.append([off, length])
    return [tuple(s) for s in out]


def _unmark_card(dev):
    """Take this app's mark off the card open in *dev* before anything is
    written to it (PAD-2457): a write that is killed halfway leaves a card
    that is not trusted, only compared."""
    marks = card_mark.find(dev._aligned_read)
    for pos, mark in marks:
        dev._put(pos, bytes(len(mark)))
    if marks:
        dev.flush()


def _seal_card(dev, digests, old=None, written=None, unsure=(), checked=None):
    """Remember what the card open in *dev* holds now
    (:meth:`CardRecord.remember`) and, last of all, mark it (PAD-2457).  A
    card there is no room to mark, or that fails to read here, is remembered
    without: its next write compares every chunk."""
    seal = None
    try:
        at = card_mark.place(dev._aligned_read)
        if at is not None:
            layout = card_mark.layout(dev._aligned_read)
            seal = {"mark": card_mark.new_mark(), "at": at, "layout": layout,
                    "witness": card_mark.witnesses(dev._aligned_read, layout)}
    except (OSError, struct.error):
        seal = None
    CardRecord.remember(dev.size, digests, old=old, written=written,
                        seal=seal, unsure=unsure, checked=checked)
    if seal is not None:
        with contextlib.suppress(OSError):
            dev._put(seal["at"], seal["mark"])
            dev.flush()


def _remember_written(device_path, size, digests, fresh, *, old, verify,
                      trusted=0, written=None):
    """:func:`_seal_card` after a flash whose chunks *digests* are on the
    card.  *fresh* are the ones it wrote, read back only with *verify*;
    *trusted* is how many bytes were left without a look."""
    unsure = () if verify else {(p, n) for p, n, _d in fresh}
    # the day every byte was read: today, unless something was not
    whole = not trusted and not unsure and written is None
    checked = (time.strftime("%Y-%m-%d") if whole else
               old.checked if old is not None else None)
    try:
        with RawDeviceFile(device_path, writable=True, flash=True) as dev:
            _seal_card(dev, digests, old=old, written=written, unsure=unsure,
                       checked=checked)
    except OSError:                 # remembered without a mark
        CardRecord.remember(size, digests, old=old, written=written)


def _quick_note(record):
    """What the log says when a card written before is written again."""
    if record.safe:
        return ("This card was written by this app before: only what changed "
                "is written and read back.")
    return ("This card was written from an image before: the parts it already "
            "holds are checked on the card and left as they are.")


def _checked_note(record, fresh, trusted):
    """The log line after a verify that did not read the whole card."""
    day = record.checked if record is not None else None
    return ("Card checked: the %s just written matches the image. %s was not "
            "read again, because nothing has changed it since %s. To read all "
            "of it, tick 'Check the whole card' next time."
            % (format_size(sum(n for _p, n, _d in fresh)),
               format_size(trusted),
               "the whole card was checked on %s" % day if day else
               "it was last checked"))


def _is_card(path):
    """Whether writes through *path* go to a card a record may be kept of."""
    return is_device_path(path)


class _OtherWrites:
    """Writes onto a card by anything but the flash (Direct SD, the Spike 3
    files a send puts in place), PAD-2457.  A marked card's mark comes off
    before the first one, and goes back on at the end with the chunks they
    touched forgotten: everything else on the card is still as it was."""

    _BLOCK = 1 << 20

    def __init__(self, dev):
        self.touched = set()
        self.record = (CardRecord.for_card(dev)
                       if card_mark.find(dev._aligned_read) else None)
        _unmark_card(dev)

    def note(self, start, length):
        self.touched.update(range(start // self._BLOCK,
                                  (start + length - 1) // self._BLOCK + 1))

    def finish(self, dev):
        if self.record is None or not self.record.safe:
            return
        with contextlib.suppress(OSError):
            dev.flush()
            _seal_card(dev, [], old=self.record, checked=self.record.checked,
                       written=_merged((b * self._BLOCK, self._BLOCK)
                                       for b in self.touched))


class FlashError(Exception):
    """A flash cannot proceed (e.g. the image is larger than the target card)."""


class FlashCancelled(Exception):
    """The user cancelled a flash mid-write (the card is now incomplete)."""


def is_device_path(path):
    r"""True if *path* names a raw physical device rather than a file.

    Windows: ``\\.\PHYSICALDRIVEn``.  POSIX: anything under ``/dev/``.
    """
    if not path:
        return False
    p = path.strip()
    if sys.platform == "win32":
        return p.upper().startswith("\\\\.\\PHYSICALDRIVE")
    return p.startswith("/dev/")


def _run_text(args, timeout=15):
    """stdout of *args*, or "" when it can't run (best-effort probes)."""
    try:
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(args, capture_output=True, text=True,
                           timeout=timeout, **kw)
        return r.stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _macos_whole_disk(name):
    """``disk3`` for ``/dev/rdisk3s2``, ``disk3s2`` or ``disk3``."""
    m = re.search(r"disk(\d+)", name or "")
    return "disk%s" % m.group(1) if m else ""


def _macos_system_disk_reason(info, root_info):
    """Why a macOS disk must not be flashed, from ``diskutil info`` of the
    disk (*info*) and of ``/`` (*root_info*), or None.  A pure function so it
    unit-tests on canned output."""
    fields = {}
    for line in (info or "").splitlines():
        k, sep, v = line.partition(":")
        if sep:
            fields[k.strip()] = v.strip()
    disk = _macos_whole_disk(fields.get("Device Identifier", ""))
    stores = set()
    for line in (root_info or "").splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() in ("APFS Physical Store", "Part of Whole"):
            stores.add(_macos_whole_disk(v.strip()))
    if disk and disk in stores:
        return "it holds this Mac's system"
    if (fields.get("Device Location", "").lower() == "internal"
            and fields.get("Removable Media", "").lower() == "fixed"
            and "secure digital" not in fields.get("Protocol", "").lower()):
        return "it is this Mac's own built-in disk"
    return None


def system_disk_refusal(device_path):
    """A plain sentence saying why *device_path* is the computer's own disk
    and must never be flashed, or None (PAD-1887: a Mac's own SSD was picked
    as the card and a flash was started on it).

    Best-effort: a probe that can't run says nothing, so it never blocks a
    real card.  macOS refuses the disk holding ``/`` and any fixed internal
    disk (the built-in SD slot is removable); Windows refuses a boot or
    system disk; Linux refuses the disk holding ``/``."""
    if not is_device_path(device_path):
        return None
    dev = device_path.strip()
    why = None
    try:
        if sys.platform == "darwin":
            why = _macos_system_disk_reason(
                _run_text(["diskutil", "info", _macos_whole_disk(dev)]),
                _run_text(["diskutil", "info", "/"]))
        elif sys.platform == "win32":
            m = re.search(r"PHYSICALDRIVE(\d+)$", dev.upper())
            if m:
                out = _run_text(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     "$d = Get-Disk -Number %s -ErrorAction Stop; "
                     "'{0} {1}' -f $d.IsBoot, $d.IsSystem" % m.group(1)])
                if "True" in out.split():
                    why = "it holds this PC's Windows"
        else:
            src = _run_text(["findmnt", "-no", "SOURCE", "/"]).strip()
            if src.startswith("/dev/"):
                parent = _run_text(["lsblk", "-no", "PKNAME", src]).strip()
                root = "/dev/" + parent if parent else src
                if root == dev or src == dev:
                    why = "it holds this computer's system"
    except Exception:                                   # noqa: BLE001
        why = None
    if not why:
        return None
    return ("%s is not an SD card: %s. Nothing was written. Put the SD card "
            "in, click Refresh and pick the card." % (dev, why))


# ---------------------------------------------------------------------------
# macOS raw-disk access.
#
# Three quirks make a /dev/diskN open that works fine on Windows/Linux fail on
# a Mac (flippermeister's flash-helper EPERM, the first real-hardware run of
# the elevated flash):
#   * Sonoma+ TCC blocks raw block-device opens with EPERM even as *root*
#     unless the responsible app is on the Full Disk Access list — the same
#     wall the JJP Direct-SSD debugfs path hit (see the FDA banner in
#     main_window).  Apple's blessed door is ``/usr/libexec/authopen``, which
#     performs the open itself and passes the fd back over a socket; root gets
#     its authorization silently (no extra dialog).  We try that before
#     surfacing the one-time FDA recipe as the error.
#   * The buffered ``/dev/diskN`` node writes an order of magnitude slower
#     than the raw ``/dev/rdiskN`` node, which is why every imaging tool uses
#     rdisk.  rdisk demands whole-sector aligned I/O — exactly what
#     :class:`RawDeviceFile` already guarantees — so device opens are
#     translated to the raw node here.
#   * macOS auto-mounts the card's FAT partition, and a mounted volume blocks
#     a write open with EBUSY; ``diskutil unmountDisk`` before the flash is
#     the standard fix (the macOS mirror of the Windows offline+lock dance in
#     :func:`_disk_offline_for_write`).
# ---------------------------------------------------------------------------


def _rdisk_path(path):
    """``/dev/diskN[sM]`` -> ``/dev/rdiskN[sM]`` (macOS raw node); anything
    else — including an already-raw ``/dev/rdiskN`` — is returned unchanged."""
    return re.sub(r"^/dev/disk", "/dev/rdisk", path or "")


def _fda_guidance(path):
    """Actionable message for a root EPERM on a macOS disk node (TCC denial)."""
    return (
        "macOS blocked raw access to %s (Operation not permitted). This is "
        "the Full Disk Access privacy protection, not a problem with the "
        "card or the app. One-time fix: open System Settings > Privacy & "
        "Security > Full Disk Access, click +, add Pinball Asset "
        "Decryptor.app, and toggle it ON. Then fully quit the app (Cmd+Q), "
        "reopen it, and flash again." % path)


def _mac_read_guidance(path):
    """What a read of the card says when macOS's password prompt for it was
    cancelled or could not be shown (PAD-2176)."""
    return ("macOS needs your password to read the card in %s. Pick the "
            "card again and enter your password when macOS asks." % path)


# ---------------------------------------------------------------------------
# PAD-2176: reading a card on a Mac without root.
#
# The app runs as the user, and /dev/rdiskN is root:operator 0640, so every
# read of a card in the reader (the Card details, naming the card when it is
# picked) failed with "[Errno 13] Permission denied".  Full Disk Access does
# not help: that is TCC, and this is plain Unix permissions.  authopen asks
# macOS for the right to open the node read-only - the system's own
# administrator password dialog - and hands the open fd back.  One prompt per
# card: the fd is kept and every later read-only open of the same node gets a
# dup of it, so naming the card, its details and the readers behind them do
# not ask again.  Only reads made inside :func:`card_read_may_ask` may show
# the prompt; any other open (a flash preflight, PAD-1887's disk checks)
# still fails plainly unless the card was already approved.
# ---------------------------------------------------------------------------

_mac_ask = threading.local()
_mac_read_fds = {}           # raw node -> the authopen fd kept for it
_mac_declined = {}           # raw node -> monotonic time the prompt failed
_mac_read_lock = threading.Lock()
#: A cancelled prompt is not shown again for this long, so the burst of reads
#: behind one pick of the card asks once, not once per read.
_MAC_DECLINE_HOLD_S = 30.0
#: authopen waits for the person to type a password, so give it time.
_MAC_PROMPT_WAIT_S = 300


@contextlib.contextmanager
def card_read_may_ask():
    """Reads of a card inside this block may show macOS's password prompt
    (PAD-2176).  Per thread; does nothing off a Mac."""
    prev = getattr(_mac_ask, "on", False)
    _mac_ask.on = True
    try:
        yield
    finally:
        _mac_ask.on = prev


def mac_card_read_declined(path):
    """Whether macOS's password prompt for reading *path* was just cancelled
    (or could not be shown)."""
    node = _rdisk_path(path)
    with _mac_read_lock:
        t = _mac_declined.get(node)
    return t is not None and time.monotonic() - t < _MAC_DECLINE_HOLD_S


def _fd_still_reads(fd):
    try:
        return bool(os.pread(fd, 4096, 0))
    except OSError:
        return False


def _mac_kept_read_fd(path):
    """A read-only fd for the card at *path*: a dup of the one kept from an
    earlier approval, or a new authopen one when this thread may ask.
    ``None`` when there is neither."""
    may_ask = getattr(_mac_ask, "on", False)
    with _mac_read_lock:
        kept = _mac_read_fds.get(path)
        if kept is not None:
            if _fd_still_reads(kept):
                return os.dup(kept)
            # the card was taken out (or swapped): its fd reads nothing now
            del _mac_read_fds[path]
            with contextlib.suppress(OSError):
                os.close(kept)
        if not may_ask:
            return None
        t = _mac_declined.get(path)
        if t is not None and time.monotonic() - t < _MAC_DECLINE_HOLD_S:
            return None
        fd = _authopen_fd(path, os.O_RDONLY, wait=_MAC_PROMPT_WAIT_S)
        if fd is None:
            _mac_declined[path] = time.monotonic()
            return None
        _mac_declined.pop(path, None)
        _mac_read_fds[path] = fd
        return os.dup(fd)


def _authopen_fd(path, flags, wait=30):
    """Open *path* via ``/usr/libexec/authopen`` and return the fd (macOS).

    authopen opens the device node itself (an Apple system binary the TCC
    layer trusts) and hands the open fd back over a Unix-socket pair via
    SCM_RIGHTS, sidestepping the Full-Disk-Access check that makes a plain
    ``open()`` fail with EPERM even as root on Sonoma+.  Callers are root
    (the elevated flash helper), so authopen's authorization is pre-granted
    and no password dialog appears.  Returns ``None`` on any failure —
    missing binary, denied authorization, protocol hiccup — and the caller
    falls back to its own error path.
    """
    import socket
    if not hasattr(socket, "recv_fds"):
        return None
    try:
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    except (OSError, AttributeError):
        return None
    proc = None
    try:
        proc = subprocess.Popen(
            ["/usr/libexec/authopen", "-stdoutpipe", "-o", str(int(flags)),
             path],
            stdout=theirs, stderr=subprocess.DEVNULL)
        theirs.close()
        ours.settimeout(wait)
        _msg, fds, _flags, _addr = socket.recv_fds(ours, 16, 1)
        proc.wait(timeout=wait)
        return fds[0] if fds else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.kill()
        with contextlib.suppress(OSError):
            ours.close()
        with contextlib.suppress(OSError):
            theirs.close()


# ---------------------------------------------------------------------------
# Low-level byte-stream backends.
#
# POSIX (and any *file* path on Windows) uses plain ``os`` fd I/O.  But writing
# to a Windows *physical drive* (``\\.\PHYSICALDRIVEn``) through the C-runtime fd
# that ``os.open(O_RDWR)`` hands back fails — ``os.write`` returns ``[Errno 9]
# Bad file descriptor`` even on a handle whose reads succeed, because the CRT fd
# layer doesn't properly support write I/O to raw device handles.  Real imaging
# tools (Win32DiskImager, Rufus, dd) go straight to the Win32 API; so do we for
# the writable device path.  Reads of a card (Extract) keep using the fd backend
# (verified working on hardware), so this change only touches the write path.
# ---------------------------------------------------------------------------


#: <sys/disk.h>: _IOR('d', 24, uint32_t) and _IOR('d', 25, uint64_t).
_DKIOCGETBLOCKSIZE = 0x40046418
_DKIOCGETBLOCKCOUNT = 0x40086419


def _mac_fd_length(fd):
    """Byte length of the macOS disk open on *fd* (block count x block size,
    as dd and every imaging tool ask it), or ``None``."""
    try:
        import fcntl
        bs = struct.unpack("=I", fcntl.ioctl(fd, _DKIOCGETBLOCKSIZE, bytes(4)))[0]
        n = struct.unpack("=Q", fcntl.ioctl(fd, _DKIOCGETBLOCKCOUNT, bytes(8)))[0]
    except (ImportError, OSError, ValueError, struct.error):
        return None
    return bs * n if bs and n else None


class _FdIO:
    """``os``-level fd backend: POSIX always, and every *file* path on Windows."""

    def __init__(self, path, writable):
        self.path = path
        # A dup of a kept fd shares its file offset with every other dup, so
        # those read at their own position instead (PAD-2176).
        self._pos = None
        flags = (os.O_RDWR if writable else os.O_RDONLY) | _O_BINARY
        try:
            self.fd = os.open(path, flags)
        except PermissionError as e:
            euid = getattr(os, "geteuid", lambda: -1)()
            if (sys.platform == "darwin" and is_device_path(path)
                    and not writable and euid != 0):
                fd = _mac_kept_read_fd(path)
                if fd is None:
                    if getattr(_mac_ask, "on", False):
                        raise PermissionError(
                            e.errno, _mac_read_guidance(path)) from e
                    raise
                self.fd = fd
                self._pos = 0
                return
            # macOS TCC denies raw-disk opens with EPERM even as root unless
            # the app is on the Full Disk Access list.  authopen (Apple's own
            # disk-open broker) is exempt and silent for root, so try it
            # before turning the failure into one-time setup instructions.
            # Other non-root opens keep the plain error: there EPERM just
            # means "needs elevation", which the callers already handle.
            if not (sys.platform == "darwin" and is_device_path(path)
                    and euid == 0):
                raise
            fd = _authopen_fd(path, flags)
            if fd is None:
                raise PermissionError(e.errno, _fda_guidance(path),
                                      path) from e
            self.fd = fd

    def seek(self, pos):
        if self._pos is not None:
            self._pos = pos
            return
        os.lseek(self.fd, pos, os.SEEK_SET)

    def read(self, n):
        if self._pos is not None:
            data = os.pread(self.fd, n, self._pos)
            self._pos += len(data)
            return data
        return os.read(self.fd, n)

    def write(self, data):
        return os.write(self.fd, data)

    def size(self):
        if sys.platform == "win32" and is_device_path(self.path):
            # SEEK_END reports 0 on a \\.\PHYSICALDRIVEn fd, so a read-only
            # card open (Remote access setup, PAD-1429) never learnt the card's
            # size; ask the drive itself, as the writable backend does.
            return _win_fd_length(self.fd)
        if sys.platform == "darwin" and is_device_path(self.path):
            # PAD-1566: SEEK_END reports 0 on a /dev/rdiskN fd as well, so
            # Remote access setup on a Mac said "Couldn't tell how big the
            # card is."  Ask the disk driver; failing that, diskutil.
            n = _mac_fd_length(self.fd)
            if n:
                return n
            n = _diskutil_total_size(re.sub(r"^/dev/rdisk", "/dev/disk", self.path))
            if n:
                return n
        try:
            end = os.lseek(self.fd, 0, os.SEEK_END)
            os.lseek(self.fd, 0, os.SEEK_SET)
            return end if end and end > 0 else None
        except OSError:
            return None

    def fsync(self):
        try:
            os.fsync(self.fd)
        except OSError:
            pass

    def fileno(self):
        return self.fd

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _FILE_SHARE_READ = 0x00000001
    _FILE_SHARE_WRITE = 0x00000002
    _OPEN_EXISTING = 3
    _FILE_ATTRIBUTE_NORMAL = 0x00000080
    _FILE_BEGIN = 0
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    # IOCTL_DISK_GET_LENGTH_INFO — the only reliable way to get a physical
    # drive's byte length (SEEK_END reports 0 on a raw device handle).
    _IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C
    # Volume lock/dismount — a whole-disk flash overwrites the mounted FAT boot
    # partition's sectors, which Windows blocks (ERROR_ACCESS_DENIED) until the
    # volume is locked + dismounted (Set-Disk -IsOffline is unreliable on
    # removable SD cards, so we do it the way imaging tools do).
    _IOCTL_STORAGE_GET_DEVICE_NUMBER = 0x002D1080
    _FSCTL_LOCK_VOLUME = 0x00090018
    _FSCTL_UNLOCK_VOLUME = 0x0009001C
    _FSCTL_DISMOUNT_VOLUME = 0x00090020
    _FSCTL_SET_SPARSE = 0x000900C4
    _FSCTL_SET_ZERO_DATA = 0x000980C8

    class _ZeroDataInformation(ctypes.Structure):
        """FILE_ZERO_DATA_INFORMATION: the half-open range to turn into a
        hole."""
        _fields_ = [("FileOffset", ctypes.c_longlong),
                    ("BeyondFinalZero", ctypes.c_longlong)]

    def _win_fsctl(fileobj, code, arg=None):
        """One control code against an open Python file.  False rather than
        an exception: every caller here is asking the filesystem for a
        favour it is allowed to refuse."""
        try:
            import msvcrt
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(fileobj.fileno()))
        except (OSError, ValueError, AttributeError):    # pragma: no cover
            return False
        ret = wintypes.DWORD(0)
        size = ctypes.sizeof(arg) if arg is not None else 0
        ptr = ctypes.byref(arg) if arg is not None else None
        return bool(_DeviceIoControl(handle, code, ptr, size, None, 0,
                                     ctypes.byref(ret), None))

    def _win_fd_length(fd):
        """A raw drive's byte length through its fd's OS handle, or None."""
        try:
            import msvcrt
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
        except (OSError, ValueError):
            return None
        buf = ctypes.create_string_buffer(8)
        ret = wintypes.DWORD(0)
        if _DeviceIoControl(handle, _IOCTL_DISK_GET_LENGTH_INFO, None, 0,
                            buf, 8, ctypes.byref(ret), None):
            (length,) = struct.unpack("<q", buf.raw[:8])
            return length if length > 0 else None
        return None

    _CreateFileW = _kernel32.CreateFileW
    _CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                             wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                             wintypes.HANDLE]
    _CreateFileW.restype = wintypes.HANDLE

    _ReadFile = _kernel32.ReadFile
    _ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                          ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    _ReadFile.restype = wintypes.BOOL

    _WriteFile = _kernel32.WriteFile
    _WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    _WriteFile.restype = wintypes.BOOL

    _SetFilePointerEx = _kernel32.SetFilePointerEx
    _SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong,
                                  ctypes.POINTER(ctypes.c_longlong),
                                  wintypes.DWORD]
    _SetFilePointerEx.restype = wintypes.BOOL

    _DeviceIoControl = _kernel32.DeviceIoControl
    _DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                 wintypes.LPVOID, wintypes.DWORD,
                                 wintypes.LPVOID, wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    _DeviceIoControl.restype = wintypes.BOOL

    _FlushFileBuffers = _kernel32.FlushFileBuffers
    _FlushFileBuffers.argtypes = [wintypes.HANDLE]
    _FlushFileBuffers.restype = wintypes.BOOL

    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]
    _CloseHandle.restype = wintypes.BOOL

    class _Win32IO:
        """Win32 ``CreateFileW``/``ReadFile``/``WriteFile`` backend for raw
        physical-drive I/O (used for *writable* device opens on Windows)."""

        def __init__(self, path, writable):
            self.path = path
            access = _GENERIC_READ | (_GENERIC_WRITE if writable else 0)
            share = _FILE_SHARE_READ | _FILE_SHARE_WRITE
            handle = _CreateFileW(path, access, share, None, _OPEN_EXISTING,
                                  _FILE_ATTRIBUTE_NORMAL, None)
            if handle is None or handle == _INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise OSError(
                    0, "Couldn't open %s for %s (WinError %d). Direct-SD writes "
                    "need Administrator." % (
                        path, "read/write" if writable else "read", err), path,
                    err)
            self._h = handle

        def seek(self, pos):
            newpos = ctypes.c_longlong(0)
            if not _SetFilePointerEx(self._h, ctypes.c_longlong(pos),
                                     ctypes.byref(newpos), _FILE_BEGIN):
                raise OSError(0, "SetFilePointerEx(%s) failed (WinError %d)"
                              % (self.path, ctypes.get_last_error()))

        def read(self, n):
            if n <= 0:
                return b""
            buf = ctypes.create_string_buffer(n)
            got = wintypes.DWORD(0)
            if not _ReadFile(self._h, buf, n, ctypes.byref(got), None):
                raise OSError(0, "ReadFile(%s) failed (WinError %d)"
                              % (self.path, ctypes.get_last_error()))
            return buf.raw[:got.value]

        def write(self, data):
            mv = memoryview(data)
            n = mv.nbytes
            if n == 0:
                return 0
            cbuf = (ctypes.c_char * n).from_buffer_copy(mv)
            wrote = wintypes.DWORD(0)
            if not _WriteFile(self._h, cbuf, n, ctypes.byref(wrote), None):
                raise OSError(0, "WriteFile(%s) failed (WinError %d)"
                              % (self.path, ctypes.get_last_error()))
            return wrote.value

        def size(self):
            buf = ctypes.create_string_buffer(8)
            ret = wintypes.DWORD(0)
            if _DeviceIoControl(self._h, _IOCTL_DISK_GET_LENGTH_INFO, None, 0,
                                buf, 8, ctypes.byref(ret), None):
                (length,) = struct.unpack("<q", buf.raw[:8])
                return length if length > 0 else None
            return None

        def fsync(self):
            _FlushFileBuffers(self._h)

        def fileno(self):
            return -1

        def close(self):
            if self._h is not None:
                _CloseHandle(self._h)
                self._h = None


def _open_backend(path, writable):
    r"""Pick the byte-stream backend for *path*.

    The Win32 backend is used only where the fd path is known to break: a
    *writable* open of a real ``\\.\PHYSICALDRIVE`` on Windows.  Everything else
    — POSIX, file paths, and read-only card opens (the verified Extract path) —
    stays on plain ``os`` fd I/O.
    """
    if (sys.platform == "win32" and writable and is_device_path(path)):
        return _Win32IO(path, writable)
    if sys.platform == "darwin" and is_device_path(path):
        # Use the raw node: the buffered /dev/diskN crawls on bulk writes, and
        # rdisk's whole-sector alignment requirement is already satisfied by
        # RawDeviceFile's aligned reads/writes.
        path = _rdisk_path(path)
    return _FdIO(path, writable)


#: How long a window the flash's speed readout averages over.  Long enough
#: that a chunk boundary does not swing it, short enough that it follows a
#: card falling off its SLC cache within a few seconds.
_RATE_WINDOW_S = 30.0


def _time_left(seconds):
    """``'about 41 minutes left'``, coarse - or ``''`` when there is no
    honest answer.  A card's write rate is nowhere near steady enough to
    quote seconds at anyone."""
    if seconds is None or seconds != seconds or seconds < 0:    # NaN included
        return ""
    if seconds > 24 * 3600:
        return ""
    if seconds < 60:
        return "less than a minute left"
    mins = int(round(seconds / 60.0))
    if mins < 60:
        return "about %d minute%s left" % (mins, "" if mins == 1 else "s")
    hours, mins = divmod(mins, 60)
    if not mins:
        return "about %d hour%s left" % (hours, "" if hours == 1 else "s")
    return "about %dh %dm left" % (hours, mins)


def _rate_note(hist, done, total, now=None):
    """``' - 6.1 MB/s, about 41 minutes left'`` from the RECENT rate, or ''.

    RECENT, and not the average since the start.  A cheap card takes its
    first gigabyte at the speed of its SLC cache and then falls to a fifth
    of that for the rest, so an average is a number nobody will live with;
    the one worth putting in front of a person is the one they are on now.
    Without it a flash is an elapsed clock and a crawling bar, and finding
    out at minute forty that the CARD is the problem is finding out too
    late.  *hist* is the caller's own list, kept across calls."""
    now = time.monotonic() if now is None else now
    hist.append((now, done))
    while len(hist) > 2 and now - hist[0][0] > _RATE_WINDOW_S:
        del hist[0]
    if len(hist) < 2:
        return ""
    span, moved = now - hist[0][0], done - hist[0][1]
    if span <= 0 or moved <= 0:
        return ""
    rate = moved / span
    left = _time_left((total - done) / rate)
    return " - %.1f MB/s%s" % (rate / 1e6, (", " + left) if left else "")


class RawDeviceFile:
    """A seekable byte stream over a raw block device with aligned underlying I/O.

    ``writable=False`` opens read-only (Extract); ``writable=True`` opens
    read-write for the in-place size-neutral patch (Write).  ``sector`` may be
    forced (used by tests against a regular file); otherwise it is probed.
    ``flash=True`` is for the flash itself, which keeps the card's record
    (PAD-2457); every other writer's writes are noted in it here.
    """

    def __init__(self, path, writable=False, sector=None, flash=False):
        self.path = path
        self.writable = writable
        self._watch = writable and not flash and _is_card(path)
        self._others = None
        self._io = _open_backend(path, writable)
        try:
            self.sector = sector or self._probe_sector()
            self._size = self._io.size()
        except Exception:
            self._io.close()
            raise
        self._pos = 0

    @property
    def size(self):
        """Total device byte length, or ``None`` if it couldn't be probed."""
        return self._size

    # ---- probing -----------------------------------------------------------
    def _probe_sector(self):
        """Logical sector size: the smallest power-of-two read that succeeds.

        A block device rejects reads whose length isn't a multiple of its
        logical sector size, so a successful 512-byte read at offset 0 means
        512; otherwise 4096.  (Regular files accept any length → 512.)"""
        for s in (512, 4096):
            try:
                self._io.seek(0)
                if len(self._io.read(s)) == s:
                    return s
            except OSError:
                continue
        return 512

    # ---- stream interface --------------------------------------------------
    def seek(self, pos, whence=os.SEEK_SET):
        if whence == os.SEEK_SET:
            self._pos = pos
        elif whence == os.SEEK_CUR:
            self._pos += pos
        elif whence == os.SEEK_END:
            if self._size is None:
                raise OSError("device size unknown; SEEK_END unsupported")
            self._pos = self._size + pos
        else:
            raise ValueError("invalid whence: %r" % (whence,))
        return self._pos

    def tell(self):
        return self._pos

    def _aligned_read(self, start, length):
        """Return exactly the bytes ``[start, start+length)`` (start/length need
        not be aligned), reading only whole sectors from the device."""
        if length <= 0:
            return b""
        sec = self.sector
        a_start = (start // sec) * sec
        a_end = ((start + length + sec - 1) // sec) * sec
        if self._size is not None:
            a_end = min(a_end, self._size)
        if a_end <= a_start:
            return b""
        self._io.seek(a_start)
        chunks = []
        want = a_end - a_start
        got = 0
        while got < want:
            chunk = self._io.read(min(_IO_CHUNK, want - got))
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
        if not chunks:
            return b""
        # One buffer, handed back as it came off the device when the request
        # was aligned (the card-to-image read, the flash verify and the menu
        # read/verify all are): the old bytearray += / slice / bytes() dance
        # copied every 8-16 MiB chunk three times over.
        data = chunks[0] if len(chunks) == 1 else b"".join(chunks)
        lo = start - a_start
        if lo == 0 and length >= len(data):
            return data
        return data[lo:lo + length]

    def read(self, n=-1):
        if n is None or n < 0:
            if self._size is None:
                raise OSError("read-to-EOF unsupported on this device")
            n = max(0, self._size - self._pos)
        data = self._aligned_read(self._pos, n)
        self._pos += len(data)
        return data

    def write(self, data):
        """Write *data* at the current position.

        Whole sectors go straight to the device; only a partial first or last
        sector is read-modify-written (so an arbitrary-offset, arbitrary-length
        patch still lands without violating the device's sector alignment).
        The menu-only card write streams 16 MiB sector-aligned chunks through
        here, and used to read every one of them back off the SD card first:
        double the I/O on the slow side (PAD-796).
        """
        if not self.writable:
            raise OSError("device opened read-only")
        if not data:
            return 0
        sec = self.sector
        start = self._pos
        length = len(data)
        first_full = -(-start // sec) * sec          # first whole sector inside
        last_full = ((start + length) // sec) * sec  # end of the last whole one
        if last_full - first_full < sec:
            # No whole sector inside: one or two partial sectors, read-modify-write.
            self._rmw_write(start, data)
        else:
            mv = memoryview(data)
            if first_full > start:
                self._rmw_write(start, mv[:first_full - start])
            self._write_aligned(first_full, mv[first_full - start:last_full - start])
            if start + length > last_full:
                self._rmw_write(last_full, mv[last_full - start:])
        self._pos += length
        return length

    def _write_aligned(self, start, data):
        """Write sector-aligned *data* at sector-aligned *start* straight
        through the backend, capped per write syscall."""
        mv = memoryview(data)
        if self._watch and mv.nbytes:
            if self._others is None:
                self._watch = False         # the mark's own removal
                try:
                    self._others = _OtherWrites(self)
                finally:
                    self._watch = True
            self._others.note(start, mv.nbytes)
        self._io.seek(start)
        off = 0
        n = mv.nbytes
        while off < n:
            off += self._io.write(mv[off:off + min(_IO_CHUNK, n - off)])

    def _rmw_write(self, start, data):
        """Read-modify-write the sectors ``[start, start + len(data))`` touch."""
        sec = self.sector
        length = len(data)
        a_start = (start // sec) * sec
        a_end = ((start + length + sec - 1) // sec) * sec
        # Never read past the device end: a block device's length is a sector
        # multiple, so clamping keeps the region sector-aligned; for a backing
        # file it just avoids extending it past its original size.
        if self._size is not None:
            a_end = min(a_end, self._size)
        region = bytearray(self._aligned_read(a_start, a_end - a_start))
        if len(region) < (a_end - a_start):           # extend (tail / new file)
            region += bytes((a_end - a_start) - len(region))
        lo = start - a_start
        region[lo:lo + length] = data
        self._write_aligned(a_start, region)

    def _put(self, pos, data):
        """:meth:`write` at *pos*, leaving the stream position alone."""
        was = self._pos
        try:
            self._pos = pos
            self.write(data)
        finally:
            self._pos = was

    def copy_image_onto(self, src, total, *, progress=None, cancel=None,
                        chunk=None, overlay=None, ranges=None, digests=None,
                        record=None, card_map=None, fresh=None, own=None,
                        marks=(), cuts=()):
        """Bulk-copy ``total`` bytes from file object *src* onto this device,
        starting at offset 0 (a dd-style flash).

        *overlay* ``(offset, data)`` puts *data* on the card at *offset* in
        place of the image's own bytes there, in the same pass (PAD-736: the
        card's own /data, kept through a whole-image flash).

        *ranges* ``[(offset, length)]`` (:func:`copy_ranges`) are the only
        parts of the image written, each at its own offset: the rest is free
        space the card may keep as it is (PAD-1576).  ``total`` and the
        return value are then the bytes of those ranges.

        Whole-sector chunks are written straight through the fd (no
        read-modify-write — a flash overwrites every sector, so the RMW
        pre-read :meth:`write` does would be pure wasted I/O).  Only the final
        partial sector — rare, since disk images are almost always a sector
        multiple — falls back to RMW so the bytes past the image end are
        preserved.

        ``progress(done, total, desc)`` is called as bytes land; ``cancel()``
        (if given) is polled between chunks and a True return raises
        :class:`FlashCancelled` (a partial flash leaves the card unbootable —
        the caller is expected to surface that).  Returns the bytes written.

        *digests*, a list, gets ``(offset, length, digest)`` appended for every
        chunk written (:func:`_chunk_digest`, PAD-1583), so the verify can
        read the card alone instead of the card and the image.

        *record* (:class:`CardRecord`, PAD-1584) is what the card was last
        written with: a chunk it does not say changed is read off the card
        first and left alone when the card already holds it.  Those bytes
        count as done but not as written; :attr:`unchanged` has their sum
        afterwards.

        *card_map* (:class:`core.card_map.CardMap`, PAD-2347) is told where
        each chunk went, for the picture beside the progress bar.

        PAD-2457: a chunk the *record* trusts, or that lies in *own* ``(start,
        end)`` (bytes just read off this very card), is left alone without a
        look; :attr:`trusted` has the sum of the first kind.  *fresh*, a list,
        gets the *digests* entries of the chunks written, and of *own*.  *marks* are zeroed
        in what is read from *src*, and *cuts* are extra chunk borders
        (:func:`card_mark.split`).
        """
        if not self.writable:
            raise OSError("device opened read-only")
        sec = self.sector
        # None, not the constant as a default argument: a default is bound
        # at def time, so a test that wants a smaller chunk could not get
        # one by patching the constant.
        chunk = _FLASH_CHUNK if chunk is None else chunk
        # Round the read buffer down to a whole number of sectors so every
        # bulk write is sector-aligned; never let it collapse to zero.
        step = max((chunk // sec) * sec, sec)
        written = 0
        undrained = 0
        drain = (sys.platform.startswith("linux")
                 and is_device_path(self.path))
        rate = []
        if ranges is None:
            spans = [(0, total)]
        else:
            spans = ranges
            total = sum(length for _o, length in spans)
        # The image is read on a thread of its own, a few chunks ahead, while
        # this one writes (PAD-1577): the image's disk and the card work at
        # the same time.
        read = _file_reader(src, overlay, marks)
        hashes = {}
        if digests is not None or record is not None:
            read = _hashing_reader(read, hashes)
        self.unchanged = self.trusted = 0
        spans = card_mark.split(spans, step, cuts)
        with _ReadAhead(spans, read, step) as chunks:
            for pos, buf in chunks:
                if cancel is not None and cancel():
                    raise FlashCancelled(
                        "Flash canceled after %d of %d bytes."
                        % (written, total))
                if not buf:
                    return written
                digest = hashes.pop(pos, None)
                trusted = (record is not None
                           and record.trusts(pos, len(buf), digest))
                kept = (own is not None and own[0] <= pos
                        and pos + len(buf) <= own[1])
                held = (trusted or kept
                        or _held_by_card(self, pos, buf, digest, record))
                if held:
                    self.unchanged += len(buf)
                    self.trusted += len(buf) if trusted else 0
                elif len(buf) % sec == 0:
                    # Aligned fast path: write directly, capped per write
                    # syscall.
                    self._io.seek(pos)
                    mv = memoryview(buf)
                    off = 0
                    while off < len(buf):
                        off += self._io.write(
                            mv[off:off + min(_IO_CHUNK, len(buf) - off)])
                else:
                    # Final sub-sector tail: RMW the trailing sector(s) so we
                    # don't disturb whatever lies past the image's last byte.
                    self.seek(pos)
                    self.write(buf)
                if digests is not None:
                    digests.append((pos, len(buf), digest))
                if fresh is not None and (kept or not held):
                    fresh.append((pos, len(buf), digest))
                written += len(buf)
                if not held:
                    undrained += len(buf)
                if drain and undrained and (undrained >= _FLASH_DRAIN
                                            or written >= total):
                    self._io.fsync()
                    undrained = 0
                if card_map is not None:
                    card_map.wrote(pos, len(buf), held, unread=trusted)
                if progress is not None:
                    progress(written, total, "Writing image to SD card…"
                             + _unchanged_note(self.unchanged)
                             + _rate_note(rate, written, total))
        return written

    def flush(self):
        self._io.fsync()

    def fileno(self):
        return self._io.fileno()

    def close(self):
        if self._io is not None:
            others, self._others, self._watch = self._others, None, False
            try:
                if others is not None:
                    others.finish(self)
            finally:
                io, self._io = self._io, None
                io.close()

    def reopen(self):
        """Swap in a fresh handle on the same device (PAD-1104: a read the
        card or its reader failed is tried again on a new one).  The new
        handle is opened BEFORE the old one is closed, so a card that has
        gone away leaves this object as it was and the error is raised."""
        fresh = _open_backend(self.path, self.writable)
        old, self._io = self._io, fresh
        if old is not None:
            with contextlib.suppress(OSError):
                old.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def _apply_overlay(buf, at, overlay):
    """*buf* (the image's bytes from offset *at*) with the part of *overlay*
    ``(offset, data)`` that falls inside it swapped in."""
    off, data = overlay
    lo, hi = max(at, off), min(at + len(buf), off + len(data))
    if lo >= hi:
        return buf
    out = bytearray(buf)
    out[lo - at:hi - at] = data[lo - off:hi - off]
    return bytes(out)


def read_mbr(device_path):
    r"""Read the first 512 bytes (the MBR) of a raw device, sector-aligned.

    Returns the bytes (possibly empty on failure).  Used to confirm the Spike 2
    partition signature and locate the ext partitions before extracting/writing.
    """
    try:
        with RawDeviceFile(device_path, writable=False) as f:
            return f.read(512)
    except OSError:
        return b""


def device_size(device_path):
    """Total byte length of a raw device, or ``None`` if it can't be probed.

    Used by the flasher's preflight to compare the card's capacity against the
    image size before any write (so a too-big image is refused, not truncated).
    On Windows a physical drive's size is read via IOCTL — ``SEEK_END`` reports
    0 on a raw-device fd, which is why the GUI used to say "couldn't read size".
    """
    if sys.platform == "win32" and is_device_path(device_path):
        try:
            io = _Win32IO(device_path, writable=False)
        except OSError:
            return None
        try:
            return io.size()
        finally:
            io.close()
    if sys.platform == "darwin" and is_device_path(device_path):
        try:
            with RawDeviceFile(device_path, writable=False) as f:
                if f.size:
                    return f.size
        except OSError:
            pass
        # The raw open was denied (unprivileged GUI preflight, or TCC without
        # Full Disk Access) or SEEK_END came back empty — diskutil reports the
        # size without touching the device node, so the capacity check still
        # works.
        return _diskutil_total_size(device_path)
    try:
        with RawDeviceFile(device_path, writable=False) as f:
            return f.size
    except OSError:
        return None


def _diskutil_total_size(device_path):
    """Disk byte length via ``diskutil info -plist`` (macOS), or ``None``."""
    try:
        r = subprocess.run(["diskutil", "info", "-plist", device_path],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or not r.stdout:
        return None
    return _parse_diskutil_total_size(r.stdout)


def _parse_diskutil_total_size(plist_bytes):
    """``TotalSize`` (bytes) out of a ``diskutil info -plist`` document."""
    import plistlib
    try:
        info = plistlib.loads(plist_bytes)
    except Exception:
        return None
    size = info.get("TotalSize") or info.get("Size")
    try:
        return int(size) if size else None
    except (TypeError, ValueError):
        return None


def format_size(n):
    """Human-readable size string (``7.83 GB``) for the flash UI / logs.

    ``None`` -> ``"unknown"``.  Uses decimal GB/MB (10^9 / 10^6) to match how
    card capacities are advertised, so a "16 GB" card reads ~14.9 GB nowhere
    and the comparison the user sees lines up with the packaging.
    """
    if n is None:
        return "unknown"
    if n >= 10 ** 9:
        return "%.2f GB" % (n / 10 ** 9)
    if n >= 10 ** 6:
        return "%.1f MB" % (n / 10 ** 6)
    if n >= 10 ** 3:
        return "%.0f KB" % (n / 10 ** 3)
    return "%d bytes" % n


def flash_preflight(image_path, device_path):
    """Return ``(image_size, card_size_or_None)`` for the flash confirm UI.

    Pure inspection (no writes): lets the GUI show "Image 7.8 GB -> Card 14.9 GB"
    and decide whether the image fits before the user commits.
    """
    img = os.path.getsize(image_path)
    return img, device_size(device_path)


def _physicaldrive_number(device_path):
    r"""Extract N from ``\\.\PHYSICALDRIVEn`` (Windows), else ``None``."""
    m = re.search(r"PHYSICALDRIVE(\d+)", device_path or "", re.IGNORECASE)
    return int(m.group(1)) if m else None


@contextlib.contextmanager
def _disk_offline_for_write(device_path, log=None):
    r"""Take the target disk offline (+ writable) for a whole-disk flash, then
    bring it back online.

    A flash overwrites the *entire* disk, including the FAT boot partition that
    Windows mounts as a drive letter — and Windows blocks raw writes to sectors
    belonging to a *mounted* volume.  ``Set-Disk -IsOffline`` dismounts every
    volume on the disk so an Administrator handle can write all of it, the same
    thing dd/imaging tools do under the hood.  Best-effort: a failure here is
    logged and we proceed (the write itself then surfaces any access error).

    On macOS the card's auto-mounted volumes are unmounted with ``diskutil
    unmountDisk`` first — a mounted volume blocks the whole-disk write open
    with EBUSY, same idea as the Windows lock/dismount.  There is no "online"
    step to undo afterwards: DiskArbitration re-probes the disk by itself once
    the flash finishes.  On Linux (no elevation-safe unmount tool we can rely
    on) we log a hint.  No-op for non-device paths (e.g. a backing file in
    tests).
    """
    if sys.platform != "win32":
        if sys.platform == "darwin" and is_device_path(device_path):
            _macos_unmount_disk(device_path, log)
        elif log is not None and (device_path or "").startswith("/dev/"):
            log("If the write fails as busy, unmount the card's partitions "
                "first (they may have been auto-mounted).", "info")
        yield
        return
    n = _physicaldrive_number(device_path)
    if n is None:                          # a file path (tests) — nothing to do
        yield
        return

    def _ps(cmd):
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", cmd],
                capture_output=True, text=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as e:
            if log is not None:
                log("Disk offline/online step failed (%s) — continuing." % e,
                    "warning")

    if log is not None:
        log("Taking disk %d offline so the whole card can be written…" % n,
            "info")
    _ps("Set-Disk -Number %d -IsReadOnly $false; "
        "Set-Disk -Number %d -IsOffline $true" % (n, n))
    try:
        yield
    finally:
        if log is not None:
            log("Bringing disk %d back online." % n, "info")
        _ps("Set-Disk -Number %d -IsOffline $false" % n)


#: Seconds waited before each forced unmount.  What holds a card is usually
#: macOS itself, looking it over just after it went in, and it lets go by
#: itself soon.
_MACOS_FORCE_WAITS = (0, 2, 4)


def macos_force_unmount(device_path):
    """Take every volume of *device_path* away from whatever has it open.

    A plain unmount asks, and any program may say no: macOS's own loginwindow
    did, on a new stick (PAD-2840).  Only for a disk about to be overwritten,
    and never the Mac's own.  Returns ``(ok, what diskutil said)``."""
    refused = system_disk_refusal(device_path)
    if refused:
        return False, refused
    said = ""
    for wait in _MACOS_FORCE_WAITS:
        time.sleep(wait)
        try:
            r = subprocess.run(
                ["diskutil", "unmountDisk", "force", device_path],
                capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            said = str(e)
            continue
        said = (r.stderr or r.stdout or "unknown error").strip()
        if r.returncode == 0:
            return True, said
    return False, said


def _macos_unmount_disk(device_path, log=None):
    """``diskutil unmountDisk`` every volume on *device_path* (best-effort),
    by force when something holds one.

    Failure is logged and we press on — the write open itself surfaces any
    real block (EBUSY), matching the Windows helpers' best-effort contract."""
    if log is not None:
        log("Unmounting the card's volumes so the whole card can be "
            "written (diskutil unmountDisk)…", "info")
    try:
        r = subprocess.run(["diskutil", "unmountDisk", device_path],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return
        said = (r.stderr or r.stdout or "unknown error").strip()
    except (OSError, subprocess.SubprocessError) as e:
        said = str(e)
    if log is not None:
        log("Something on this Mac is using the card, so it is unmounted by "
            "force: %s" % said, "info")
    ok, said = macos_force_unmount(device_path)
    if not ok and log is not None:
        log("diskutil unmountDisk reported: %s — continuing; the write "
            "itself will surface any real block." % said, "warning")


def _eject_device(device_path, log=None):
    """Unmount + eject the just-flashed card so it's safe to pull without a manual
    OS eject (balenaEtcher-style — flippermeister feedback).

    Best-effort and non-fatal: the flash has already completed AND read-back
    verified before this runs, so the card's data is safe regardless; a failed
    eject only means the user ejects it themselves.  No-op for non-device paths
    (a backing file in tests).

      * macOS  — ``diskutil eject`` (unmounts every volume + releases the disk).
      * Windows — ``Set-Disk -IsOffline`` dismounts every volume so the drive
        letters go away and the card is safe to remove (a true media-eject isn't
        reliable across USB card readers; offline is the same safe state Explorer
        reaches via "Safely Remove Hardware").
      * Linux  — ``udisksctl power-off`` (or ``eject``) to spin it down + detach.
    """
    if not is_device_path(device_path):
        return
    ok = False
    try:
        if sys.platform == "darwin":
            # the write open uses /dev/rdiskN; eject the /dev/diskN whole-disk.
            disk = device_path.replace("/dev/rdisk", "/dev/disk")
            r = subprocess.run(["diskutil", "eject", disk],
                               capture_output=True, text=True, timeout=60)
            ok = r.returncode == 0
        elif sys.platform == "win32":
            n = _physicaldrive_number(device_path)
            if n is not None:
                r = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Set-Disk -Number %d -IsOffline $true" % n],
                    capture_output=True, text=True, timeout=30,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                ok = r.returncode == 0
        else:
            for cmd in (["udisksctl", "power-off", "-b", device_path],
                        ["eject", device_path]):
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True,
                                       timeout=30)
                except (OSError, subprocess.SubprocessError):
                    continue
                if r.returncode == 0:
                    ok = True
                    break
    except (OSError, subprocess.SubprocessError):
        ok = False
    if log is not None:
        log("Card ejected — safe to remove." if ok else
            "Couldn't auto-eject the card — eject it through your OS before "
            "removing it (the flash itself completed and verified).",
            "success" if ok else "info")


def _volume_disk_number(letter):
    """Windows: the physical-disk number backing drive ``letter`` (e.g. ``E``),
    or ``None`` if the letter isn't a single-disk volume we can query."""
    path = "\\\\.\\%s:" % letter
    handle = _CreateFileW(path, 0, _FILE_SHARE_READ | _FILE_SHARE_WRITE, None,
                          _OPEN_EXISTING, 0, None)
    if handle is None or handle == _INVALID_HANDLE_VALUE:
        return None
    try:
        buf = ctypes.create_string_buffer(12)   # STORAGE_DEVICE_NUMBER (3 DWORD)
        ret = wintypes.DWORD(0)
        if _DeviceIoControl(handle, _IOCTL_STORAGE_GET_DEVICE_NUMBER, None, 0,
                            buf, 12, ctypes.byref(ret), None):
            _devtype, devnum, _part = struct.unpack("<III", buf.raw[:12])
            return devnum
        return None
    finally:
        _CloseHandle(handle)


@contextlib.contextmanager
def _locked_volumes(device_path, log=None):
    r"""Lock + dismount every mounted volume on the target disk so a whole-disk
    flash isn't blocked, then unlock on exit (Windows; no-op elsewhere).

    A flash overwrites the card's FAT boot partition, whose sectors Windows
    refuses raw writes to while it's mounted (``ERROR_ACCESS_DENIED`` /
    ``WinError 5``).  ``Set-Disk -IsOffline`` is unreliable on removable SD
    cards, so — exactly as Win32DiskImager/Rufus do — we open each drive letter
    on the target disk, ``FSCTL_LOCK_VOLUME`` + ``FSCTL_DISMOUNT_VOLUME`` it, and
    hold the handle open for the whole write (the lock lapses when it closes, so
    the volume remounts on exit).  Only FAT volumes have letters; the ext data
    partitions Windows can't mount don't block writes.  Best-effort: a volume we
    can't lock is logged and we press on (the write surfaces any real block).
    """
    if sys.platform != "win32" or _physicaldrive_number(device_path) is None:
        yield
        return
    n = _physicaldrive_number(device_path)
    handles = []
    try:
        for i in range(26):
            letter = chr(ord("A") + i)
            if _volume_disk_number(letter) != n:
                continue
            handle = _CreateFileW(
                "\\\\.\\%s:" % letter, _GENERIC_READ | _GENERIC_WRITE,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE, None, _OPEN_EXISTING, 0,
                None)
            if handle is None or handle == _INVALID_HANDLE_VALUE:
                continue
            ret = wintypes.DWORD(0)
            locked = False
            for _attempt in range(10):           # files may be transiently open
                if _DeviceIoControl(handle, _FSCTL_LOCK_VOLUME, None, 0, None, 0,
                                    ctypes.byref(ret), None):
                    locked = True
                    break
                time.sleep(0.2)
            # Dismount regardless: forces the FS to release the sectors even if
            # the lock didn't take (the held handle keeps it dismounted).
            _DeviceIoControl(handle, _FSCTL_DISMOUNT_VOLUME, None, 0, None, 0,
                             ctypes.byref(ret), None)
            handles.append(handle)
            if log is not None:
                log("Dismounted volume %s: on disk %d (locked=%s)."
                    % (letter, n, "yes" if locked else "no"),
                    "info" if locked else "warning")
        yield
    finally:
        for handle in handles:
            ret = wintypes.DWORD(0)
            _DeviceIoControl(handle, _FSCTL_UNLOCK_VOLUME, None, 0, None, 0,
                             ctypes.byref(ret), None)
            _CloseHandle(handle)


#: Below this, a card is worth replacing rather than waiting for.  Every
#: current card clears it several times over: the U3 / V30 marking IS a
#: guaranteed 30 MB/s sustained write, and a real A2 card does 60-90.  A
#: card under 10 MB/s is an old, a counterfeit, or a worn one.
SLOW_CARD_MB_S = 10.0

#: ...and how much has to have been written before saying so.  A cheap card
#: takes its first gigabyte at the speed of its SLC cache; judging it inside
#: that burst calls a good card slow, and judging it too late is no use at
#: all.  256 MB and 20 s is past the burst on every card measured.
_SLOW_AFTER_BYTES = 256 << 20
_SLOW_AFTER_S = 20.0

#: What to say about it - said ONCE per run, and only with a number in hand.
#: Concrete, because "get a faster card" is not an instruction: these are the
#: current A2/V30 families, the marking to look for, and the two other things
#: that cap a write (the reader and the cable, not just the port).
SLOW_CARD_ADVICE = (
    "This card is writing at {rate:.1f} MB/s, which is slow enough to be "
    "worth replacing: {whole} at this rate, against about {fast} on a "
    "current card.\n"
    "  * Look for A2 and V30 (or U3) on the card - V30 is a GUARANTEED "
    "30 MB/s sustained write, and a real A2 card does 60-90 MB/s. SanDisk "
    "Extreme, Samsung PRO Plus or EVO Select, Kingston Canvas Go! Plus and "
    "Lexar Professional 1066x all qualify.\n"
    "  * Buy 32 GB or bigger, and from a seller you trust. Small cards tend "
    "to be old stock with old controllers, and fake cards are common - they "
    "report a big size and write at a few MB/s, exactly like this.\n"
    "  * Samsung PRO Endurance is the one built for a machine that writes "
    "logs and scores every time it runs.\n"
    "  * Check the READER and the CABLE, not just the port: a USB 2.0 reader "
    "caps the whole path at about 35 MB/s however fast the card is.")

#: ...and the one line that beats all of it where it applies: the fastest
#: write is the one you do not do.
SLOW_CARD_MENU_HINT = (
    "\n  * You do not need this wait to change the MENU: tick 'Only the boot "
    "menu' in the flash dialog and it writes one partition instead of the "
    "whole image - about a minute, even on this card, and the machine keeps "
    "its settings and scores.")


def slow_card_advice(rate, total, menu_only=False):
    """The advice, with this card's own numbers in it - or '' when the rate
    is not one worth complaining about.

    A message that quotes what the wait IS and what it WOULD BE is one
    someone can act on; "your card is slow" is not.  *menu_only* adds the
    line that beats a new card outright where it applies."""
    if not rate or rate >= SLOW_CARD_MB_S * 1e6:
        return ""
    whole = _time_left(total / rate) if total else ""
    fast = _time_left(total / (60 * 1e6)) if total else ""
    text = SLOW_CARD_ADVICE.format(
        rate=rate / 1e6,
        whole=whole.replace("left", "for this write").strip() or "a long time",
        fast=fast.replace(" left", "").replace("about ", "").strip()
        or "a few minutes")
    return text + (SLOW_CARD_MENU_HINT if menu_only else "")


def _has_menu_partition(image_path):
    """Could this image be written menu-only?  512 bytes of partition table,
    so it is free to ask before offering the advice that says so."""
    try:
        menu_write_plan(image_path)
        return True
    except Exception:                                   # noqa: BLE001
        return False


def _slow_card_watch(log, progress, menu_only=False):
    """Wrap a progress callback so a slow card SAYS SO, once, while there is
    still time to do something about it.

    In the loop rather than at the end on purpose: finding out that the card
    was the problem after the forty minutes is finding out too late (David:
    "we should put some helpful information like this in the gui for when
    users complain of slow speeds writing")."""
    if log is None:
        return progress
    state = {"said": False, "t0": None, "b0": 0}

    def wrapped(done, total, desc=""):
        if progress is not None:
            progress(done, total, desc)
        if state["said"]:
            return
        now = time.monotonic()
        if state["t0"] is None:
            state["t0"], state["b0"] = now, done
            return
        span, moved = now - state["t0"], done - state["b0"]
        # Two callbacks inside one clock tick (Windows' clock is 15 ms) are
        # no rate at all: wait for the next tick rather than divide by zero.
        if span <= 0 or span < _SLOW_AFTER_S or moved < _SLOW_AFTER_BYTES:
            return
        state["said"] = True
        note = slow_card_advice(moved / span, total, menu_only)
        if note:
            log(note, "warning")
    return wrapped


def flash_image_to_device(image_path, device_path, *, log=None, progress=None,
                          cancel=None, verify=True, on_verify_start=None,
                          eject=True, keep_data=False, skip_free=True,
                          on_card=None, full_check=False):
    """dd-style raw copy of *image_path* onto the physical *device_path*.

    Refuses (``FlashError``) when the image is larger than the target card — a
    too-big image would be truncated and produce an unbootable card (the failure
    a tester hit with an external imaging tool).  When the card size can't be
    probed it proceeds with a logged warning rather than blocking.  Reports
    progress and honours ``cancel`` (a True return raises :class:`FlashCancelled`
    mid-write).  Returns the number of bytes written.

    With *verify* (default True) what was written is read back after the write
    and compared byte-for-byte to the image; a mismatch raises
    :class:`FlashError` so a silently-bad flash (flaky card/reader) is caught
    here instead of on the machine.  What this app checked on this card before,
    and nothing has touched since (:mod:`card_mark`, PAD-2457), is neither
    written nor read; *full_check* reads the whole card back all the same.

    On Windows the disk is taken offline and its mounted volumes are
    locked + dismounted for the duration (a flash overwrites the mounted FAT
    boot partition too); see :func:`_disk_offline_for_write` and
    :func:`_locked_volumes`.

    With *eject* (default True) the card is unmounted/ejected once the verified
    write finishes, so it's safe to pull without a manual OS eject (balenaEtcher
    behaviour; flippermeister feedback).  Best-effort — a failed eject never
    fails the flash.

    With *keep_data* (PAD-736) the card's own data partition - the machine's
    settings, audits and high scores - is read off the card first and goes
    back onto it in place of the image's, in the same pass (see
    :func:`card_data_overlay`).  A card with none to keep is refused before
    anything is written.

    With *skip_free* (default True, PAD-1576) the blocks the image's own
    ext filesystems call free are neither written nor verified
    (:func:`copy_ranges`): the card keeps whatever it held there, which
    nothing reads.  ``PAD_COPY_ALL_BLOCKS=1`` writes every byte, as before.
    """
    refused = system_disk_refusal(device_path)
    if refused:
        raise FlashError(refused)
    img_size = os.path.getsize(image_path)
    # Probe the capacity read-only and guard BEFORE taking the disk offline, so a
    # too-big image is rejected without disturbing the card's mount state.
    dev_size = device_size(device_path)
    if log is not None:
        log("Image: %s (%s)" % (os.path.basename(image_path),
                                format_size(img_size)), "info")
        log("Target card: %s (%s)" % (device_path, format_size(dev_size)),
            "info")
    if dev_size is not None and img_size > dev_size:
        raise FlashError(
            "The image (%s) is larger than the card (%s). Use a larger "
            "SD card." % (format_size(img_size), format_size(dev_size)))
    if dev_size is None and log is not None:
        log("Could not read the card's size — proceeding without a capacity "
            "check. Make sure the card is at least %s." % format_size(img_size),
            "warning")

    card_map = None             # the picture for *on_card* (PAD-2347)
    try:
        with _disk_offline_for_write(device_path, log), \
                _locked_volumes(device_path, log):
            with RawDeviceFile(device_path, writable=True, flash=True) as dev:
                overlay = (card_data_overlay(dev, image_path, log=log)
                           if keep_data else None)
                own = (None if overlay is None or write_every_chunk() else
                       _own_overlay(dev, overlay))
                if cancel is not None and cancel():
                    raise FlashCancelled("Canceled before anything was "
                                         "written.")
                # What this card was last written with (PAD-1584): the
                # chunks it already holds are read, compared and left alone.
                record = (None if write_every_chunk() else
                          CardRecord.for_card(dev))
                card_size = dev.size
                if record is not None:
                    if full_check:
                        record.safe = []
                    if log is not None:
                        log(_quick_note(record), "info")
                with open(image_path, "rb") as src:
                    marks, cuts = _image_marks_and_cuts(src, dev.sector)
                    ranges = (_image_copy_ranges(src, img_size, dev.sector,
                                                 overlay, log)
                              if skip_free else None)
                    src.seek(0)
                    # Each chunk's hash, taken as it is written, is what the
                    # verify checks the card against (PAD-1583): it then
                    # reads the card alone, not the image (often on a
                    # spinning disk) a second time.
                    # They are also what the card is remembered by for the
                    # next write onto it (PAD-1584).
                    digests, fresh = [], []
                    if on_card is not None:
                        card_map = CardMap(img_size, ranges, on_card)
                        card_map.show()
                    try:
                        _unmark_card(dev)
                        written = dev.copy_image_onto(
                            src, img_size,
                            progress=_slow_card_watch(
                                log, progress,
                                _has_menu_partition(image_path)),
                            cancel=cancel, overlay=overlay, ranges=ranges,
                            digests=digests, record=record,
                            card_map=card_map, fresh=fresh, own=own,
                            marks=marks, cuts=cuts)
                    except BaseException:
                        if record is not None:
                            record.forget()
                        raise
                    unchanged, trusted = dev.unchanged, dev.trusted
                dev.flush()
                if unchanged and log is not None:
                    log("%s of it was already on the card and was left as "
                        "it was; %s was written." % (
                            format_size(unchanged),
                            format_size(written - unchanged)), "info")
            # Read the card back and confirm it byte-for-byte matches the
            # image.  A raw flash has no other integrity check, and a
            # silently-bad write (flaky card/reader) produces a card the
            # machine can't install from -- on CGC, a corrupt journal region
            # got replayed on the machine and reverted the payload to a SHELL
            # ERROR, indistinguishable from a good card until it failed on
            # the hardware.  Verify here, with a fresh read handle
            # (post-flush, post-close) so we compare what actually landed,
            # not a write-cache echo.
            if verify:
                if on_verify_start is not None:
                    on_verify_start()
                # What was written, not what was just compared on the card or
                # is known to be on it already (PAD-2457).
                due = digests if full_check else fresh
                if card_map is not None:
                    card_map.start_check([(p, n) for p, n, _d in due])
                try:
                    _verify_flash_readback(
                        device_path, image_path, img_size, log=log,
                        progress=progress, cancel=cancel, overlay=overlay,
                        ranges=ranges, digests=due, card_map=card_map,
                        marks=marks, unread=trusted and _checked_note(
                            record, fresh, trusted))
                except BaseException:
                    if record is not None:
                        record.forget()
                    raise
            _remember_written(device_path, card_size, digests, fresh,
                              old=record, verify=verify, trusted=trusted)
    except PermissionError as e:
        # Surface a denied device open (macOS TCC without Full Disk Access,
        # or a genuinely unelevated run) as a FlashError so the dialog shows
        # the remedy instead of a helper traceback.
        raise FlashError(str(e)) from e
    except OSError as e:
        # The card or reader failing a write is not an 'Unexpected error'
        # (PAD-1104): say what it is and what to do about it.
        raise FlashError(_unwritable_card_text(e)) from e
    if progress is not None:
        progress(img_size, img_size, "Flash complete")
    if log is not None:
        log("Wrote %s to %s%s%s." % (
            format_size(written), device_path,
            " (verified)" if verify else "",
            ", keeping the card's settings, audits and high scores"
            if keep_data else ""), "success")
    # Auto-eject so the user can pull the card without a manual OS eject (matches
    # balenaEtcher; flippermeister feedback).  Runs only after a fully-verified
    # write, and never fails the flash.
    if eject:
        _eject_device(device_path, log)
    return written


def _own_overlay(dev, overlay):
    """``(start, end)`` of the *overlay* when it is the very bytes the card
    has there (the image keeps /data where the card has it), else None: they
    need no writing (PAD-2457)."""
    card = data_partition(lambda lba: dev._aligned_read(lba * 512, 512)[:512])
    if card is None or card[0] != overlay[0]:
        return None
    return overlay[0], overlay[0] + len(overlay[1])


def _image_marks_and_cuts(src, sector):
    """The marks in the open image *src* (one saved off a marked card by
    another tool) and where its chunks are cut (:mod:`card_mark`)."""
    read = _file_reader(src)
    try:
        return (card_mark.find(read),
                card_mark.cuts(card_mark.layout(read), sector))
    finally:
        src.seek(0)


def _unwritable_card_text(e, menu=False):
    return (
        "Writing %s failed: the card or its reader reported an error (%s). "
        "%s Flash again with a different card reader, or a different card."
        % ("the boot menu onto the card" if menu else "the card",
           _card_error_detail(e),
           "The games on the card are untouched, but its menu may be half "
           "written: write it again before installing it." if menu else
           "The card is incomplete: do NOT install it on the machine."))


# Read-back verify chunk (bytes).  Large enough that the per-chunk overhead is
# negligible against the multi-GB read, small enough to report smooth progress.
_VERIFY_CHUNK = 16 * 1024 * 1024

#: What a flash says in the log when the flash dialog's "Skip verify" was
#: ticked (PAD-217) - the one run whose card nobody compared to the image.
SKIP_VERIFY_LOG = ("Verify skipped (you ticked Skip verify): the card will "
                   "NOT be read back and compared to the image, so a bad "
                   "write would go unnoticed until the machine. If the "
                   "machine shows a SHELL ERROR or won't boot, flash again "
                   "with verify on.")


def card_image_extent(read_at, dev_size, tail=2):
    """How many bytes of a card a Stern card IMAGE covers: the end of its last partition plus
    the two spare sectors every stock image carries after its extended container - what
    ``mkmulticard`` calls the image's total.  A 14.7 GB multi-boot card flashed onto a 32 GB
    SD card is 14.7 GB of image and 17 GB of nothing, and reading the nothing doubles a
    seven-minute read for a file that is then the wrong size to be that image.

    *read_at* reads one sector at an LBA.  The whole device when the card holds no readable
    table (there is then nothing to say where the image ends), never more than the device."""
    mbr = read_at(0)
    prim = _mbr_primaries(mbr)
    if not prim:
        return dev_size
    end = 0
    for _idx, ptype, lba, count in prim:
        end = max(end, lba + count)
        if ptype == 0x0F:
            for _ebr, _lt, lstart, lcount in _ebr_chain(read_at, lba):
                end = max(end, lstart + lcount)
    return min(dev_size, (end + tail) * 512)


def read_device_to_image(device_path, image_path, *, log=None, progress=None,
                         cancel=None, extent=None, skip_free=True,
                         on_card=None):
    """dd-style raw copy of the whole card *device_path* into *image_path*.

    The exact inverse of :func:`flash_image_to_device`: every sector of the
    card, in order, into one ``.raw`` file the app's own Partitions / Compare
    tabs (and any imaging tool) can open.  Batch 33 asked for it — the app
    could write a card but not back one up, so "image the card, change one
    setting on the machine, image it again and diff" needed an outside tool.

    Refuses (:class:`FlashError`) when the card's size can't be probed or the
    destination volume hasn't room for it; both are cheap checks that turn a
    multi-GB failure at 99% into an instant, explicable one.  Reports progress
    and honours ``cancel`` (a True return raises :class:`FlashCancelled`).
    Returns the number of bytes read.

    ``extent="card"`` reads the card IMAGE rather than the card: up to the end
    of the partition table's last partition (:func:`card_image_extent`), which
    is the file the Multi-boot tab can load, update and recover images from -
    the bytes past it are what a bigger SD card has over the image.  The
    default covers every sector, as a backup should.

    With *skip_free* (default True, PAD-1576) the blocks the card's own ext
    filesystems call free are not read (:func:`copy_ranges`): the image is
    the card's full size with HOLES there (:func:`sparse_truncate`), which
    read back as zeroes, so a mostly empty card takes the time and the disk
    room of its data.  A filesystem that was not shut down cleanly - the
    data partition of a card pulled from a running machine - is read whole.
    ``PAD_COPY_ALL_BLOCKS=1`` reads every byte, as before.

    The image is built at ``<image_path>.part`` and renamed only once the whole
    card has landed, so an interrupted read can never leave a short file
    sitting there looking like a good backup.
    """
    dev_size = device_size(device_path)
    if not dev_size:
        raise FlashError(
            "Could not read the size of %s, so there is no way to know how "
            "much to copy. Re-seat the card (or its reader) and try again."
            % device_path)
    want = dev_size
    if extent == "card":
        try:
            with RawDeviceFile(device_path, writable=False) as dev:
                want = card_image_extent(
                    lambda lba: dev._aligned_read(lba * 512, 512), dev_size)
        except PermissionError as e:
            raise FlashError(str(e)) from e
        except OSError as e:
            raise FlashError("Reading the card's partition table failed:\n%s"
                             % e) from e
        if log is not None and want < dev_size:
            log("The card image ends %s into the %s card; only that much is read."
                % (format_size(want), format_size(dev_size)), "info")
    elif extent is not None:
        raise ValueError("extent must be None or 'card', not %r" % (extent,))
    dev_size = want

    ranges = None
    if skip_free and not copy_all_blocks():
        try:
            with RawDeviceFile(device_path, writable=False) as dev:
                planned = copy_ranges(dev._aligned_read, dev_size, dev.sector)
        except PermissionError as e:
            raise FlashError(str(e)) from e
        except OSError:
            planned = [(0, dev_size)]       # the read below says what is wrong
        if sum(length for _o, length in planned) < dev_size:
            ranges = planned
    need = (sum(length for _o, length in ranges) if ranges is not None
            else dev_size)

    dest_dir = os.path.dirname(os.path.abspath(image_path)) or "."
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError as e:
        raise FlashError("Could not create the folder for the image:\n%s"
                         % e) from e
    try:
        free = shutil.disk_usage(dest_dir).free
    except OSError:
        free = None
    full_text = (
        "The card is %s but only %s is free in %s. A card image is a "
        "copy of the whole card, empty space included, so it needs the "
        "card's full size. Pick a location with more room."
        % (format_size(dev_size), format_size(free or 0), dest_dir))
    if free is not None and free < need:
        raise FlashError(
            full_text if ranges is None else
            "The card holds %s but only %s is free in %s. Pick a location "
            "with more room."
            % (format_size(need), format_size(free), dest_dir))

    if log is not None:
        log("Source card: %s (%s)" % (device_path, format_size(dev_size)),
            "info")
        log("Image: %s" % image_path, "info")
        if ranges is not None:
            log("Skipping the card's free space: %s of %s is in use, and "
                "only that is read." % (format_size(need),
                                        format_size(dev_size)), "info")

    part_path = image_path + ".part"
    read = 0
    card_map = None
    if on_card is not None:             # the picture of the card (PAD-2347)
        card_map = CardMap(dev_size, ranges, on_card, kind="save")
    try:
        with RawDeviceFile(device_path, writable=False) as dev, \
                open(part_path, "wb") as out:
            if card_map is not None:
                card_map.show()
            if ranges is not None:
                # Holes where the free space is.  A destination that cannot
                # keep holes (FAT32, exFAT, a share) gets a full-size file,
                # and needs the room for one.
                try:
                    holes = sparse_truncate(out, dev_size)
                except OSError as e:
                    raise FlashError(full_text) from e
                if not holes and free is not None and free < dev_size:
                    raise FlashError(full_text)
            # The card is read on a thread of its own, a few chunks ahead,
            # while this one writes the file (PAD-1577).
            # This app's own mark on the card stays on the card (PAD-2457).
            with _ReadAhead(ranges or [(0, dev_size)],
                            card_mark.blanking(dev._aligned_read),
                            _VERIFY_CHUNK) as chunks:
                for pos, buf in chunks:
                    if cancel is not None and cancel():
                        raise FlashCancelled(
                            "Read canceled after %d of %d bytes."
                            % (read, need))
                    if not buf:
                        break
                    if ranges is not None:
                        out.seek(pos)
                    out.write(buf)
                    read += len(buf)
                    if card_map is not None:
                        card_map.wrote(pos, len(buf))
                    if progress is not None:
                        progress(read, need, "Reading SD card…")
            out.flush()
            os.fsync(out.fileno())
    except PermissionError as e:
        # Same remedy as the flash side: a denied raw open is elevation
        # (or macOS Full Disk Access), not a broken card.
        _unlink_quiet(part_path)
        raise FlashError(str(e)) from e
    except (FlashCancelled, FlashError):
        _unlink_quiet(part_path)
        raise
    except OSError as e:
        _unlink_quiet(part_path)
        raise FlashError("Reading the card failed at byte %s: the card or "
                         "its reader reported an error (%s). Re-seat the card "
                         "(or its reader) and try again."
                         % (f"{read:,}", _card_error_detail(e))) from e

    if read < need:
        # The card stopped handing bytes back early — a short image would
        # look complete in Explorer and fail on the machine.
        _unlink_quiet(part_path)
        raise FlashError(
            "The card stopped responding after %s of %s. The image was not "
            "kept. Re-seat the card (or its reader) and try again."
            % (format_size(read), format_size(need)))

    try:
        os.replace(part_path, image_path)
    except OSError as e:
        _unlink_quiet(part_path)
        raise FlashError("Could not save the finished image to %s:\n%s"
                         % (image_path, e)) from e

    if progress is not None:
        progress(read, read, "Read complete")
    if log is not None:
        log("Read %s from %s into %s."
            % (format_size(read), device_path, image_path), "success")
    return read


def _unlink_quiet(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ============================================================ the menu-only write
#: The rootfs partition: MBR primary index 1, and the ONLY partition a menu
#: change touches.  The selector, its media and images.conf all live in p2
#: (mkmulticard's ``inject``), which is why "Apply to card" rewrites a card
#: image in seconds - and why writing that one partition onto a card the
#: image was already flashed from is a minute's work instead of an hour's.
_ROOTFS_INDEX = 1

#: How much of a partition is read to identify it: the ext4 superblock lives
#: at byte 1024 and carries the filesystem UUID, the block counts and the
#: checksum seed, so 4 KiB from the start tells two different games trees
#: apart with certainty.  A FAT boot sector is in the same 4 KiB.
_IDENT_BYTES = 4096

#: The partitions a menu write neither compares nor writes, because the
#: MACHINE owns what is in them and they differ from the image on any card
#: that has ever booted:
#:
#:   p1  /mnt/boot, and it is FAT.  A FAT filesystem is rewritten by being
#:       MOUNTED - the dirty flag in the boot sector, the FSInfo block - so
#:       its first bytes stop matching the image the moment the machine
#:       reads the kernel out of it.  This one cost a refusal on a card that
#:       WAS the right card (David: "why is the write failing? this is the
#:       exact raw image that I wrote onto the attached sd card").  It was
#:       only ever a cheap extra proof, and it proved nothing about which
#:       GAMES are on the card, which is the whole question.
#:   p5  /data - the settings, the NVRAM, the scores.
#:   p6  /dump - the logs.
#:
#: What is left is what cannot drift: the partition table and the EBR chain
#: (nothing rewrites those), and the ext4 superblock of every games tree,
#: which the machine mounts READ-ONLY and therefore never touches.
_MACHINE_OWNED = (1, 5, 6)


def _ext_identity(block):
    """WHAT IDENTIFIES AN ext2/3/4 FILESYSTEM, out of the first 4 KiB of it -
    or None when there is no superblock there.

    THE SUPERBLOCK CANNOT BE COMPARED BYTE FOR BYTE.  Most of it MOVES on a
    card that is being used for the thing it is for: the machine's fstab
    gives the games partitions ``pass 2``, so it runs e2fsck on them at every
    boot, and a check rewrites s_lastcheck, s_state and the mount count -
    read-only mount or not.  Comparing the raw block refused a card that WAS
    the right card (David, on his own: "still failed").

    So this takes only the fields that a filesystem is BORN with and never
    changes: the UUID (set once, at mkfs), its size in blocks and inodes,
    its block size, and its label.  Free counts, timestamps, mount counts
    and the clean/dirty state are all left out on purpose - none of them
    says anything about WHICH games are on the card, and every one of them
    moves.

    WHAT THIS DOES AND DOES NOT PROVE, plainly.  It proves the card holds
    the same FILESYSTEMS this image was built from, which is what catches
    the case that matters: a menu written over somebody else's card, naming
    games that are not there.  It does NOT tell two trees derived from the
    same original card apart - a Standard and an Orchestral cut of one
    Godzilla dump share a UUID, because both were copied from it rather than
    made fresh.  That residual case costs a menu whose labels name the wrong
    cut of the same game: visible the moment it boots, and nothing on the
    card is damaged, because the games are never written.  Weighed against
    refusing the right card - which a stricter check did, twice - that is
    the better failure."""
    if len(block) < 2048:
        return None
    sb = block[1024:2048]
    if sb[0x38:0x3A] != b"\x53\xef":               # s_magic, 0xEF53 LE
        return None
    return (sb[0x68:0x78],                          # s_uuid
            struct.unpack_from("<I", sb, 0x00)[0],  # s_inodes_count
            struct.unpack_from("<I", sb, 0x04)[0],  # s_blocks_count_lo
            struct.unpack_from("<I", sb, 0x14)[0],  # s_first_data_block
            struct.unpack_from("<I", sb, 0x18)[0],  # s_log_block_size
            sb[0x78:0x88])                          # s_volume_name


def _mbr_primaries(mbr):
    """``[(index, type, lba, sectors)]`` from a 512-byte MBR, empty if it is
    not one.  Kept here rather than borrowed from the Stern plugin: core does
    not import plugins, and this is six lines of a fixed on-disk format."""
    if len(mbr) < 512 or mbr[510:512] != b"\x55\xaa":
        return []
    out = []
    for i in range(4):
        e = mbr[446 + i * 16:446 + i * 16 + 16]
        ptype = e[4]
        lba, count = struct.unpack_from("<II", e, 8)
        if ptype and count:
            out.append((i, ptype, lba, count))
    return out


def _ebr_chain(read_at, ext_lba, sector=512, limit=64):
    """Walk the extended partition's EBR chain -> ``[(ebr_lba, type, start,
    count)]`` for the logicals, in card order (p5, p6, p7, ...).

    *read_at* reads one sector at an LBA.  ``limit`` is a cycle guard: a
    corrupt chain must not spin.
    """
    out = []
    cur, seen = ext_lba, set()
    while cur and cur not in seen and len(out) < limit:
        seen.add(cur)
        sec = read_at(cur)
        if len(sec) < 512 or sec[510:512] != b"\x55\xaa":
            break
        e0 = sec[446:462]
        if e0[4] and struct.unpack_from("<II", e0, 8)[1]:
            start, count = struct.unpack_from("<II", e0, 8)
            out.append((cur, e0[4], cur + start, count))
        e1 = sec[462:478]
        nxt = struct.unpack_from("<II", e1, 8)[0] if e1[4] else 0
        cur = (ext_lba + nxt) if nxt else 0
    return out


#: Two used stretches closer than this are copied as one: a gap this small
#: saves less than the extra seek and write call cost.
_COPY_MERGE_GAP = 1 << 20
_EXTENDED_TYPES = (0x05, 0x0F, 0x85)


def copy_all_blocks():
    """True when ``PAD_COPY_ALL_BLOCKS`` asks for every byte to be copied,
    free space included (the way before PAD-1576)."""
    return os.environ.get("PAD_COPY_ALL_BLOCKS", "") not in ("", "0")


def copy_ranges(read, total, sector=512, keep=()):
    """The parts of a card or card image worth copying -> sorted
    ``[(offset, length)]`` covering everything in ``[0, total)`` EXCEPT the
    blocks its ext filesystems call free (PAD-1576).

    *read(offset, length)* returns bytes of the card.  Everything that is
    not provably free is in the answer: the partition table, the EBR chain,
    the gaps between partitions, every partition that is not Linux, and
    every Linux partition :func:`ext4_used.fs_used_ranges` will not vouch
    for.  A card with no partition table is one range, the whole of it.
    *keep* are ranges copied whatever a filesystem says of them (the
    overlay of a flash).  Ranges start on a *sector* boundary and end on
    one or at *total*.
    """
    def read_at(lba):
        return read(lba * 512, 512)

    whole = [(0, total)]
    try:
        prim = _mbr_primaries(read_at(0))
        parts = []
        for _idx, ptype, lba, count in prim:
            if ptype in _EXTENDED_TYPES:
                parts += [(ls * 512, lc * 512)
                          for _e, lt, ls, lc in _ebr_chain(read_at, lba)
                          if lt == 0x83]
            elif ptype == 0x83:
                parts.append((lba * 512, count * 512))
        parts.sort()
        if any(a[0] + a[1] > b[0] for a, b in zip(parts, parts[1:])):
            return whole                    # overlapping partitions: no
        free = []
        for off, length in parts:
            if off + length > total:
                continue
            used = ext4_used.fs_used_ranges(
                lambda o, n, off=off: read(off + o, n), length)
            if used is None:
                continue
            free += [(off + o, n) for o, n in
                     ext4_used.complement(used, length)]
    except (OSError, struct.error, ValueError):
        return whole
    if not free:
        return whole
    out = []
    for off, length in ext4_used.complement(sorted(free), total) + list(keep):
        lo = (off // sector) * sector
        hi = min(total, -(-(off + length) // sector) * sector)
        out.append((lo, hi - lo))
    return ext4_used.merge_ranges(out, _COPY_MERGE_GAP)


def _image_copy_ranges(src, img_size, sector, overlay, log):
    """:func:`copy_ranges` of the open image *src* for a flash, or None for
    "all of it".  Says what is skipped."""
    if copy_all_blocks():
        return None

    def read(off, length):
        src.seek(off)
        return src.read(length)

    keep = [(overlay[0], len(overlay[1]))] if overlay is not None else []
    ranges = copy_ranges(read, img_size, sector, keep)
    used = sum(length for _o, length in ranges)
    if used >= img_size:
        return None
    if log is not None:
        log("Skipping the image's free space: %s of %s is in use, and only "
            "that is written and verified." % (format_size(used),
                                               format_size(img_size)), "info")
    return ranges


def menu_write_plan(image_path):
    """What a menu-only write would touch, off the IMAGE alone (no device).

    ``{"write": [(offset, length, what)], "prove": [(offset, length, what)],
    "sector": 512}`` - *write* is the rootfs partition, *prove* is every range
    that has to match on the card before a byte is written.

    THE PROOF IS THE WHOLE SAFETY ARGUMENT.  Writing one partition onto a
    card is only correct if the rest of the card is already the rest of this
    image, and the cheap way to know that is to compare the things that
    identify it AND CANNOT DRIFT: the MBR (the table and the disk
    signature), every EBR sector (the logical chain), and the ext4
    superblock of every GAMES tree - UUID, block counts and checksum seed,
    which two different builds never share, on partitions the machine mounts
    read-only and so never writes.

    EVERYTHING THE MACHINE OWNS IS LEFT OUT (see :data:`_MACHINE_OWNED`),
    and that is not a weakening: a range that differs on a card which IS the
    right card does not prove anything, it just refuses.  p1 is the trap -
    it is FAT, and FAT is rewritten by being mounted.
    """
    with open(image_path, "rb") as f:
        def read_at(lba):
            f.seek(lba * 512)
            return f.read(512)

        mbr = read_at(0)
        prim = _mbr_primaries(mbr)
        if not prim:
            raise FlashError(
                "%s does not start with a partition table, so there is no "
                "menu partition to write. Flash the whole image instead."
                % os.path.basename(image_path))
        rootfs = [p for p in prim if p[0] == _ROOTFS_INDEX]
        if not rootfs or rootfs[0][1] != 0x83:
            raise FlashError(
                "%s has no Linux rootfs as its second partition, so it is "
                "not a Stern card image. Flash the whole image instead."
                % os.path.basename(image_path))
        _i, _t, r_lba, r_count = rootfs[0]
        prove = [(0, 512, "the card's partition table", "bytes")]
        for idx, ptype, lba, _count in prim:
            if idx == _ROOTFS_INDEX:
                continue            # it is what we are about to overwrite
            if ptype == 0x0F:       # the extended container: walk its chain
                for n, (ebr, ltype, lstart, _lc) in enumerate(
                        _ebr_chain(read_at, lba)):
                    part = 5 + n
                    prove.append((ebr * 512, 512,
                                  "the card's p%d table entry" % part,
                                  "bytes"))
                    if ltype == 0x83 and part not in _MACHINE_OWNED:
                        # NAMED FOR WHAT IT IS TO A PERSON.  "p7's filesystem
                        # does not match" is true and useless; what it means
                        # is that the games on the card are not the games in
                        # this image, which is the one thing worth knowing.
                        prove.append((lstart * 512, _IDENT_BYTES,
                                      "the games on p%d" % part, "ext"))
                continue
            if (idx + 1) in _MACHINE_OWNED or ptype != 0x83:
                continue        # p1 is FAT and the machine writes it
            prove.append((lba * 512, _IDENT_BYTES,
                          "the games on p%d" % (idx + 1), "ext"))
    return {"write": [(r_lba * 512, r_count * 512, "the menu partition (p2)")],
            "prove": prove, "sector": 512}


def _ranges_match(dev, src, ranges, log=None):
    """Every range the same on the device and in the image?  -> (ok, what).

    TWO KINDS OF SAME.  A partition table or an EBR sector is compared BYTE
    FOR BYTE - nothing rewrites those.  A filesystem is compared by its
    IDENTITY (:func:`_ext_identity`), because a card that has been used has
    had its superblocks rewritten by e2fsck at boot, and refusing over a
    changed check-time is refusing the right card.

    Reads the DEVICE through the aligned reader, so a 4096-sector card is
    read the way it insists on being read."""
    dev_marks = card_mark.find(dev._aligned_read)
    src_marks = card_mark.find(_file_reader(src))
    for off, length, what, kind in ranges:
        want = _read_file_range(src, off, length)
        got = dev._aligned_read(off, len(want))[:len(want)]
        if kind == "ext":
            mine, theirs = _ext_identity(want), _ext_identity(got)
            same = mine is not None and mine == theirs
        else:
            # the table's sector can hold this app's mark (PAD-2457)
            same = (card_mark.blank(got, off, dev_marks)
                    == card_mark.blank(want, off, src_marks))
        if not same:
            return False, what
        if log is not None:
            log("  %s matches" % what, "info")
    return True, ""


def _read_file_range(f, off, length):
    f.seek(off)
    return f.read(length)


def menu_identity_digest(image_path):
    """WHAT A MENU-ONLY WRITE KNOWS AN IMAGE BY, as one hex digest: every
    byte :func:`menu_write_plan` proves a card against, read off the image.

    The app records it when a flash of the image finishes, so the flash
    dialog can tell an image some SD card already holds from one no card has
    had (PAD-145).  RAW BYTES, not :func:`_ext_identity`: it is the card's
    copy that drifts at boot, while the IMAGE's own superblocks change only
    when something writes that games tree - a rebuild, or an update syncing
    files into it - and either way no SD card has this image any more.  A
    menu change lives in p2, which is not proved, so it keeps the digest.

    Raises as :func:`menu_write_plan` does for an image with no menu
    partition to write."""
    plan = menu_write_plan(image_path)
    h = hashlib.sha256()
    with open(image_path, "rb") as f:
        for off, length, _what, _kind in plan["prove"]:
            h.update(struct.pack("<QI", off, length))
            h.update(_read_file_range(f, off, length))
    return h.hexdigest()


# ============================================================ keep the card's /data
#: The machine's own partition, p5 (/data): the first logical partition.
#: The game keeps its settings, audits and high-score table there, one store
#: per title (/data/nv/<title>), and the multi-boot menu's own stores
#: beside them (/data/nv.own).  71 MB on every Spike 2 card Stern ships,
#: 8, 16 and 32 GB alike - but at a different OFFSET on each size.
_DATA_INDEX = 5

#: Read into memory whole, so a card whose p5 is far bigger than any Stern
#: card's is refused rather than read: it is not a Spike 2 /data.
_DATA_MAX = 512 << 20


def data_partition(read_at):
    """``(offset, length)`` in bytes of the /data partition (p5) of a card
    or card image, or None when there is no Linux partition there.
    *read_at* reads one 512-byte sector at an LBA."""
    for _idx, ptype, lba, _count in _mbr_primaries(read_at(0)):
        if ptype != 0x0F:
            continue
        logicals = _ebr_chain(read_at, lba)
        if len(logicals) <= _DATA_INDEX - 5:
            return None
        _ebr, ltype, start, count = logicals[_DATA_INDEX - 5]
        if ltype != 0x83 or not count:
            return None
        return start * 512, count * 512
    return None


def _ext_fs_bytes(block):
    """How many bytes the ext filesystem whose first 2 KiB is *block* spans
    (block count x block size), or None when there is no superblock."""
    if len(block) < 2048:
        return None
    sb = block[1024:2048]
    if sb[0x38:0x3A] != b"\x53\xef":
        return None
    blocks = struct.unpack_from("<I", sb, 0x04)[0]
    return blocks * (1024 << struct.unpack_from("<I", sb, 0x18)[0])


def card_data_overlay(dev, image_path, log=None):
    """The card's own /data, as ``(offset, data)`` for
    :meth:`RawDeviceFile.copy_image_onto`: the bytes of the CARD's p5,
    placed where the IMAGE's p5 starts (PAD-736).

    WHERE IT GOES IS THE IMAGE'S p5, NOT THE CARD'S.  The flash writes the
    image's partition table, so after it p5 is wherever the image says - an
    8 GB image onto a card that had a 16 GB one moves it.  On the same
    layout the two are one place and the card's p5 is written with what is
    already on it.

    REFUSED BEFORE ANYTHING IS WRITTEN (:class:`FlashError`) when the card
    has no /data filesystem to keep (a blank card, a card from another
    brand), when the image has no p5 to put it in, or when the card's
    filesystem is bigger than the image's p5.  *dev* is the card, open."""
    def card_at(lba):
        return dev._aligned_read(lba * 512, 512)[:512]

    card = data_partition(card_at)
    fs = (_ext_fs_bytes(dev._aligned_read(card[0], 2048)[:2048])
          if card else None)
    if fs is None:
        raise FlashError(
            "This card has no settings, audits or high scores to keep: it "
            "has no Stern data partition. Nothing was written. Untick 'Keep "
            "the SD card's settings, audits and high scores' to write the "
            "image as it is.")
    with open(image_path, "rb") as f:
        def image_at(lba):
            f.seek(lba * 512)
            return f.read(512)
        mine = data_partition(image_at)
    if mine is None:
        raise FlashError(
            "%s has no data partition to put the card's settings in, so it "
            "is not a Spike 2 card image. Nothing was written. Untick 'Keep "
            "the SD card's settings, audits and high scores' to write it as "
            "it is." % os.path.basename(image_path))
    c_off, c_len = card
    i_off, i_len = mine
    if fs > i_len or fs > _DATA_MAX:
        raise FlashError(
            "The card's data partition (%s) is bigger than this image's (%s), "
            "so its settings, audits and high scores do not fit. Nothing was "
            "written." % (format_size(fs), format_size(i_len)))
    keep = min(c_len, i_len, _DATA_MAX)
    data = dev._aligned_read(c_off, keep)[:keep]
    if len(data) < fs:
        raise FlashError(
            "Could not read the card's data partition (%s of %s). Nothing was "
            "written." % (format_size(len(data)), format_size(fs)))
    if log is not None:
        log("Keeping the card's settings, audits and high scores: its data "
            "partition (%s) goes onto the card in place of the image's%s."
            % (format_size(len(data)),
               "" if c_off == i_off else
               " (this image puts it %s into the card, where the card had it "
               "%s in)" % (format_size(i_off), format_size(c_off))), "info")
    return i_off, data


def menu_read_ranges(read_at, dev_size):
    """The byte ranges the boot MENU needs off a card -> ``[(offset, length, what)]``:
    the partition table with the first two partitions (boot + rootfs: the selector, its
    images.conf, build.json, media.json and the media files), every EBR sector (the
    logical chain a card reader needs to see the layout), and the identity bytes of every
    games partition - exactly what :func:`menu_write_plan` proves, so a menu edited in an
    image made of these ranges can be written back to the very same card.  *read_at*
    reads one sector at an LBA."""
    mbr = read_at(0)
    prim = _mbr_primaries(mbr)
    if not prim:
        raise FlashError("The card does not start with a partition table, so it holds no "
                         "boot menu to read.")
    rootfs = [p for p in prim if p[0] == _ROOTFS_INDEX]
    if not rootfs or rootfs[0][1] != 0x83:
        raise FlashError("The card has no Linux rootfs as its second partition, so it is "
                         "not a Stern card.")
    _i, _t, r_lba, r_count = rootfs[0]
    end = min((r_lba + r_count) * 512, dev_size)
    ranges = [(0, end, "the partition table, the boot partition and the rootfs")]
    for idx, ptype, lba, _count in prim:
        if idx == _ROOTFS_INDEX:
            continue
        if ptype == 0x0F:
            for n, (ebr, ltype, lstart, _lc) in enumerate(_ebr_chain(read_at, lba)):
                part = 5 + n
                ranges.append((ebr * 512, 512, "the card's p%d table entry" % part))
                if ltype == 0x83 and part not in _MACHINE_OWNED:
                    ranges.append((lstart * 512, _IDENT_BYTES, "the identity of p%d" % part))
            continue
        if (idx + 1) in _MACHINE_OWNED or ptype != 0x83:
            continue
        ranges.append((lba * 512, _IDENT_BYTES, "the identity of p%d" % (idx + 1)))
    return [r for r in ranges if r[0] < dev_size]


def sparse_truncate(fileobj, size):
    """Grow *fileobj* to *size* and leave the part nobody writes as HOLES.
    True when the filesystem kept them, False when it could not.

    ON POSIX THERE IS NOTHING TO ARRANGE: extending a file past its end is
    sparse already, so this is one ``truncate`` and a True.

    ON WINDOWS IT TAKES TWO CALLS AND NEITHER IS THE OBVIOUS ONE.
    ``truncate`` is ``SetEndOfFile``, which ALLOCATES, so a menu image of a
    32 GB card read 364.9 MB off the card and then took 29.7 GiB of the
    user's TEMP directory - and nothing in the app noticed, because every
    size it printed was the number of bytes READ (measured 2026-09-09 on a
    32 GB card, reported by David: "confirm it's just copying over the 300
    ish MB instead of the 32GB").

    Marking the file sparse is NOT enough on its own - measured, both
    orders: the attribute changes what a hole is allowed to be, and NTFS
    still allocates the whole extent.  The hole has to be asked for, once,
    over the file, with FSCTL_SET_ZERO_DATA.  A later write allocates only
    the clusters it lands on, and everything else still reads as zeroes.

    Not fatal either way: a destination that cannot do sparse files (FAT32,
    exFAT, a network share) gives a bigger file, not a failed read."""
    if sys.platform != "win32":
        fileobj.truncate(size)
        return True
    ok = _win_fsctl(fileobj, _FSCTL_SET_SPARSE)
    if not ok or size <= 0:
        fileobj.truncate(size)
        return False if size > 0 else ok
    # PAD-1507: grown by writing the LAST byte, not by ``truncate``.  On a
    # sparse file SetEndOfFile still allocates the whole extent, and the
    # SET_ZERO_DATA below then has to free it again: 74-92 s for a 62 GB
    # Spike 3 card, measured, before a single byte of data was copied.  A
    # write past the end of a sparse file allocates only the cluster it
    # lands on, so the file is at full length at once and the hole below
    # costs nothing.
    fileobj.truncate(min(size, fileobj.seek(0, os.SEEK_END)))
    fileobj.seek(size - 1)
    fileobj.write(b"\0")
    fileobj.seek(0)
    return _win_fsctl(fileobj, _FSCTL_SET_ZERO_DATA,
                      _ZeroDataInformation(0, size)) and ok


def read_device_menu_to_image(device_path, image_path, *, log=None, progress=None,
                              cancel=None):
    """Read only what the boot MENU needs off *device_path* into *image_path*: a SPARSE
    image of the card's full size holding :func:`menu_read_ranges` - a few hundred MB
    instead of the whole card, so the Multi-boot tab can open the menu of the card in the
    reader (item 99: "load multi-boot menu from sd card").  The games trees are NOT in
    it: an inspect of the image reports the menu, the sources and the settings, and says
    the trees could not be read.  :func:`flash_menu_to_device` accepts the image as the
    source of a menu-only write, since every range it proves is here.  Returns the bytes
    read.  Built at ``<image_path>.part`` and renamed once complete."""
    dev_size = device_size(device_path)
    if not dev_size and os.path.isfile(device_path):
        dev_size = os.path.getsize(device_path)
    if not dev_size:
        raise FlashError(
            "Could not read the size of %s, so there is no way to know where its "
            "partitions end. Re-seat the card (or its reader) and try again." % device_path)
    dest_dir = os.path.dirname(os.path.abspath(image_path)) or "."
    try:
        os.makedirs(dest_dir, exist_ok=True)
    except OSError as e:
        raise FlashError("Could not create the folder for the image:\n%s" % e) from e
    part_path = image_path + ".part"
    read = 0
    try:
        with RawDeviceFile(device_path, writable=False) as dev, open(part_path, "wb") as out:
            def read_at(lba):
                return dev._aligned_read(lba * 512, 512)
            ranges = menu_read_ranges(read_at, dev_size)
            total = sum(length for _o, length, _w in ranges)
            if log is not None:
                log("Reading the boot menu off %s: %s of %s (the menu, not the games)"
                    % (device_path, format_size(total), format_size(dev_size)), "info")
            sparse_truncate(out, dev_size)
            spans = [(off, length) for off, length, _what in ranges]
            with _ReadAhead(spans, card_mark.blanking(dev._aligned_read),
                            _VERIFY_CHUNK) as chunks:
                for pos, buf in chunks:
                    if cancel is not None and cancel():
                        raise FlashCancelled("Read canceled after %d of %d bytes." % (read, total))
                    if not buf:
                        continue
                    out.seek(pos)
                    out.write(buf)
                    read += len(buf)
                    if progress is not None:
                        progress(read, total, "Reading the boot menu off the card\u2026")
            out.flush()
            os.fsync(out.fileno())
    except PermissionError as e:
        _unlink_quiet(part_path)
        raise FlashError(str(e)) from e
    except OSError as e:
        _unlink_quiet(part_path)
        raise FlashError("Reading the boot menu off the card failed after "
                         "%s: the card or its reader reported an error (%s). "
                         "Re-seat the card (or its reader) and try again."
                         % (format_size(read), _card_error_detail(e))) from e
    except BaseException:
        _unlink_quiet(part_path)
        raise
    os.replace(part_path, image_path)
    if log is not None:
        log("Menu image: %s (%s read)" % (image_path, format_size(read)), "info")
    return read


def flash_menu_to_device(image_path, device_path, *, log=None, progress=None,
                         cancel=None, verify=True, on_verify_start=None,
                         on_card=None, full_check=False):
    """Write ONLY the menu partition of *image_path* onto *device_path*.

    For the card you already flashed from this image and have since changed
    the MENU of - new titles, a different countdown, other sounds.  An Apply
    rewrites p2 of the image in seconds; this puts that one partition on the
    card, which is 350 MB rather than the whole image (David, watching a
    14.72 GB write crawl at 6 MB/s: "yes, build the menu-only write").

    IT REFUSES A CARD THAT IS NOT THAT CARD.  Every range
    :func:`menu_write_plan` calls for is compared first, and a single
    mismatch raises :class:`FlashError` naming what differed - writing one
    partition of an image onto a card holding a different one makes a card
    that boots a menu into games that are not there.

    It also LEAVES /data AND /dump ALONE, which a whole-image flash cannot:
    the machine's settings, its NVRAM and its scores stay as the machine
    left them.  Returns the bytes written.  With *full_check* (PAD-2457) the
    whole menu partition is read back, not only the parts that changed.
    """
    if not os.path.isfile(image_path):
        raise FlashError("Image file not found: %s" % image_path)
    refused = system_disk_refusal(device_path)
    if refused:
        raise FlashError(refused)
    plan = menu_write_plan(image_path)
    dev_size = device_size(device_path)
    need = max(off + length for off, length, _w in plan["write"])
    if dev_size is not None and dev_size < need:
        raise FlashError(
            "The card (%s) is smaller than this image's menu partition needs "
            "(%s). It cannot be the card this image was flashed onto."
            % (format_size(dev_size), format_size(need)))
    if log is not None:
        log("Menu-only write: checking that this card was flashed from %s"
            % os.path.basename(image_path), "info")
    card = {}
    card_map = None
    if on_card is not None:
        # the picture of the whole card (PAD-2347): the games are proven to be
        # there already, and only the menu's own part fills
        card_map = CardMap(os.path.getsize(image_path),
                           [(o, n) for o, n, _w in plan["write"]], on_card,
                           rest=THERE)
    try:
        with _disk_offline_for_write(device_path, log), \
                _locked_volumes(device_path, log):
            digests, fresh = [], []
            try:
                written = _flash_menu_plan(
                    image_path, device_path, plan, log=log, progress=progress,
                    cancel=cancel, digests=digests, card=card,
                    card_map=card_map, fresh=fresh, full_check=full_check)
                if verify:
                    if on_verify_start is not None:
                        on_verify_start()
                    due = digests if full_check else fresh
                    if card_map is not None:
                        card_map.start_check([(p, n) for p, n, _d in due])
                    trusted = card.get("trusted", 0)
                    _verify_menu_readback(
                        device_path, image_path, plan, log=log,
                        progress=progress, cancel=cancel, digests=due,
                        card_map=card_map, unread=trusted and _checked_note(
                            card.get("record"), fresh, trusted))
            except BaseException:
                if card.get("record") is not None:
                    card["record"].forget()
                raise
            # The card's record now has the menu's new chunks (PAD-1584).
            if card.get("record") is not None:
                _remember_written(
                    device_path, card["size"], digests, fresh,
                    old=card["record"],
                    verify=verify, trusted=card.get("trusted", 0),
                    written=[(o, n) for o, n, _w in plan["write"]])
    except PermissionError as e:
        raise FlashError(str(e)) from e
    except OSError as e:
        raise FlashError(_unwritable_card_text(e, menu=True)) from e
    if log is not None:
        log("Menu written: %s onto %s." % (format_size(written), device_path),
            "success")
    return written


def _flash_menu_plan(image_path, device_path, plan, *, log=None,
                     progress=None, cancel=None, digests=None, card=None,
                     card_map=None, fresh=None, full_check=False):
    """The write half of :func:`flash_menu_to_device`: prove the card, then
    put the plan's ranges on it.  Returns the bytes written.  *digests*, a
    list, gets each written chunk's ``(offset, length, digest)``
    (PAD-1583).  *card*, a dict, gets the card's ``size`` and its
    :class:`CardRecord` as ``record`` (PAD-1584): a chunk the card already
    holds is read, compared and left alone, and one the record trusts is not
    read either (PAD-2457; ``trusted`` has the bytes, *fresh* the chunks that
    were written)."""
    written = 0
    with open(image_path, "rb") as src:
        with RawDeviceFile(device_path, writable=True, flash=True) as dev:
            ok, what = _ranges_match(dev, src, plan["prove"], log=log)
            if not ok:
                raise FlashError(
                    "This card does not hold the images in %s: %s does "
                    "not match, so writing only the menu would leave a "
                    "menu pointing at games that are not there. Nothing "
                    "was written. Untick 'Only the boot menu' and write "
                    "the whole image - or put in the card this image was "
                    "flashed onto."
                    % (os.path.basename(image_path), what))
            if log is not None:
                log("This is that card. Writing the menu partition only "
                    "- /data and /dump (the machine's settings and "
                    "scores) are left as they are.", "info")
            if cancel is not None and cancel():
                raise FlashCancelled("Canceled before anything was "
                                     "written.")
            total = sum(length for _o, length, _w in plan["write"])
            rate = []
            marks, cuts = _image_marks_and_cuts(src, dev.sector)
            spans = card_mark.split([(off, length) for off, length, _w
                                     in plan["write"]], _FLASH_CHUNK, cuts)
            record = None if write_every_chunk() else \
                CardRecord.for_card(dev)
            if record is not None and full_check:
                record.safe = []
            if card is not None:
                card.update(size=dev.size, record=record)
            if card_map is not None:
                card_map.show()
            unchanged = trusted = 0
            _unmark_card(dev)
            read, hashes = _file_reader(src, marks=marks), {}
            if digests is not None or record is not None:
                read = _hashing_reader(read, hashes)
            with _ReadAhead(spans, read, _FLASH_CHUNK) as chunks:
                for pos, buf in chunks:
                    if cancel is not None and cancel():
                        raise FlashCancelled(
                            "Menu write canceled after %d of %d bytes - "
                            "the card's menu is half written and must be "
                            "written again." % (written, total))
                    if not buf:
                        continue
                    digest = hashes.pop(pos, None)
                    known = (record is not None
                             and record.trusts(pos, len(buf), digest))
                    held = known or _held_by_card(dev, pos, buf, digest,
                                                  record)
                    if held:
                        unchanged += len(buf)
                        trusted += len(buf) if known else 0
                    else:
                        dev.seek(pos)
                        dev.write(buf)
                        if fresh is not None:
                            fresh.append((pos, len(buf), digest))
                    if digests is not None:
                        digests.append((pos, len(buf), digest))
                    written += len(buf)
                    if card_map is not None:
                        card_map.wrote(pos, len(buf), held, unread=known)
                    if progress is not None:
                        progress(written, total,
                                 "Writing the boot menu onto the card\u2026"
                                 + _unchanged_note(unchanged)
                                 + _rate_note(rate, written, total))
            dev.flush()
            if card is not None:
                card["trusted"] = trusted
    return written


def _verify_menu_readback(device_path, image_path, plan, *, log=None,
                          progress=None, cancel=None, digests=None,
                          card_map=None, unread=None):
    """Read the menu partition back and confirm it matches the image.

    The same reasoning as the whole-image verify: a raw write has no other
    integrity check, and a card whose menu half landed boots into nothing.
    With *digests* (the write's own chunk hashes, PAD-1583) only the card
    is read.  *unread* is what to say when that was not all of it."""
    if log is not None:
        log("Verifying the menu partition (reading it back)\u2026", "info")
    total = sum(length for _o, length, _w in plan["write"])
    if digests is not None:
        total = sum(length for _p, length, _d in digests)
        _verify_card_digests(
            device_path, image_path, digests, total, progress=progress,
            cancel=cancel, desc="Verifying the boot menu\u2026",
            what="the menu partition", shown_at_checked=True,
            card_map=card_map,
            mismatch=lambda pos, _off: FlashError(_menu_mismatch_text(pos)))
        if log is not None:
            log(unread or "Menu verified: it matches the image byte-for-byte.",
                "success")
        return
    checked = 0
    rate = []
    with RawDeviceFile(device_path, writable=False) as dev, \
            open(image_path, "rb") as src:
        spans = [(off, length) for off, length, _w in plan["write"]]
        with _ReadAhead(spans, _file_reader(src), _VERIFY_CHUNK) as chunks:
            for pos, exp in chunks:
                if cancel is not None and cancel():
                    raise FlashCancelled(
                        "Verify canceled after %d of %d bytes." % (checked,
                                                                    total))
                if not exp:
                    continue
                got = _read_back(dev, pos, len(exp), total,
                                 "the menu partition", shown_at=checked)
                if got[:len(exp)] != exp:
                    raise FlashError(_menu_mismatch_text(pos))
                checked += len(exp)
                if card_map is not None:
                    card_map.checked(pos, len(exp))
                if progress is not None:
                    progress(checked, total, "Verifying the boot menu\u2026"
                             + _rate_note(rate, checked, total))
    if log is not None:
        log("Menu verified: it matches the image byte-for-byte.", "success")


def _menu_mismatch_text(pos):
    return ("The card does not match the image at byte %s of the menu "
            "partition - the write did not land. Try again, or write the "
            "whole image." % f"{pos:,}")


#: A card read that fails is tried this many more times, each on a fresh
#: handle after a short pause, before the card is given up on (PAD-1104).  A
#: USB reader that hiccups once in a 16 GB read-back passes; a card that will
#: not give the bytes back at all fails in a few seconds, with a message.
_READ_RETRIES = 2
_READ_RETRY_PAUSE_S = 1.0


def _card_error_detail(e):
    """What the card or reader said, in words a person can use.

    Windows' C runtime has an errno for only a few dozen Win32 errors and
    turns every other one - a bad sector, a CRC error, a reader that dropped
    off the bus - into EINVAL, 'Invalid argument' (PAD-1104: a 16.58 GB
    verify failed near its end and the app said just that)."""
    if (sys.platform == "win32" and getattr(e, "errno", None) == 22
            and not getattr(e, "winerror", None)):
        return "an error Windows reports only as 'Invalid argument'"
    return str(getattr(e, "strerror", None) or e)


def _unreadable_card_text(at, total, err, what="the card"):
    return (
        "%s could not be read back at %s of %s: the card or its reader "
        "reported an error (%s), %d tries running. The write cannot be "
        "trusted, so do NOT install this card on the machine. This is the "
        "card or the reader, not the image: flash again with a different "
        "card reader, or a different card. A worn-out or counterfeit card "
        "(one that claims more space than it really has, and writes very "
        "slowly) fails like this partway through a big image."
        % (what[:1].upper() + what[1:], format_size(at), format_size(total),
           _card_error_detail(err), _READ_RETRIES + 1))


def _read_back(dev, at, length, total, what="the card", shown_at=None):
    """``dev._aligned_read(at, length)``, tried again on a fresh handle when
    the card or reader fails it; :class:`FlashError` when every try fails.
    The message says how far through *total* it got: *shown_at*, else
    *at*."""
    err = None
    for attempt in range(_READ_RETRIES + 1):
        if attempt:
            time.sleep(_READ_RETRY_PAUSE_S)
            try:
                dev.reopen()
            except PermissionError:
                raise
            except OSError as e:
                err = e
                continue
        try:
            return dev._aligned_read(at, length)
        except PermissionError:
            raise
        except OSError as e:
            err = e
    raise FlashError(_unreadable_card_text(
        at if shown_at is None else shown_at, total, err, what)) from err


def _verify_flash_readback(device_path, image_path, img_size, *, log=None,
                           progress=None, cancel=None, overlay=None,
                           ranges=None, digests=None, card_map=None,
                           marks=(), unread=None):
    """Read the just-flashed card back and compare it to the source image.

    Raises :class:`FlashError` at the first mismatch (the card is bad -- a
    flaky write/card/reader); the caller must NOT let such a card reach the
    machine.  Honours ``cancel``.  *overlay* is what the write put in place
    of the image's bytes (:meth:`RawDeviceFile.copy_image_onto`), and is
    what the card must hold there.  *ranges* are the parts of the image
    that were written (:func:`copy_ranges`) and so the only parts compared.
    *digests* are the write's own chunk hashes
    (:meth:`RawDeviceFile.copy_image_onto`, PAD-1583): with them only the
    card is read, and the image only for a chunk that does not match.  They
    may be only some of the chunks (PAD-2457); *unread* is then what the log
    says in place of "every block".
    """
    if log is not None:
        log("Verifying the flashed card (reading it back)…", "info")
    spans = [(0, img_size)] if ranges is None else ranges
    total = sum(length for _o, length in spans)
    if digests is not None:
        total = sum(length for _p, length, _d in digests)
        _verify_card_digests(
            device_path, image_path, digests, total, progress=progress,
            cancel=cancel, desc="Verifying flashed card…", overlay=overlay,
            marks=marks,
            shown_total=img_size, card_map=card_map,
            mismatch=lambda pos, off: FlashError(
                _flash_mismatch_text(pos + off)))
    else:
        _verify_card_and_image(device_path, image_path, spans, total,
                               img_size, progress=progress, cancel=cancel,
                               overlay=overlay, card_map=card_map)
    if log is not None:
        log(unread if unread else
            "Card verified: it matches the image byte-for-byte."
            if ranges is None else
            "Card verified: every block in use matches the image.",
            "success")


def _flash_mismatch_text(at):
    return (
        "The card does not match the image after flashing "
        "(first difference at byte %s). The write didn't "
        "land correctly -- usually a flaky SD card or card "
        "reader. Flash again, or use a different card / "
        "reader. Do NOT install this card on the machine: a "
        "partially-written installer can fail with a SHELL "
        "ERROR or leave the machine unbootable." % f"{at:,}")


def _verify_card_digests(device_path, image_path, digests, total, *,
                         progress=None, cancel=None, desc, mismatch,
                         overlay=None, what="the card", shown_total=None,
                         shown_at_checked=False, card_map=None, marks=()):
    """Read back every chunk in *digests* ``[(offset, length, digest)]`` -
    what the write put on the card - and compare its hash (PAD-1583).

    Only the card is read: the image is opened just for a chunk that does
    not match, to find the first byte that differs, and ``mismatch(pos,
    off)`` (the chunk's offset, the byte within it) is the error raised.
    A failed card read says how far it got: *checked* of *total* with
    *shown_at_checked*, else the chunk's offset of *shown_total*."""
    checked = 0
    rate = []
    said = {"at": 0}

    def card_read(pos, n):
        return _read_back(dev, pos, n,
                          total if shown_total is None else shown_total,
                          what,
                          shown_at=said["at"] if shown_at_checked else None)
    # The card is read a chunk or two ahead on a thread of its own while
    # this one hashes the chunk before: the card never waits on the hash.
    # Each span is one chunk exactly as written, so the two lists pair up
    # (a short read is a mismatch, and stops the verify there).
    spans = [(pos, length) for pos, length, _d in digests]
    step = max((length for _p, length, _d in digests), default=1)
    with RawDeviceFile(device_path, writable=False) as dev, \
            _ReadAhead(spans, card_read, step) as chunks:
        for (pos, length, digest), (_at, got) in zip(digests, chunks):
            if cancel is not None and cancel():
                raise FlashCancelled(
                    "Verify canceled after %d of %d bytes." % (checked, total))
            if len(got) != length or _chunk_digest(got) != digest:
                with open(image_path, "rb") as src:
                    exp = _file_reader(src, overlay, marks)(pos, length)
                off = _first_difference(got, exp)
                if off >= min(len(got), len(exp)) and len(got) == len(exp):
                    # The card holds what the image holds NOW but not what
                    # was written: the image changed under the flash.  The
                    # card is still not what was written, so it fails.
                    off = 0
                raise mismatch(pos, off)
            checked += length
            said["at"] = checked
            if card_map is not None:
                card_map.checked(pos, length)
            if progress is not None:
                progress(checked, total,
                         desc + _rate_note(rate, checked, total))


def _verify_card_and_image(device_path, image_path, spans, total, img_size,
                           *, progress=None, cancel=None, overlay=None,
                           card_map=None):
    """The verify with no write hashes to go by: the card and the image are
    both read, chunk by chunk, and compared."""
    checked = 0
    rate = []
    with RawDeviceFile(device_path, writable=False) as dev, \
            open(image_path, "rb") as src:
        # The image is read on a thread of its own, a few chunks ahead,
        # while this one reads the card (PAD-1577).
        with _ReadAhead(spans, _file_reader(src, overlay),
                        _VERIFY_CHUNK) as chunks:
            for pos, exp in chunks:
                if cancel is not None and cancel():
                    raise FlashCancelled(
                        "Verify canceled after %d of %d bytes." % (
                            checked, total))
                if not exp:
                    continue
                got = _read_back(dev, pos, len(exp), img_size)
                if got != exp:
                    raise FlashError(_flash_mismatch_text(
                        pos + _first_difference(got, exp)))
                checked += len(exp)
                if card_map is not None:
                    card_map.checked(pos, len(exp))
                if progress is not None:
                    progress(checked, total, "Verifying flashed card…"
                             + _rate_note(rate, checked, total))
