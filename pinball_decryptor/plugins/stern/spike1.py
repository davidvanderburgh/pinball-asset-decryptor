"""Stern Spike 1 audio engine — plaintext master directory, raw-PCM bodies.

Spike 1 (2015-2016: WrestleMania, KISS, Whoa Nellie, Game of Thrones,
Spider-Man VE, Ghostbusters) is the DMD generation before Spike 2.  Its card
keeps the game's assets in ``<TITLE>/image.bin`` on an ext2 **logical**
partition, and — unlike Spike 2, whose master directory is consumed through
the firmware's keystream codec — everything here is plaintext:

* A 48-byte header block (``header2``) sits at the offset named by the u64 at
  file offset 0, or at a fixed flash page (0x120000 / 0x120038) on older
  builds whose front page ships erased (0xFF).  Layout::

      u64[0]=0   u64[1]=h2_off-1   u64[2]=build id   u64[3]=table offset
      u64[4]=file size - 5         u64[5]=checksum

* The pointer table is a run of ascending u64 file offsets, five consecutive
  slots per master record (handles 5i..5i+4 share record i).

* Each master record is a small tag stream: a 12-byte ``05`` header whose u32
  at +3 is the sound's duration in 1/7350 s ticks, then a body pointer inline
  at +12 and/or one per ``0a 00`` tag (multi-pointer records are layered
  music — each pointer is an independently playable track).

* A body is ``u32 frames, u16 channels, u16 divisor`` followed by
  ``2*channels*frames`` bytes of interleaved little-endian 16-bit PCM at
  ``44100/divisor`` Hz.  No compression, no cipher.

The model was verified byte-complete on all four available titles: the bodies
referenced this way tile 100.0% of the region between the index and the
master directory on WrestleMania LE 1.35, KISS LE 1.41, GOT LE 1.37 and
Ghostbusters LE 1.17 (a combined ~8.7 hours of audio), with every record's
tick length matching its primary body.

Extract writes one WAV per body — ``audio/idxNNNN.wav`` for a record's first
track, ``audio/idxNNNN-t2.wav`` (…-t3, …) for the extra layers.  Write is the
Spike 2 philosophy on easier terrain: fit the replacement to the slot's exact
frame count, loudness-match it to the original body (soft-limited, never hard
clipped), patch the PCM in place through the ext file→disk map, and refresh
the card's ``/spk/index/*.sidx`` record — the Spike 1 manifests use the same
FINF records and the same global HMAC key as Spike 2 (verified against the
stored digests on all four cards).
"""

import bisect
import contextlib
import os
import re
import struct
import tempfile
import time
import wave

from ...core import checksums, staged_changes
from ...core.extract_feed import NO_FEED
from ...core.longpath import ext as _lp
from . import sidx as sidx_mod
from .ext4 import Ext4Reader
from ...core import pad_temp

AVAILABLE = True

_TICK_HZ = 7350           # record length field unit: 1/7350 s (44100/6)
_BASE_RATE = 44100
_HDR_CANDIDATES = (0x120000, 0x120038)   # erased-front-page builds (WWE 1.35)

# Extracted WAV stem: "idx0021" (track 1) / "idx0021-t2" (track 2), possibly
# wrapped by a duration prefix and/or an Auto-transcribe rename — search, not
# match, exactly like the Spike 2 engine's idx token.
_IDX_RE = re.compile(r"\bidx0*(\d+)(?:-t(\d+))?", re.IGNORECASE)


class Spike1Error(Exception):
    pass


class Spike1Cancelled(Spike1Error):
    """The user cancelled — distinct from a real failure so pipelines can
    route it to the normal cancel path instead of an error dialog."""


# Master-directory tail sanity cap: the largest real Spike 1 master directory
# (WWE 1.35, 3810 records) is ~150 KB of table + ~250 KB of records.  A first
# table entry pointing anywhere that would make the "tail" bigger than this is
# a corrupt index, and materializing it would read GBs into RAM.
_MAX_MASTER_BYTES = 64 << 20
# A master record is at most a few hundred bytes (biggest observed: 96 + the
# multi-track WWE records at ~180); cap the slice so a corrupt bound can't
# materialize the rest of the file as one record.
_MAX_RECORD_BYTES = 0x10000


# --------------------------------------------------------------------------
# container parsing
# --------------------------------------------------------------------------
# All parsing goes through plain slicing (``m[a:b]``), never
# ``struct.unpack_from(m, off)`` — so the same code runs against an mmap of an
# extracted image.bin (Extract) AND against a lazily-read window view of the
# image still inside a card (Write), which only materializes the small index
# head and master-directory tail.

def _u64(m, off):
    return struct.unpack("<Q", m[off:off + 8])[0]


def _header2_ok(m, off, size):
    blk = m[off:off + 48]
    if len(blk) < 48:
        return False
    h2 = struct.unpack("<6Q", blk)
    return (h2[0] == 0 and h2[1] == off - 1
            and size - 64 <= h2[4] < size and off < h2[3] < size)


def find_header2(m, size=None):
    """Offset of the header2 block, or raise :class:`Spike1Error`."""
    size = len(m) if size is None else size
    if size < 0x200:
        raise Spike1Error("image.bin too small")
    h0 = _u64(m, 0)
    if h0 != 0xFFFFFFFFFFFFFFFF and 0 < h0 < 0x200000 \
            and _header2_ok(m, h0, size):
        return h0
    for cand in _HDR_CANDIDATES:
        if cand + 48 <= size and _header2_ok(m, cand, size):
            return cand
    raise Spike1Error("no Spike 1 header block found in image.bin")


def _body_header(m, off, hi):
    """``(frames, channels, divisor)`` if *off* holds a sane body header."""
    hdr = m[off:off + 8]
    if len(hdr) < 8 or off + 8 > hi:
        return None
    frames, ch, div = struct.unpack("<IHH", hdr)
    if frames > 0 and 1 <= ch <= 2 and div in (1, 2, 4) \
            and off + 8 + 2 * ch * frames <= hi:
        return frames, ch, div
    return None


def parse_master(m, size=None):
    """Parse the master directory of a Spike 1 ``image.bin``.

    Returns ``{"h2_off", "table_off", "md_start", "records"}`` where records
    is ``[{"idx", "off", "ticks", "tracks": [(body_off, frames, ch, div),…]}]``
    for every record that references at least one audio body (control records
    — the handful of tiny mask/dummy entries at the front of the directory —
    carry no body and are omitted).
    """
    size = len(m) if size is None else size
    h2_off = find_header2(m, size)
    table_off = _u64(m, h2_off + 0x18)

    # The table is a strictly-ascending run of u64 offsets into the master-
    # directory tail; it ends where the next structure's values break the
    # ascent.  Read it in one slice — it is at most a few hundred KB.
    first = _u64(m, table_off)
    # Every master record lives AFTER the index header (on real cards, in the
    # file's tail); a first entry at/below the header — notably 0 from a
    # zeroed table — would otherwise pass the ascent filter forever and make
    # the "records" span the whole multi-GB file.
    if not (table_off < first < size) or size - first > _MAX_MASTER_BYTES:
        raise Spike1Error("corrupt master pointer table "
                          "(first record at 0x%x)" % first)
    ptrs = []
    prev = 0
    pos = table_off
    while pos < size:
        chunk = m[pos:min(pos + 0x80000, size)]
        stopped = False
        for i in range(0, len(chunk) - 7, 8):
            v = struct.unpack_from("<Q", chunk, i)[0]
            if v < prev or v < first or v >= size or v % 8:
                stopped = True
                break
            ptrs.append(v)
            prev = v
        if stopped or len(chunk) < 0x80000:
            break
        pos += len(chunk) - (len(chunk) % 8)
    if not ptrs:
        raise Spike1Error("empty master pointer table")
    uniq = sorted(set(ptrs))
    md_start = uniq[0]
    bounds = uniq + [size]

    records = []
    for k, off in enumerate(uniq):
        rec = m[off:min(bounds[k + 1], off + _MAX_RECORD_BYTES)]
        if len(rec) < 7 or rec[0] != 0x05:
            continue
        ticks = struct.unpack_from("<I", rec, 3)[0]
        tracks = []
        # primary pointer inline at +12
        if len(rec) >= 20:
            v = struct.unpack_from("<Q", rec, 12)[0]
            if v % 8 == 0 and h2_off <= v < md_start:
                b = _body_header(m, v, md_start)
                if b:
                    tracks.append((v,) + b)
        # additional tracks behind `0a 00` tags
        j = 12
        while True:
            j = rec.find(b"\x0a\x00", j)
            if j < 0 or j + 10 > len(rec):
                break
            v = struct.unpack_from("<Q", rec, j + 2)[0]
            if v % 8 == 0 and h2_off <= v < md_start:
                b = _body_header(m, v, md_start)
                if b and (v,) + b not in tracks:
                    tracks.append((v,) + b)
            j += 2
        if tracks:
            records.append({"idx": k, "off": off, "ticks": ticks,
                            "tracks": tracks})
    return {"h2_off": h2_off, "table_off": table_off,
            "md_start": md_start, "records": records}


# --------------------------------------------------------------------------
# card access
# --------------------------------------------------------------------------

class _FileMap:
    """One file inside an ext partition, with O(log n) offset lookup.

    ``Ext4Reader.disk_ranges`` rebuilds the whole block map on every call —
    fine for one big mapping, quadratic for the thousands of small reads the
    master-directory parse does.  This builds the (merged) run list once.
    """

    def __init__(self, reader, node):
        self.reader = reader
        self.size = node["size"]
        bs = reader.block_size
        merged = []
        for log, phys, cnt in reader._runs(node):
            if merged and merged[-1][0] + merged[-1][2] == log \
                    and merged[-1][1] + merged[-1][2] == phys:
                merged[-1][2] += cnt
            else:
                merged.append([log, phys, cnt])
        self._runs = [(r[0] * bs, r[1] * bs, r[2] * bs) for r in merged]
        self._starts = [r[0] for r in self._runs]

    def ranges(self, off, length):
        """Absolute disk byte ranges ``[(disk_off, n), ...]`` backing
        ``[off, off+length)``."""
        out = []
        end = min(off + length, self.size)
        pos = off
        while pos < end:
            i = bisect.bisect_right(self._starts, pos) - 1
            if i < 0 or pos >= self._runs[i][0] + self._runs[i][2]:
                raise Spike1Error("offset 0x%x not allocated" % pos)
            lo, po, ln = self._runs[i]
            take = min(lo + ln - pos, end - pos)
            out.append((self.reader.base + po + (pos - lo), take))
            pos += take
        return out

    def read(self, f, off, length):
        out = bytearray()
        for disk, n in self.ranges(off, length):
            f.seek(disk)
            out += f.read(n)
        return bytes(out)


class _CardWindow:
    """Bytes-like view of an image.bin still inside a card.

    Serves the index head and master-directory tail from two eagerly-read
    buffers; anything in between (the body region — only ever probed for
    8-byte body headers) is read through the file map on demand.
    """

    def __init__(self, disk, fmap):
        self.disk = disk
        self.fmap = fmap
        self.size = fmap.size
        head_len = min(0x200000, self.size)
        self._head = fmap.read(disk, 0, head_len)
        # Find the header through the *window*, not the raw head bytes — a
        # header block or table straddling the head boundary is then served
        # by fall-through disk reads.  The tail sentinel makes every
        # past-the-head slice fall through until the real tail is read.
        self._tail_start = self.size
        self._tail = b""
        h2_off = find_header2(self, self.size)
        table_off = _u64(self, h2_off + 0x18)
        first = _u64(self, table_off)
        if not (table_off < first < self.size) \
                or self.size - first > _MAX_MASTER_BYTES:
            raise Spike1Error("corrupt master pointer table "
                              "(first record at 0x%x)" % first)
        self._tail_start = first
        self._tail = fmap.read(disk, first, self.size - first)

    def __len__(self):
        return self.size

    def __getitem__(self, sl):
        if isinstance(sl, int):
            return self[sl:sl + 1][0]
        start = sl.start or 0
        stop = self.size if sl.stop is None else min(sl.stop, self.size)
        if stop <= start:
            return b""
        if stop <= len(self._head):
            return self._head[start:stop]
        if start >= self._tail_start:
            ts = self._tail_start
            return self._tail[start - ts:stop - ts]
        return self.fmap.read(self.disk, start, stop - start)


def locate_assets(f, partitions):
    """Find the game-data directory across *partitions*.

    Returns ``(reader, game_dir, image_node, sidx_path, sidx_node)`` for the
    partition holding the largest ``<dir>/image.bin`` (the rootfs also carries
    a small ``spike_menu/image.bin``, which this skips by size).  *partitions*
    is ``[(byte_offset, byte_size), ...]``.
    """
    from . import spike1_early
    if spike1_early.on_early(partitions):  # parity: Stern's first Spike 1 card has no image.bin
        raise Spike1Error(spike1_early.NO_IMAGE_BIN)
    best = None
    for off, psize in partitions:
        try:
            reader = Ext4Reader(f, off, psize)
        except Exception:
            continue
        for path, _ino, node in reader.iter_regular_files(max_depth=3,
                                                          min_size=1):
            if path.endswith("/image.bin"):
                if best is None or node["size"] > best[2]["size"]:
                    best = (reader, path.rsplit("/", 2)[-2], node)
    if best is None:
        raise Spike1Error(
            "no <game>/image.bin found on any ext partition — "
            "not a Spike 1 game card?")
    reader, game_dir, node = best
    sidx_path, sidx_node = sidx_mod.find_sidx(reader)
    return reader, game_dir, node, sidx_path, sidx_node


def card_name(path):
    """``"Game of Thrones LE (Spike 1) 1.37"`` for a card image or the card in
    a reader, or ``""`` when no game is found on it.

    A card in a reader has no filename, so the name comes off the card: its
    game folder (``GOT_LE``) and the version in its validation list's name
    (``/spk/index/GOT_LE-1_37.sidx``).  Directory reads only.
    """
    from . import spike1_early
    from .formats import open_card, spike1_folder_title, spike1_linux_partitions
    from .games import SPIKE1_GAME_DB
    if spike1_early.is_early(path):
        return SPIKE1_GAME_DB[spike1_early.KEY]["display"]
    try:
        with open_card(path) as f:
            _r, game_dir, _n, sidx_path, _sn = locate_assets(
                f, spike1_linux_partitions(path))
    except (Spike1Error, OSError, ValueError):
        return ""
    title = spike1_folder_title(game_dir)
    stem = os.path.splitext(os.path.basename(sidx_path or ""))[0]
    version = stem.rpartition("-")[2] if "-" in stem else ""
    if version[:1].isdigit():
        title += " " + version.replace("_", ".")
    return title


# --------------------------------------------------------------------------
# WAV naming / parsing
# --------------------------------------------------------------------------

def wav_name(idx, track, frames=0, rate=_BASE_RATE, duration_names=False):
    stem = "idx%04d" % idx
    if track > 0:
        stem += "-t%d" % (track + 1)
    if duration_names and rate:
        total_ms = int(round(frames * 1000.0 / rate))
        m, rem = divmod(total_ms, 60000)
        s, ms = divmod(rem, 1000)
        stem = "%02dm%02ds%03d - %s" % (m, s, ms, stem)
    return stem + ".wav"


def parse_wav_stem(stem):
    """``(idx, track)`` from an extracted-WAV stem, or ``None``.

    Track is 0-based (``idx0021`` -> track 0, ``idx0021-t2`` -> track 1).
    Tolerates the duration prefix and Auto-transcribe / Music-ID renames the
    same way the Spike 2 engine does — the idx token can sit anywhere.
    """
    match = _IDX_RE.search(stem)
    if not match:
        return None
    idx = int(match.group(1))
    if match.group(2):
        track_no = int(match.group(2))
        # wav_name only ever emits -t2, -t3, …; a hand-typed -t0/-t1 has no
        # defined slot (t1 would collide with the bare name, t0 would index
        # the record's LAST track via -1), so refuse rather than guess.
        if track_no < 2:
            return None
        return idx, track_no - 1
    return idx, 0


# --------------------------------------------------------------------------
# extract
# --------------------------------------------------------------------------

def _write_wav_from(m, path, body_off, frames, ch, div, chunk=1 << 20):
    rate = _BASE_RATE // div
    total = 2 * ch * frames
    with wave.open(_lp(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        pos = body_off + 8
        left = total
        while left > 0:
            n = min(chunk, left)
            w.writeframes(m[pos:pos + n])
            pos += n
            left -= n


def _find_game_elf_node(reader, game_dir):
    """The inode of the game firmware ELF in ``<game_dir>/game``, or None."""
    want = "/" + game_dir + "/game"
    for path, _ino, node in reader.iter_regular_files(max_depth=3,
                                                      min_size=0x10000):
        if path.endswith(want) and reader.is_arm_elf(node):
            return node
    for path, _ino, node in reader.iter_regular_files(max_depth=4,
                                                      min_size=0x10000):
        if path.rsplit("/", 1)[-1] == "game" and reader.is_arm_elf(node):
            return node
    return None


def read_game_elf(image_path, partitions, open_disk=None):
    """The game ELF bytes from a Spike 1 card (for the operator-adjustment
    decoder — see :mod:`.spike1_adjustments`).

    The firmware ELF sits in the same ``<game>/`` directory as ``image.bin``
    (the audio blob), alongside a small top-level ``game`` symlink — so we
    take the ARM-ELF regular file in that directory.  *partitions* is the
    located ``[(byte_offset, byte_size), ...]`` list.
    """
    f = open_disk() if open_disk else open(_lp(image_path), "rb")
    try:
        reader, game_dir, _img, _sp, _sn = locate_assets(f, partitions)
        node = _find_game_elf_node(reader, game_dir)
        if node is None:
            raise Spike1Error("no game ELF found next to %s/image.bin"
                              % game_dir)
        return reader.read_file_bytes(node)
    finally:
        if open_disk is None:
            f.close()


def _refresh_sidx_record(disk, reader, fmap, key, sidx_path, sidx_node, log,
                         progress=None, total=0, check=None):
    """Recompute *key*'s digests in the card's ``.sidx`` from *fmap*'s live
    (patched) bytes.  A generalisation of :func:`_refresh_sidx`, which is the
    ``image.bin`` special case; this one refreshes any indexed file (the game
    ELF, for the settings-default patch)."""
    import hashlib
    import hmac as hmac_mod

    check = check or (lambda: False)
    recs, _crc, fmt = sidx_mod.parse_records(reader.read_file_bytes(sidx_node))
    if not recs or key not in recs:
        log("  ! %s carries no record for %s — sidx left untouched"
            % (os.path.basename(sidx_path or "sidx"), key))
        return False
    h = hmac_mod.new(sidx_mod.SIDX_KEY, digestmod=hashlib.sha1)
    md5 = hashlib.md5()
    pos = 0
    while pos < fmap.size:
        if check():
            raise Spike1Cancelled("cancelled")
        n = min(1 << 23, fmap.size - pos)
        buf = fmap.read(disk, pos, n)
        h.update(buf)
        md5.update(buf)
        pos += n
    field_writes = sidx_mod.record_field_writes(
        recs[key], h.digest(), md5.digest(), fmt)
    smap = _FileMap(reader, sidx_node)
    for rel_off, payload in field_writes:
        for disk_off, n in smap.ranges(rel_off, len(payload)):
            disk.seek(disk_off)
            disk.write(payload[:n])
            payload = payload[n:]
    disk.flush()
    log("Refreshed %s record in %s" % (key, sidx_path))
    return True


def write_game_elf_defaults(card_path, overrides_by_id, log=None, cancel=None,
                            ranges_by_id=None):
    """Patch operator-adjustment DEFAULTS into a Spike 1 card's game ELF,
    in place, and refresh the ELF's ``.sidx`` record.

    *overrides_by_id* is ``{adjustment_id: value}`` — each value is clamped to
    the adjustment's own min/max, or to its new one: *ranges_by_id*
    ``{adjustment_id: (min, max)}`` changes the lowest and highest value the
    machine's menu offers (PAD-750), patched beside the default.
    Mirrors the Spike 2
    :meth:`explorer.CardImage.write_adjustment_defaults` contract (patch the
    firmware's compiled defaults in place, then refresh the card's validation
    manifest), so the same Build hook can apply staged settings on either era.
    Returns the number of settings changed.
    """
    from .adjustments import resolve_overrides
    from .formats import spike1_linux_partitions
    from .spike1_adjustments import Spike1AdjustmentError, Spike1Adjustments

    log = log or (lambda *a, **k: None)
    check = cancel or (lambda: False)
    parts = spike1_linux_partitions(card_path)
    if not parts:
        raise Spike1Error("no ext partitions found in the card image")

    with open(_lp(card_path), "r+b") as disk:
        reader, game_dir, _img, sidx_path, sidx_node =             locate_assets(disk, parts)
        node = _find_game_elf_node(reader, game_dir)
        if node is None:
            raise Spike1Error("no game ELF found on the card")
        emap = _FileMap(reader, node)
        elf_bytes = emap.read(disk, 0, emap.size)
        adj = Spike1Adjustments(elf_bytes)

        def entry_of(idx):
            try:
                return adj.entry(int(idx))
            except (Spike1AdjustmentError, ValueError):
                return None
        # resolve_overrides keys by name; a Spike 1 id has no AD_ name to
        # gate on, so ``range_editable`` sees it by its numbers alone
        clean, ranges = resolve_overrides(
            entry_of, {int(k): v for k, v in overrides_by_id.items()},
            {int(k): v for k, v in (ranges_by_id or {}).items()})
        if not clean and not ranges:
            return 0

        def put(file_off, val):
            payload = struct.pack("<i", val)
            for disk_off, n in emap.ranges(file_off, 4):
                disk.seek(disk_off)
                disk.write(payload[:n])
                payload = payload[n:]

        # write only the changed 4-byte fields at their file offsets
        for idx, (lo, hi) in ranges.items():
            put(adj.field_file_offset(idx, "min"), lo)
            put(adj.field_file_offset(idx, "max"), hi)
            log("  adjustment 0x%02X range <- %d - %d" % (idx, lo, hi))
        for idx, val in clean.items():
            put(adj.default_file_offset(idx), val)
            log("  adjustment 0x%02X default <- %d" % (idx, val))
        disk.flush()

        if sidx_node is not None:
            _refresh_sidx_record(disk, reader, emap, "%s/game" % game_dir,
                                 sidx_path, sidx_node, log, check=check)
        else:
            log("  ! no /spk/index/*.sidx manifest found — the card's own "
                "validation may reject the modified firmware")
    return len(set(clean) | set(ranges))


def _program_path(game_dir):
    """The Text tab's path for the game program's rows (``/KISS_LE/game``)."""
    from .spike1_text import PROGRAM_NAME
    return "/%s/%s" % (game_dir, PROGRAM_NAME)


def extract_text(reader, game_dir, output_dir, log=None):
    """Write the game program's display text to ``text/strings.tsv`` (PAD-869,
    :mod:`.spike1_text`): one row per line, with its byte budget and whether
    longer text can be placed for it.  A replacement already typed for a line
    the program still has is kept (a re-extract never blanks the user's
    edits).  Returns the number of rows; never raises (a program that can't be
    read just extracts no text)."""
    from ...core import text_manifest
    from . import spike1_text
    from .engine import _program_modes_read
    log = log or (lambda *a, **k: None)
    try:
        node = _find_game_elf_node(reader, game_dir)
        if node is None:
            log("No game program found next to image.bin; no display text "
                "extracted.", "warning")
            return 0
        raw = reader.read_file_bytes(node)
        rows = spike1_text.scan(raw)
    except Exception as e:                          # noqa: BLE001
        log("Couldn't read the game program's display text (%s); text "
            "skipped." % e, "warning")
        return 0
    if not rows:
        return 0
    path = _program_path(game_dir)
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(output_dir) if r["replacement"]}
    except Exception:                               # noqa: BLE001
        kept = {}
    for r in rows:
        r["path"] = path
        r["replacement"] = kept.get((path, r["original"]), "")
    try:
        text_manifest.save(output_dir, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    from . import line_groups
    line_groups.keep(raw, output_dir, log)
    # Spike 1 has no mode scenes to read: mark the manifest read so the Text
    # tab doesn't go looking for a Spike 2 card behind it
    _program_modes_read(output_dir, era="spike1")
    n_grow = sum(1 for r in rows if r.get("grow"))
    log("Display text: %d line(s) of the game program in text/strings.tsv "
        "(%d can take longer text)." % (len(rows), n_grow))
    n_kept = sum(1 for r in rows if r["replacement"])
    if n_kept:
        log("Kept %d text edit(s) already in text/strings.tsv." % n_kept)
    return len(rows)


def _picture_layout(reader, game_dir):
    """The :class:`.spike1_images.Layout` the card's game program names."""
    from . import spike1_images
    node = _find_game_elf_node(reader, game_dir)
    if node is None:
        raise spike1_images.Spike1ImagesError(
            "no game program next to image.bin")
    return spike1_images.locate(reader.read_file_bytes(node))


def read_picture_art(image_path):
    """``(picture table, game program bytes, the picture part of image.bin,
    image.bin's size)`` of the card image *image_path* (PAD-2781)."""
    from . import spike1_images
    from .formats import open_card, spike1_linux_partitions
    with contextlib.closing(open_card(image_path)) as f:
        parts = [tuple(p[:2]) for p in spike1_linux_partitions(image_path)]
        reader, game_dir, node, _sp, _sn = locate_assets(f, parts)
        elf = reader.read_file_bytes(_find_game_elf_node(reader, game_dir))
        lay, imap = spike1_images.locate(elf), _FileMap(reader, node)
        end = spike1_images.art_extent(
            lambda o, n: imap.read(f, o, n), imap.size, lay)
        data = imap.read(f, 0, end)
        return spike1_images.read_table(data, lay), elf, data, imap.size


def extract_pictures(reader, game_dir, m, output_dir, log=None,
                     progress=None, check=None):
    """Write the DMD pictures of ``image.bin`` (*m*, its bytes) to PNGs
    (PAD-870, :mod:`.spike1_images`).  Returns its counts, or None when
    they can't be read (the sounds and text still are)."""
    from . import dot_anims, spike1_images
    log = log or (lambda *a, **k: None)
    try:
        lay = _picture_layout(reader, game_dir)
        end = spike1_images.art_extent(lambda o, n: m[o:o + n], len(m), lay)
        data = m[:end]
        counts = spike1_images.extract_all(
            data, lay, output_dir, log=log, progress=progress,
            cancel=check)
        try:
            # PAD-2781: which frames make one animation, and how fast it plays
            n, _paced = dot_anims.write_spike1(
                spike1_images.read_table(data, lay),
                reader.read_file_bytes(_find_game_elf_node(reader, game_dir)),
                output_dir)
            log("DMD animations: %d, each one's frames are listed together "
                "on Replace Images" % n)
        except Exception as e:                      # noqa: BLE001
            log("  ! The animations couldn't be told apart (%s); their "
                "frames are all there" % e, "warning")
        return counts
    except spike1_images.Spike1ImagesError as e:
        if check and check():
            return None
        log("  ! DMD pictures couldn't be read (%s) - left out" % e,
            "warning")
        return None


def extract_all(image_path, partitions, output_dir, log=None, progress=None,
                cancel=None, phase=None, open_disk=None, duration_names=False,
                do_text=True, do_images=True, feed=None):
    """Decode every Spike 1 sound to ``audio/idxNNNN[-tK].wav``, (with
    *do_text*) the game program's display text to ``text/strings.tsv``
    (:func:`extract_text`), and (with *do_images*) every DMD picture, font
    glyph and animation frame to a PNG (:func:`extract_pictures`).

    Mirrors the Spike 2 engine's contract: *partitions* is the
    ``[(byte_offset, byte_size), ...]`` list the pipeline located, *open_disk*
    optionally supplies the disk file object (the Direct-SD hook), and *phase*
    is called with the pipeline's phase index when decoding starts.  *feed*
    (:mod:`core.extract_feed`) hears about each file: the sounds are listed
    before any is written, and the pictures, seconds of work, go first.
    Returns ``{"sounds": n, "tracks": n, "seconds": float}``, plus
    ``"pictures"`` (:func:`.spike1_images.extract_all`'s counts, or None
    when they couldn't be read) when pictures were asked for.
    """
    from . import spike1_early
    if spike1_early.on_early(partitions):
        return spike1_early.extract_all(image_path, partitions, output_dir, log or (lambda *a, **k: None), progress,
                                        cancel, phase, open_disk, feed)
    import mmap
    import shutil

    from .formats import open_card

    log = log or (lambda *a, **k: None)
    check = cancel or (lambda: False)
    feed = feed or NO_FEED

    f = open_disk() if open_disk else open_card(image_path)
    tmp_dir = None
    try:
        reader, game_dir, image_node, _sp, _sn = locate_assets(f, partitions)
        log("Game folder: %s (image.bin %.1f MB)"
            % (game_dir, image_node["size"] / 1e6))
        feed.begin()
        since = time.time()
        if do_text:
            extract_text(reader, game_dir, output_dir, log)
            feed.landed_tree("text", final=True, since=since)
            feed.kind_done("text")

        # Stream image.bin out to a flat temp file first: the per-body reads
        # are random-access, and ext2's one-block runs make random access
        # through the reader quadratic.
        tmp_dir = pad_temp.mkdtemp(prefix="spike1_")
        flat = os.path.join(tmp_dir, "image.bin")
        log("Reading image.bin out of the card image…")

        def _copy_progress(cur, tot):
            # extract_file has no cancel hook, so the cancel check rides the
            # per-chunk progress callback — otherwise Stop is dead for the
            # whole GB-scale read-out.
            if check():
                raise Spike1Cancelled("cancelled")
            if progress:
                progress(cur, tot * 2, "Reading image.bin")

        try:
            reader.extract_file(image_node, flat, progress=_copy_progress)
        except Spike1Cancelled:
            return {"sounds": 0, "tracks": 0, "seconds": 0.0}
        if check():
            return {"sounds": 0, "tracks": 0, "seconds": 0.0}

        with open(flat, "rb") as ff:
            m = mmap.mmap(ff.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                master = parse_master(m)
                records = master["records"]
                n_tracks = sum(len(r["tracks"]) for r in records)
                log("Master directory: %d sounds, %d tracks"
                    % (len(records), n_tracks))
                audio_dir = os.path.join(output_dir, "audio")
                os.makedirs(audio_dir, exist_ok=True)
                done = 0
                seconds = 0.0
                total_size = image_node["size"]
                jobs = [("audio/" + wav_name(rec["idx"], t, track[1],
                                             _BASE_RATE // track[3],
                                             duration_names), track)
                        for rec in records
                        for t, track in enumerate(rec["tracks"])]
                feed.expect("audio", [
                    (rel, frames * div / _BASE_RATE, 44 + 2 * ch * frames)
                    for rel, (_off, frames, ch, div) in jobs])
                pictures = None
                if do_images and not check():
                    if phase:
                        phase(2)
                    since = time.time()
                    pictures = extract_pictures(
                        reader, game_dir, m, output_dir, log, progress,
                        check)
                    if not check():
                        feed.landed_tree("images", final=True, since=since)
                        feed.kind_done("images")
                if phase:
                    phase(3)
                for rel, (body_off, frames, ch, div) in feed.in_order(
                        jobs, lambda job: job[0]):
                    if check():
                        break
                    path = os.path.join(audio_dir, rel[len("audio/"):])
                    _write_wav_from(m, path + ".part", body_off, frames, ch,
                                    div)
                    os.replace(_lp(path + ".part"), _lp(path))
                    feed.landed(rel, final=True)
                    seconds += frames / (_BASE_RATE / div)
                    done += 1
                    if progress:
                        progress(
                            total_size
                            + done * total_size // max(n_tracks, 1),
                            total_size * 2,
                            "Decoding audio (%d/%d)" % (done, n_tracks))
                log("Decoded %d WAVs (%.1f minutes of audio)"
                    % (done, seconds / 60.0))
                result = {"sounds": len(records), "tracks": done,
                          "seconds": seconds}
                if do_images:
                    result["pictures"] = pictures
                return result
            finally:
                m.close()
    finally:
        f.close()
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# --------------------------------------------------------------------------
# write
# --------------------------------------------------------------------------

def _load_wav(path):
    """``(samples float32 [frames, ch], rate)`` from a PCM WAV."""
    import numpy as np
    try:
        with wave.open(_lp(path), "rb") as w:
            ch = w.getnchannels()
            width = w.getsampwidth()
            rate = w.getframerate()
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError, struct.error, OSError) as e:
        # e.g. a 32-bit-float editor export ("unknown format: 3") — surface
        # as the engine's own error so the Write can skip just this file.
        raise Spike1Error("not a readable PCM WAV (%s): %s"
                          % (os.path.basename(path), e))
    if ch < 1 or rate <= 0:
        raise Spike1Error("bad WAV header in %s" % os.path.basename(path))
    if width == 2:
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    elif width == 1:
        a = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
             - 128.0) * 256.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        a = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8)
             | (b[:, 2].astype(np.int32) << 16))
        a = ((a << 8) >> 16).astype(np.float32)   # sign-extend, 16-bit range
    else:
        raise Spike1Error("unsupported WAV sample width %d in %s"
                          % (width, os.path.basename(path)))
    return a.reshape(-1, ch), rate


def resampled_len(n, src_rate, dst_rate):
    """How many frames :func:`_resample` makes of *n*."""
    if src_rate == dst_rate or not n:
        return n
    return max(1, int(round(n * dst_rate / src_rate)))


def body_refs(master):
    """``{body offset: how many tracks of the card's sounds play it}``."""
    refs = {}
    for r in master["records"]:
        for t in r["tracks"]:
            refs[t[0]] = refs.get(t[0], 0) + 1
    return refs


def length_is_fixed(rec, track, refs):
    """Must a replacement for this *track* of *rec* keep the original's length?  Yes for one layer of a sound that plays
    several bodies at once (layered music: the layers must stay the same length to stay in time), and for a body two
    sounds share (both would change).  *refs*: :func:`body_refs`."""
    return len(rec["tracks"]) > 1 or refs.get(rec["tracks"][track][0], 0) > 1


def _resample(a, src_rate, dst_rate):
    import numpy as np
    if src_rate == dst_rate or not len(a):
        return a
    n_out = resampled_len(len(a), src_rate, dst_rate)
    x = np.arange(n_out, dtype=np.float64) * (src_rate / dst_rate)
    i0 = np.minimum(x.astype(np.int64), len(a) - 1)
    i1 = np.minimum(i0 + 1, len(a) - 1)
    frac = (x - i0)[:, None].astype(np.float32)
    return a[i0] * (1.0 - frac) + a[i1] * frac


def _mix_channels(a, ch):
    import numpy as np
    if a.shape[1] == ch:
        return a
    if ch == 1:
        return a.mean(axis=1, keepdims=True)
    return np.repeat(a[:, :1], ch, axis=1)


def _fit_frames(a, frames):
    """Trim/pad to exactly *frames*, with a short edge fade at any cut."""
    import numpy as np
    fade = min(220, frames)      # 5 ms at 44.1 kHz
    if len(a) > frames:
        a = a[:frames].copy()
        if fade:
            a[-fade:] *= np.linspace(1.0, 0.0, fade,
                                     dtype=np.float32)[:, None]
    elif len(a) < frames:
        pad = np.zeros((frames - len(a), a.shape[1]), dtype=np.float32)
        a = np.concatenate([a, pad])
    return a


# Loudness-match tuning, mirroring the Spike 2 engine's semantics (see
# engine.py's _MATCH_* block): the same Advanced-audio-options environment
# levers steer both generations' builds.
_MATCH_MAX_GAIN = 20.0         # absolute bound — never amplify a whisper 20x+
_MATCH_MIN_ORIG_PEAK = 0.02    # orig quieter than 2% of range: not a reference
_MATCH_GAIN_DB_MAX = 12.0      # user offset clamp (build-wide + per-clip)


def _level_how(log=None):
    """How the build levels a replacement (Advanced audio options):
    ``core.audio_balance``'s MATCH, FULL or OWN.  *log*, when given, is told
    when it is not the default match."""
    from ...core import audio_balance as AB
    how = AB.how_from_env()
    if log and how != AB.MATCH:
        log("Replacement loudness: normalized to full scale (Advanced audio "
            "options)" if how == AB.FULL else
            "Loudness match: off, each replacement keeps its own level "
            "(Advanced audio options)")
    return how


def _build_gain_db():
    """Build-wide loudness offset (`PAD_STERN_MATCH_GAIN_DB`), clamped."""
    try:
        ov = float(os.environ.get("PAD_STERN_MATCH_GAIN_DB", ""))
    except ValueError:
        return 0.0
    return max(min(ov, _MATCH_GAIN_DB_MAX), -_MATCH_GAIN_DB_MAX)


def _match_level(rep, orig, extra_db=0.0, how="match", rate=_BASE_RATE):
    """Gain *rep* (float, frames x channels) to *orig*'s loudness (+
    *extra_db*), soft-limiting the peaks instead of hard-clipping or backing
    the whole gain off.

    Loudness is the ear's (BS.1770, the Spike 2 engine's ``_loudness``), not
    plain RMS: RMS counts bass at full weight and so left full-range music
    several dB quieter than the stock song it replaced (PAD-1772).  When the
    limiter has to fold peaks down it also takes loudness off, so the result
    is measured and driven up again until it lands on target (bounded, as in
    the Spike 2 engine).  A sound too quiet for the meter's gate falls back to
    the plain RMS match.

    *how* is :func:`_level_how`'s: ``"full"`` normalizes to the ceiling the
    Spike 2 build does (PAD-2486), a cut from there plain and a boost
    soft-limited; ``"own"`` applies only the dB offset.  A near-silent original is no reference — the
    replacement keeps its own level rather than being crushed to silence or
    amplified into its noise floor (mirrors the Spike 2 engine).
    """
    import numpy as np
    from .engine import _drive_to_loudness, _loudness
    limit = 32767.0
    knee = 0.89 * limit
    off = 10.0 ** (extra_db / 20.0)
    rep = np.asarray(rep, np.float64)

    def drive(gain):
        out = rep * gain
        mag = np.abs(out)
        over = mag > knee
        if over.any():
            soft = knee + (limit - knee) * np.tanh((mag[over] - knee)
                                                   / (limit - knee))
            out[over] = np.sign(out[over]) * soft
        return np.clip(out, -limit, limit)

    if how == "full":
        from ...core.audio_balance import CEILING_DB
        r_peak = float(np.max(np.abs(rep))) if len(rep) else 0.0
        if r_peak <= 0.0:
            return rep
        gain = 10.0 ** (CEILING_DB / 20.0) * limit / r_peak
        return drive(gain * off) if extra_db > 0 else rep * (gain * off)
    if how == "match" and len(rep) and len(orig):
        orig = np.asarray(orig, np.float64)
        o_peak = float(np.max(np.abs(orig)))
        r_peak = float(np.max(np.abs(rep)))
        if o_peak >= _MATCH_MIN_ORIG_PEAK * limit and r_peak > 1.0:
            lo = _loudness(orig, limit, np, fs=float(rate))
            la = _loudness(rep, limit, np, fs=float(rate))
            if lo is not None and la is not None:
                return _drive_to_loudness(rep, drive, lo + extra_db, la, off,
                                          r_peak, knee, limit, np)
            r_rms = float(np.sqrt(np.mean(np.square(rep))))
            o_rms = float(np.sqrt(np.mean(np.square(orig))))
            if r_rms > 1.0 and o_rms > 0.0:
                return drive(min(o_rms / r_rms, _MATCH_MAX_GAIN) * off)
    return drive(off)


def _select_changed_wavs(assets_dir, log):
    """``{(idx, track): abs_path}`` for every audio WAV changed vs baseline.

    Same rules as the Spike 2 engine: a WAV counts when its md5 differs from
    the ``.checksums.md5`` baseline; a WAV missing from the baseline (renamed
    or hand-added after extract) is treated as changed.
    """
    baseline = checksums.read_checksums(assets_dir)
    out = {}
    audio_dir = os.path.join(assets_dir, "audio")
    if not os.path.isdir(audio_dir):
        return out
    for fn in sorted(os.listdir(audio_dir)):
        if not fn.lower().endswith(".wav") or ".stage." in fn:
            continue
        parsed = parse_wav_stem(os.path.splitext(fn)[0])
        if parsed is None:
            continue
        abs_path = os.path.join(audio_dir, fn)
        base_md5 = baseline.get("audio/" + fn)
        changed = (base_md5 is None
                   or checksums.md5_file(abs_path) != base_md5)
        if changed:
            if parsed in out:
                log("  note: %s and %s map to the same sound; using %s"
                    % (os.path.basename(out[parsed]), fn,
                       os.path.basename(out[parsed])))
            else:
                out[parsed] = abs_path
    return out


def _slot_gains(assets_dir):
    """``{(idx, track): dB}`` from the staged-changes per-clip level boxes."""
    data = staged_changes.load(assets_dir)
    out = {}
    for rel, db in (data.get("audio_levels") or {}).items():
        parsed = parse_wav_stem(os.path.splitext(os.path.basename(rel))[0])
        if parsed is None:
            continue
        try:
            out[parsed] = float(db)
        except (TypeError, ValueError):
            pass
    return out


def write_image(original_path, assets_dir, output_path, log=None,
                progress=None, cancel=None, phase=None, video_mode=False):
    """Copy *original_path* to *output_path* and patch the changed sounds,
    the edited display text (``text/strings.tsv``, PAD-869) and the edited
    DMD pictures (PAD-870, :mod:`.spike1_images`) in.

    Returns ``{"audio": n_patched, "text": n_strings, "images": n_pictures,
    "skipped": [names]}``.  Raises
    :class:`Spike1Cancelled` on cancel and :class:`Spike1Error` on a
    card/asset mismatch; either way the partial output file is removed —
    a multi-GB unpatched copy must not be left looking like a build.
    """
    log = log or (lambda *a, **k: None)
    from . import spike1_early
    if spike1_early.is_early(original_path):
        return spike1_early.write_image(original_path, assets_dir, output_path, log, progress, cancel, phase, video_mode)

    changed = _select_changed_wavs(assets_dir, log)
    gains = _slot_gains(assets_dir)
    text_edits = _text_edits(assets_dir)
    from . import spike1_images
    pictures = spike1_images.changed_pngs(assets_dir, log)
    log("Changed sounds: %d" % len(changed))
    if text_edits:
        log("Edited display text: %d line(s)" % len(text_edits))
    if pictures:
        log("Changed DMD pictures: %d" % len(pictures))
    if not changed and not text_edits and not pictures and not video_mode:
        log("  ! no changed audio WAVs or pictures vs the extract baseline "
            "and no edited text — the build will be an unmodified copy of "
            "the original image", "warning")

    grow = _grow_check(assets_dir)
    _check_card(original_path, assets_dir, changed, grow, video_mode, log)

    # Everything from the copy on owns the output file: on cancel or error
    # remove it, so no multi-GB partial/unpatched copy is left looking like
    # a finished build.  (Before the copy nothing has been written, so an
    # early failure must NOT delete a pre-existing build at that path.)
    try:
        return _write_image_inner(original_path, output_path, changed, gains,
                                  log, progress, cancel, phase, text_edits,
                                  pictures, grow=grow, assets_dir=assets_dir)
    except BaseException:
        try:
            os.remove(_lp(output_path))
        except OSError:
            pass
        raise


def _check_card(card, assets_dir, changed, grow, modes, log):
    """PAD-2515: refuse a card of another game, or one the build does not fit, before it is copied."""
    from . import spike1_room as R
    why = R.check(card, assets_dir, R.staged_sounds(changed, grow), modes=modes)
    if why and R.too_big(why) and not R.can_grow():
        # nothing can go on longer here, so nothing is too big
        log("  note: this computer can't add longer sounds to a card, so they are cut to the original's length")
        return
    if why:
        raise Spike1Error(why)


def _grow_check(assets_dir):
    """PAD-2161: ``wav_path -> bool``, does this replacement play at its own
    length?  Yes unless the project ticks "Cut to the original's length" for
    it (or for every sound), or ``PAD_STERN_AUDIO_GROW=0`` turns growing off
    for the build, which gives ``None``: every replacement fitted as before."""
    if os.environ.get("PAD_STERN_AUDIO_GROW") == "0":
        return None
    from ...core import audio_cut
    cut = audio_cut.cut_check(assets_dir)
    return lambda p: not cut(os.path.relpath(p, assets_dir))


def _text_edits(assets_dir):
    """``{original: replacement}`` of the project's edited game-program
    lines (manifest form: :func:`.progtext.plan_writes` reads it)."""
    from ...core import text_manifest
    from .spike1_text import PROGRAM_NAME
    out = {}
    try:
        changed = text_manifest.changed(assets_dir)
    except Exception:                               # noqa: BLE001
        return out
    for path, pairs in changed.items():
        if path.rsplit("/", 1)[-1] == PROGRAM_NAME:
            out.update(pairs)
    return out


def _write_text(disk, reader, game_dir, sidx_path, sidx_node, edits, log,
                check):
    """Patch *edits* into the card's game program in place and refresh its
    ``.sidx`` record; returns the number of lines changed."""
    from . import spike1_text
    node = _find_game_elf_node(reader, game_dir)
    if node is None:
        log("  ! no game program found on the card — %d text edit(s) "
            "skipped" % len(edits), "warning")
        return 0
    emap = _FileMap(reader, node)
    raw = emap.read(disk, 0, emap.size)
    writes, n = spike1_text.plan(raw, edits, log)
    if not writes:
        return 0
    for file_off, payload in writes:
        for disk_off, nbytes in emap.ranges(file_off, len(payload)):
            disk.seek(disk_off)
            disk.write(payload[:nbytes])
            payload = payload[nbytes:]
    disk.flush()
    if sidx_node is not None:
        _refresh_sidx_record(disk, reader, emap, "%s/game" % game_dir,
                             sidx_path, sidx_node, log, check=check)
    else:
        log("  ! no /spk/index/*.sidx manifest found — the card's own "
            "validation may reject the modified game program")
    return n


def _write_image_inner(original_path, output_path, changed, gains, log,
                       progress, cancel, phase, text_edits=None,
                       pictures=None, grow=None, assets_dir=None):
    import numpy as np
    from .formats import spike1_linux_partitions

    check = cancel or (lambda: False)

    build_db = _build_gain_db()
    how = _level_how(log)
    if build_db:
        log("Build-wide loudness offset: %+.1f dB" % build_db)
    preview_dir = os.environ.get("PAD_STERN_PREVIEW_DIR")

    # ---- copy original -> output --------------------------------------
    total = os.path.getsize(_lp(original_path))
    with open(_lp(original_path), "rb") as src, \
            open(_lp(output_path), "wb") as dst:
        copied = 0
        while True:
            if check():
                raise Spike1Cancelled("cancelled")
            buf = src.read(1 << 23)
            if not buf:
                break
            dst.write(buf)
            copied += len(buf)
            if progress:
                progress(copied, total * 2, "Copying card image")

    from . import spike1_carry
    spike1_carry.clear(output_path, log)                # PAD-2533: an earlier build's project for PAD
    parts = spike1_linux_partitions(output_path)
    if not parts:
        raise Spike1Error("no ext partitions found in the card image")

    with open(_lp(output_path), "r+b") as disk:
        reader, game_dir, image_node, sidx_path, sidx_node = \
            locate_assets(disk, parts)
        imap = _FileMap(reader, image_node)
        master = parse_master(_CardWindow(disk, imap), imap.size)
        records = {r["idx"]: r for r in master["records"]}
        if phase:
            phase(2)

        # ---- encode + collect patches ---------------------------------
        writes = []          # [(disk_offset, bytes)]
        body_seen = {}       # body_off -> idx that patched it
        longer = []          # PAD-2161: bodies that go in at their own length
        refs = body_refs(master)
        patched = 0
        skipped = []
        items = sorted(changed.items())
        for n, ((idx, track), wav_path) in enumerate(items):
            if check():
                raise Spike1Cancelled("cancelled")
            name = os.path.basename(wav_path)
            rec = records.get(idx)
            if rec is None or track >= len(rec["tracks"]):
                skipped.append(name)
                log("  ! %s: no such sound on this card — skipped" % name)
                continue
            body_off, frames, ch, div = rec["tracks"][track]
            rate = _BASE_RATE // div
            if body_off in body_seen:
                log("  ! %s shares its audio body with idx%04d, which was "
                    "already patched — skipped" % (name, body_seen[body_off]))
                skipped.append(name)
                continue

            try:
                rep, rep_rate = _load_wav(wav_path)
                rep = _mix_channels(_resample(rep, rep_rate, rate), ch)
                # PAD-2161: a replacement plays at its own length unless the
                # project cuts it or the card needs it kept.
                own = (grow is not None and len(rep) != frames
                       and grow(wav_path))
                if own and length_is_fixed(rec, track, refs):
                    log("  note: %s keeps the original's length: it is one "
                        "layer of a sound that plays several at once, or "
                        "another sound uses the same audio" % name)
                    own = False
                if not own:
                    rep = _fit_frames(rep, frames)

                orig_raw = imap.read(disk, body_off + 8, 2 * ch * frames)
                orig = np.frombuffer(orig_raw, dtype="<i2") \
                    .astype(np.float32).reshape(-1, ch)
                if how == "match" and not orig.any():
                    log("  note: %s replaces a silent slot — the original "
                        "gives no level reference, keeping the replacement's "
                        "own level" % name)
                total_db = max(min(build_db + gains.get((idx, track), 0.0),
                                   _MATCH_GAIN_DB_MAX), -_MATCH_GAIN_DB_MAX)
                rep = _match_level(rep, orig, total_db, how=how, rate=rate)
            except Spike1Cancelled:
                raise
            except Exception as e:
                # One unreadable replacement must not abort the other
                # patches: skip it, keep its slot stock.
                skipped.append(name)
                log("  ! %s could not be encoded (%s) — skipped, the slot "
                    "keeps its original sound" % (name, e), "warning")
                continue

            body = np.rint(rep).astype("<i2").tobytes()
            _write_preview(preview_dir, idx, track, body, ch, rate, log)
            nf = len(rep)
            if own and nf > frames:
                # Longer: a new body, added to image.bin after the Write's
                # in-place patches (_grow_image_bin).  The fitted body is
                # kept in case the card has no room for it.
                longer.append({
                    "idx": idx, "track": track, "rec": rec, "name": name,
                    "body_off": body_off, "frames": frames, "nf": nf,
                    "ch": ch, "div": div, "pcm": body,
                    "fit": np.rint(_fit_frames(rep, frames)).astype(
                        "<i2").tobytes()})
                body_seen[body_off] = idx
                patched += 1
                log("  idx%04d%s <- %s (%.1f s, the original is %.1f s; "
                    "%dch, %d Hz)" % (idx, "-t%d" % (track + 1) if track
                                      else "", name, nf / float(rate),
                                      frames / float(rate), ch, rate))
                continue
            if own:
                # Shorter: in place, with the body's frame count and the
                # record's length cut to it.
                for file_off, payload in (
                        (body_off, struct.pack("<I", nf)),
                        (rec["off"] + 3, struct.pack(
                            "<I", _new_ticks(rec["ticks"], frames, nf,
                                             div)))):
                    for disk_off, nbytes in imap.ranges(file_off,
                                                        len(payload)):
                        writes.append((disk_off, payload[:nbytes]))
                        payload = payload[nbytes:]
            for disk_off, nbytes in imap.ranges(body_off + 8, len(body)):
                writes.append((disk_off, body[:nbytes]))
                body = body[nbytes:]
            body_seen[body_off] = idx
            patched += 1
            log("  idx%04d%s <- %s (%d frames, %dch, %d Hz)"
                % (idx, "-t%d" % (track + 1) if track else "",
                   name, nf, ch, rate))
            if progress:
                progress(total + (n + 1) * total // (2 * max(len(items), 1)),
                         total * 2, "Encoding audio")

        if phase:
            phase(3)

        # ---- DMD pictures (PAD-870) ------------------------------------
        n_images = 0
        if pictures:
            n_images, skipped_pics = _picture_writes(
                disk, reader, game_dir, imap, pictures, writes, log, check)
            skipped += skipped_pics

        # ---- apply ----------------------------------------------------
        for disk_off, buf in writes:
            disk.seek(disk_off)
            disk.write(buf)
        disk.flush()

        # ---- refresh the card's own validation manifest ---------------
        # (after the longer sounds go in, when there are any: they change
        # image.bin's size and digests again)
        own = _page_sounds(assets_dir, disk, reader, game_dir, imap, master,
                           longer, log)
        if (patched or n_images) and sidx_node is not None \
                and not longer and not own:
            _refresh_sidx(disk, reader, imap, game_dir, sidx_path,
                          sidx_node, log, progress, total, check)
        elif patched or n_images:
            if sidx_node is None:
                log("  ! no /spk/index/*.sidx manifest found — the card's "
                    "own validation may reject the modified image")

        n_text = 0
        if text_edits:
            n_text = _write_text(disk, reader, game_dir, sidx_path,
                                 sidx_node, text_edits, log, check)

    if longer or own:
        grown = _grow_image_bin(output_path, parts, master, longer, log, check,
                                own)
        if not grown and own and longer:
            grown = _grow_image_bin(output_path, parts, master, longer, log,
                                    check)
        with open(_lp(output_path), "r+b") as disk:
            reader, game_dir, image_node, sidx_path, sidx_node = \
                locate_assets(disk, parts)
            imap = _FileMap(reader, image_node)
            if not grown:
                # No room (or no way to grow a file here): every longer
                # sound goes in fitted to its original, as Write always did.
                for p in longer:
                    for disk_off, nbytes in imap.ranges(p["body_off"] + 8,
                                                        len(p["fit"])):
                        disk.seek(disk_off)
                        disk.write(p["fit"][:nbytes])
                        p["fit"] = p["fit"][nbytes:]
                    log("  idx%04d%s: cut to the original's %.1f s"
                        % (p["idx"], "-t%d" % (p["track"] + 1)
                           if p["track"] else "",
                           p["frames"] * p["div"] / float(_BASE_RATE)),
                        "warning")
                disk.flush()
            if sidx_node is not None:
                _refresh_sidx(disk, reader, imap, game_dir, sidx_path,
                              sidx_node, log, progress, total, check,
                              size=imap.size if grown else None)

    return {"audio": patched, "text": n_text, "images": n_images,
            "skipped": skipped}


def _new_ticks(ticks, frames, nf, div):
    """A record's length (1/7350 s ticks) for a body cut or grown from
    *frames* to *nf* frames: the stock length moved by the difference, so
    the record keeps whatever margin the card gave the original."""
    return max(1, ticks + int(round((nf - frames) * div / 6.0)))


def _page_sounds(assets_dir, disk, reader, game_dir, imap, master, longer,
                 log):
    """PAD-2695: the sounds of the score feed's initials page that are not the
    game's own (:func:`.spike1_initials_sounds.wanted`), or None."""
    from . import spike1_initials_sounds as IS, spike1_score_feed as F
    from .spike1_room import MODES_ROOM, free_bytes
    if not assets_dir or not F.wanted(assets_dir) \
            or not F.initials_on(assets_dir):
        return None
    node = _find_game_elf_node(reader, game_dir)
    if node is None:
        return None
    own = IS.wanted(assets_dir, reader.read_file_bytes(node),
                    _CardWindow(disk, imap), master, log, bool(longer))
    need = sum(len(b) for _k, b, _c in own or ()) \
        + sum(len(p["pcm"]) + 16 for p in longer)
    if own and need + MODES_ROOM > free_bytes(reader):
        log("  ! the card has no room for the initials page's own sounds, so "
            "the game's own play there", "warning")
        return None
    return own


def _grow_image_bin(output_path, parts, master, longer, log, check, own=None):
    """PAD-2161: put the *longer* sounds into the card's ``image.bin`` at
    their own length.  Returns False (nothing changed) when the card can't
    take them, so the caller fits them instead.

    The bodies go where the master directory began, and the directory (the
    records, ~100 KB at the end of the file) moves down behind them: the
    bodies still sit before the directory, which is where the game and
    :func:`parse_master` look for them.  Nothing in the directory points into
    itself; the pointer table at the front is the only thing that points at
    the records, so each of its entries moves by the same amount, as does
    header2's size word.  Each grown sound's record gets the new body's
    offset and a length to match.  Proven on the Spike 1 rig (Ghostbusters LE
    1.17): the coin sounds, grown by 3 s, play whole.

    The new file is assembled on the PC and copied over the card's
    (:func:`core.ext4_grow.grow_files`), which checks the partition has room
    for the growth first.

    PAD-2695: *own* is the initials page's sounds
    (:mod:`.spike1_initials_sounds`), which go behind the longer ones with no
    record pointing at them. An earlier build's are taken off.
    """
    import shutil
    from ...core import ext4_grow

    with open(_lp(output_path), "rb") as disk:
        reader, game_dir, node, _sp, _sn = locate_assets(disk, parts)
        imap = _FileMap(reader, node)
        size = imap.size
        md, table, h2 = (master["md_start"], master["table_off"],
                         master["h2_off"])
        cut, held = md, 0                   # the bodies stay up to here
        if own:
            from . import spike1_initials_sounds as IS
            cut = IS.trailer(_CardWindow(disk, imap), master)[1]
            held = md - cut
        rel = _image_rel(reader, node)
        tail = bytearray(imap.read(disk, md, size - md))
        if _points_into(tail, md, size):
            log("  ! this card's sound directory points into itself, so its "
                "longer sounds are cut to the original's length", "warning")
            return False
        # the pointer table: the ascending run of record offsets
        tab = imap.read(disk, table, min(md, table + (8 << 20)) - table)
        n = 0
        while 8 * n + 8 <= len(tab) and \
                md <= struct.unpack_from("<Q", tab, 8 * n)[0] < size:
            n += 1
        bodies = bytearray()
        for p in longer:
            p["new_off"] = cut + len(bodies)
            bodies += struct.pack("<IHH", p["nf"], p["ch"], p["div"]) + p["pcm"]
            bodies += b"\0" * (-len(bodies) % 8)
        if own:
            bodies += IS.lay_out(own, cut + len(bodies), held - len(bodies))
        delta = len(bodies) - held
        for p in longer:
            r = p["rec"]["off"] - md
            j = tail.find(struct.pack("<Q", p["body_off"]), r + 12,
                          r + _MAX_RECORD_BYTES)
            if j < 0:
                log("  ! idx%04d's record has no pointer to its sound, so the "
                    "longer sounds are cut to the original's length"
                    % p["idx"], "warning")
                return False
            struct.pack_into("<Q", tail, j, p["new_off"])
            struct.pack_into("<I", tail, r + 3, _new_ticks(
                p["rec"]["ticks"], p["frames"], p["nf"], p["div"]))
        tmp = pad_temp.mkdtemp(prefix="pad_s1grow_")
        try:
            host = os.path.join(tmp, "image.bin")
            with open(_lp(host), "wb") as out:
                pos = 0
                while pos < cut:
                    if check():
                        raise Spike1Cancelled("cancelled")
                    k = min(1 << 23, cut - pos)
                    out.write(imap.read(disk, pos, k))
                    pos += k
                out.write(bodies)
                out.write(tail)
            with open(_lp(host), "r+b") as out:
                out.seek(table)
                out.write(b"".join(
                    struct.pack("<Q", struct.unpack_from("<Q", tab, 8 * i)[0]
                                + delta) for i in range(n)))
                out.seek(h2 + 32)
                old = struct.unpack("<Q", imap.read(disk, h2 + 32, 8))[0]
                out.write(struct.pack("<Q", old + delta))
            _check_grown(host, longer)
            disk.close()
            mb = 1024.0 * 1024.0
            if longer:
                log("Adding %d longer sound(s) to %s (%.1f MB more)"
                    % (len(longer), rel, delta / mb))
            if own:
                log("Adding %d sound(s) for the initials page to %s"
                    % (len(own), rel))
            try:
                ext4_grow.grow_files(output_path, reader.base, [(rel, host)],
                                     log=log, cancel=check)
            except ext4_grow.Ext4GrowError as e:
                if check():
                    raise Spike1Cancelled("cancelled")
                log("  ! the %s sounds can't go onto this card (%s)%s"
                    % ("longer" if longer else "initials page's", e,
                       ", so they are cut to the original's length"
                       if longer and not own else ""), "warning")
                return False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return True


def _image_rel(reader, node):
    """*node*'s path in its partition, without the leading slash."""
    for path, _ino, n in reader.iter_regular_files(max_depth=3, min_size=1):
        if n is node or (n.get("size") == node.get("size")
                         and path.endswith("/image.bin")):
            return path.lstrip("/")
    raise Spike1Error("image.bin is not on the card's partition")


def _points_into(tail, lo, hi):
    """Does any u64, at any byte offset of *tail*, fall in ``[lo, hi)``?"""
    import numpy as np
    if len(tail) < 8:
        return False
    a = np.frombuffer(bytes(tail), np.uint8)
    for k in range(8):
        n = (len(a) - k) // 8
        v = a[k:k + 8 * n].view("<u8")
        if ((v >= lo) & (v < hi)).any():
            return True
    return False


def _check_grown(host, longer):
    """Re-read the assembled file: every grown sound's record points at its
    new body, at its new length, or the build stops before the card is
    touched."""
    import mmap
    with open(_lp(host), "rb") as f, \
            mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        recs = {r["idx"]: r for r in parse_master(m)["records"]}
    for p in longer:
        r = recs.get(p["idx"])
        t = r and r["tracks"][p["track"]]
        if not t or t[0] != p["new_off"] or t[1] != p["nf"]:
            raise Spike1Error("idx%04d did not land in the rebuilt image.bin"
                              % p["idx"])


def _picture_writes(disk, reader, game_dir, imap, pictures, writes, log,
                    check):
    """Plan the changed picture PNGs into ``image.bin`` and add the disk
    writes to *writes*.  Returns ``(pictures written, names skipped)``."""
    from . import spike1_images
    log("Encoding DMD pictures…")
    try:
        lay = _picture_layout(reader, game_dir)
        end = spike1_images.art_extent(
            lambda o, n: imap.read(disk, o, n), imap.size, lay)
        data = imap.read(disk, 0, end)
        file_writes, n, skipped = spike1_images.plan(
            data, lay, pictures, log=log, cancel=check)
    except spike1_images.Spike1ImagesError as e:
        if check():
            raise Spike1Cancelled("cancelled")
        names = sorted(os.path.basename(p) for p in pictures.values())
        log("  ! the DMD pictures can't be written to this card (%s) - %d "
            "picture(s) skipped" % (e, len(names)), "warning")
        return 0, names
    for file_off, payload in file_writes:
        for disk_off, nbytes in imap.ranges(file_off, len(payload)):
            writes.append((disk_off, payload[:nbytes]))
            payload = payload[nbytes:]
    return n, skipped


def _write_preview(preview_dir, idx, track, body, ch, rate, log):
    """Machine-render preview (Advanced audio options): the patched PCM *is*
    exactly what the machine will play, so drop it as a WAV.  Best-effort —
    a preview must never fail a Write (same contract as Spike 2)."""
    if not preview_dir:
        return
    try:
        os.makedirs(preview_dir, exist_ok=True)
        stem = "idx%04d" % idx + ("-t%d" % (track + 1) if track else "")
        path = os.path.join(preview_dir, stem + "_machine_render.wav")
        with wave.open(_lp(path), "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(body)
    except Exception:
        pass


def revert_assets(source_path, assets_dir, rels, log=None, progress=None,
                  cancel=None):
    """Re-decode the pristine WAVs for *rels* straight from the source card.

    The no-``.orig``-snapshot Revert fallback: each rel like
    ``audio/idx0398.wav`` (renamed forms included) is decoded from the card
    and written back over the edited copy, and each DMD picture
    (``images/...`` / ``animations/...``, PAD-870) likewise.  Returns
    ``(reverted, failed)`` rel lists.
    """
    from .formats import open_card, spike1_linux_partitions

    from . import spike1_early
    log = log or (lambda *a, **k: None)
    check = cancel or (lambda: False)
    parts = spike1_linux_partitions(source_path)
    if not parts:
        raise Spike1Error("no ext partitions found in the source card image")
    if spike1_early.on_early(parts):
        return spike1_early.revert_assets(source_path, assets_dir, rels, log, progress, cancel)
    reverted, failed = [], []
    with open_card(source_path) as disk:
        reader, game_dir, image_node, _sp, _sn = locate_assets(disk, parts)
        imap = _FileMap(reader, image_node)
        pics = [r for r in rels
                if r.replace("\\", "/").split("/")[0] in ("images",
                                                           "animations")]
        if pics:
            rels = [r for r in rels if r not in pics]
            got, lost = _revert_pictures(disk, reader, game_dir, imap,
                                         assets_dir, pics, log)
            reverted += got
            failed += lost
        window = _CardWindow(disk, imap)
        master = parse_master(window, imap.size)
        records = {r["idx"]: r for r in master["records"]}
        for n, rel in enumerate(rels):
            if check():
                break
            parsed = parse_wav_stem(
                os.path.splitext(os.path.basename(rel))[0])
            rec = records.get(parsed[0]) if parsed else None
            if rec is None or parsed[1] >= len(rec["tracks"]):
                failed.append(rel)
                log("  ! %s: no matching sound on the source card" % rel)
                continue
            body_off, frames, ch, div = rec["tracks"][parsed[1]]
            out = os.path.join(assets_dir, rel.replace("/", os.sep))
            _write_wav_from(window, out, body_off, frames, ch, div)
            reverted.append(rel)
            log("  restored %s" % rel)
            if progress:
                progress(n + 1, len(rels), "Restoring originals")
    return reverted, failed


def _revert_pictures(disk, reader, game_dir, imap, assets_dir, rels, log):
    from . import spike1_images
    try:
        lay = _picture_layout(reader, game_dir)
        end = spike1_images.art_extent(
            lambda o, n: imap.read(disk, o, n), imap.size, lay)
        return spike1_images.revert(imap.read(disk, 0, end), lay,
                                    assets_dir, rels, log)
    except spike1_images.Spike1ImagesError as e:
        log("  ! the source card's DMD pictures can't be read (%s)" % e)
        return [], list(rels)


def _refresh_sidx(disk, reader, imap, game_dir, sidx_path, sidx_node, log,
                  progress, total, check=None, size=None):
    """Recompute the patched image.bin's digests in the card's .sidx (and its
    size, when *size* is given: the file grew)."""
    import hashlib
    import hmac as hmac_mod

    check = check or (lambda: False)
    sidx_data = reader.read_file_bytes(sidx_node)
    recs, _crc, fmt = sidx_mod.parse_records(sidx_data)
    key = "%s/image.bin" % game_dir
    if not recs or key not in recs:
        log("  ! %s carries no record for %s — sidx left untouched"
            % (os.path.basename(sidx_path or "sidx"), key))
        return
    h = hmac_mod.new(sidx_mod.SIDX_KEY, digestmod=hashlib.sha1)
    md5 = hashlib.md5()
    pos = 0
    while pos < imap.size:
        # This full-image digest is the Write's second-longest stretch, so
        # cancel must stay live here (the caller then removes the output —
        # a patched image with a stale sidx must not survive).
        if check():
            raise Spike1Cancelled("cancelled")
        n = min(1 << 23, imap.size - pos)
        buf = imap.read(disk, pos, n)
        h.update(buf)
        md5.update(buf)
        pos += n
        if progress:
            progress(total + total // 2 + pos * total // (2 * imap.size),
                     total * 2, "Refreshing card validation")
    field_writes = sidx_mod.record_field_writes(
        recs[key], h.digest(), md5.digest(), fmt, size=size)
    smap = _FileMap(reader, sidx_node)
    for rel_off, payload in field_writes:
        for disk_off, n in smap.ranges(rel_off, len(payload)):
            disk.seek(disk_off)
            disk.write(payload[:n])
            payload = payload[n:]
    disk.flush()
    log("Refreshed %s record in %s" % (key, sidx_path))
