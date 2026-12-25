"""Stern **Spike 3**: the games volume as one plaintext partition, read AND
written (PAD-1186).

A Spike 3 card keeps its game on p6, a LUKS2 ``aes-xts-plain64`` volume over
ext4 that carries Spike 2's own asset tree (``assets/lcd/auto_loaded/<sha>/
scene.radium`` + ``scene.assets/*.asset`` clips, PNGs, ``image.bin``,
``spk/index/*.sidx``).  :class:`GamesVolume` presents that volume's plaintext
as a seekable byte stream: offset 0 is the filesystem's first byte, reads
decrypt the covering XTS sectors, writes read-modify-write them and encrypt
them back under the volume's own master key.  XTS works sector by sector with
the sector number as its tweak, so a write changes the ciphertext of exactly
the sectors it touches and nothing else on the card.

Handed to the Spike 2 engine as a one-partition disk (``[(0, size)]``) it
runs the Spike 2 extractors and the shared write core unchanged; the engine
knows it is a Spike 3 volume from :attr:`GamesVolume.pad_spike3` (no Spike 2
game program beside ``image.bin``: the game is an aarch64 Godot program, and
its sounds are plain PCM that :mod:`.spike3_sound` reads and writes itself).

The key comes from :class:`.spike3_keys.Spike3KeySource`, as for Extract; no
key is ever in the repo.
"""

from __future__ import annotations

import os

from . import spike3 as _s3
from .spike3_keys import Spike3KeySource, Spike3KeyError

_SS = 512


class GamesVolume(_s3.DecryptingSegmentReader):
    """Read/write plaintext view of a Spike 3 LUKS2 data segment.

    ``writable`` needs *fileobj* opened ``r+b``.  Written sectors stay in the
    cache (already re-encrypted on the file), so a read after a write sees
    the new bytes.

    PAD-2115: ``cow`` takes writes WITHOUT touching the card: each written
    sector's plaintext is kept in memory (``_cow``) and every read sees it, so a
    Write's in-place steps can run over a stock card to learn what they would
    change (the Emulate tab's Spike 3 override set) and the card stays as it is."""

    #: the engine's marker: a Spike 3 games volume (engine._SPIKE3_CARD)
    pad_spike3 = True

    def __init__(self, fileobj, part, header, master_key, writable=False, cow=False):
        super().__init__(fileobj, part["start_lba"], header, master_key)
        self.part = part
        self.header = header
        self.master_key = master_key
        self.writable = writable or cow
        #: PAD-2115: sector -> plaintext written, when the volume is copy-on-write
        self._cow = {} if cow else None
        #: every ``(volume offset, length)`` written, in order: what a Send to a machine patches in place
        #: (PAD-1397, spike3_write's ``send_ranges``)
        self.written = []
        self._enc = _s3._luks_otp().aes_xts_encrypt
        self.sectors_written = 0
        #: the partition's byte offset on the card and the segment's offset
        #: inside it (the grow step opens the same volume through dm-crypt)
        self.part_offset = part["start_lba"] * _SS
        self.segment_offset = self._seg_off

    @classmethod
    def from_luks(cls, fileobj, part_offset, luks, part_size, writable=False):
        """PAD-2175: the same view from what a grow or mode step is handed - the volume's
        ``{key, offset, sector_size, cipher}`` and the partition's byte offset and size on
        the card - with no LUKS header to read (the key was checked when it was found)."""
        if luks.get("cipher", "aes-xts-plain64") != "aes-xts-plain64":
            raise NotImplementedError("Only aes-xts-plain64 volumes are supported (got %r)"
                                      % luks.get("cipher"))
        self = cls.__new__(cls)
        self._f = fileobj
        self._xts = _s3._luks_otp().aes_xts_decrypt
        self._enc = _s3._luks_otp().aes_xts_encrypt
        self._mk = self.master_key = bytes(luks["key"])
        self._sector = int(luks.get("sector_size") or 512)
        self._iv_step = max(1, self._sector // 512)
        self._seg_off = self.segment_offset = int(luks.get("offset", 0))
        self.part_offset = int(part_offset)
        self._phys_base = self.part_offset + self._seg_off
        self.size = max(0, int(part_size) - self._seg_off)
        self._pos = 0
        self._cache = {}
        self._cache_cap = 4096
        self.part = {"start_lba": self.part_offset // _SS, "sectors": int(part_size) // _SS}
        self.header = None
        self.writable = bool(writable)
        self._cow = None
        self.written = []
        self.sectors_written = 0
        return self

    def write(self, data):
        if not self.writable:
            raise OSError("this Spike 3 volume is open read-only")
        data = bytes(data)
        n = len(data)
        if n == 0:
            return 0
        start = self._pos
        end = start + n
        self.written.append((start, n))
        if end > self.size:
            raise OSError("write past the end of the games volume "
                          "(0x%x > 0x%x)" % (end, self.size))
        sec = self._sector
        first, last = start // sec, (end - 1) // sec
        # whole run of sectors at once: one read of the edges, one write
        buf = bytearray()
        lo_pad = start - first * sec
        hi_pad = (last + 1) * sec - end
        if lo_pad or hi_pad:
            head = self._sector_plain(first) if lo_pad else b""
            tail = self._sector_plain(last) if hi_pad else b""
            buf += head[:lo_pad]
            buf += data
            if hi_pad:
                buf += tail[sec - hi_pad:]
        else:
            buf += data
        plain = bytes(buf)
        if self._cow is not None:
            for i in range(last - first + 1):
                s = first + i
                body = plain[i * sec:(i + 1) * sec]
                self._cow[s] = body
                if s in self._cache:
                    self._cache[s] = body
            self.sectors_written += last - first + 1
            self._pos = end
            return n
        ct = self._enc(self.master_key, plain, first * self._iv_step, sec, self._iv_step)
        self._f.seek(self._phys_base + first * sec)
        self._f.write(ct)
        for i in range(last - first + 1):
            s = first + i
            if s in self._cache:
                self._cache[s] = plain[i * sec:(i + 1) * sec]
        self.sectors_written += last - first + 1
        self._pos = end
        return n

    def _plain_run(self, first, count):
        plain = super()._plain_run(first, count)
        if not self._cow:
            return plain
        end = first + count
        hits = ([s for s in self._cow if first <= s < end] if len(self._cow) < count
                else [s for s in range(first, end) if s in self._cow])
        if not hits:
            return plain
        sec = self._sector
        buf = bytearray(plain)
        for s in hits:
            k = (s - first) * sec
            buf[k:k + sec] = self._cow[s]
        return bytes(buf)

    def flush(self):
        try:
            self._f.flush()
        except (AttributeError, OSError):
            pass

    def close(self):
        super().close()
        try:
            self._f.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def image_id(path):
    """``pokemon_le-0_82_0`` for ``pokemon_le-0_82_0.Release.64G.sdcard-secure.raw``
    (the stem the keyfile's per-card keys are named by)."""
    return os.path.basename(path).split(".", 1)[0]


def _open_volume(f, part, ks, role, writable=False, cow=False):
    """The :class:`GamesVolume` view of one LUKS partition of the open card *f*, its key checked."""
    header = _s3.read_luks_header(f, part["start_lba"])
    header._pad_part_sectors = part["sectors"]
    mk = ks.master_key(header, role=role, part=part)
    if not _s3._luks_otp().verify_master_key(header, mk):
        raise Spike3KeyError("the key did not unlock this card's %s partition" % (role or "p%d" % part["index"]))
    return GamesVolume(f, part, header, mk, writable=writable, cow=cow)


def open_games(path, writable=False, key_source=None, cow=False):
    """Unlock the games volume of the Spike 3 card at *path* and return a
    :class:`GamesVolume` over it (*cow*: writes kept in memory, the card never
    written, PAD-2115).  Raises :class:`Spike3KeyError` when no key
    the user gave opens it, ``ValueError`` when *path* is not a Spike 3 card."""
    f = _s3.open_card_file(path, writable)          # PAD-1998: an SD card in the reader too
    try:
        parts = _s3.parse_partitions(f)
        # parity: dispatch, this reader only opens Spike 3 cards
        if not _s3.is_spike3_card_parts(parts):
            raise ValueError("%s is not a Stern Spike 3 secure SD-card image"
                             % path)
        games = _s3.partition_for_role(parts, "games")
        if games is None:
            raise ValueError("no encrypted games partition on %s" % path)
        ks = key_source or Spike3KeySource.discover(image_path=path,
                                                    image_id=image_id(path))
        if ks is None or not ks.has_any():
            raise Spike3KeyError(
                "No Spike 3 key for this card: unlock it in the Extract tab "
                "first (your own board's key).")
        ks._image_id = getattr(ks, "_image_id", None) or image_id(path)
        return _open_volume(f, games, ks, "games", writable=writable, cow=cow)
    except BaseException:
        f.close()
        raise


def copy_ranges(path, key_source=None):
    """PAD-2333: the parts of the Spike 3 card image *path* worth copying, sorted ``[(offset, length)]``:
    everything but the blocks its own filesystems call free (core.ext4_used, read through each volume's
    encryption). ``None`` means "all of it".

    A dump straight off an SD card holds every byte of the 62 GB card, and only 4-13 GB of it is in use.
    Whatever can't be vouched for stays in: a volume no key opens, a filesystem that wasn't shut down
    cleanly, the LUKS headers, the boot partition, the partition tables."""
    from ...core import ext4_used, rawdevice
    if rawdevice.copy_all_blocks():
        return None
    total = os.path.getsize(path)
    free = []
    with open(path, "rb") as f:
        luks = sorted(_s3.luks_partitions(_s3.parse_partitions(f)), key=lambda p: p["start_lba"])
        if any(a["start_lba"] + a["sectors"] > b["start_lba"] for a, b in zip(luks, luks[1:])):
            return None                                 # overlapping partitions: nothing here can be trusted
        ks = key_source or Spike3KeySource.discover(image_path=path, image_id=image_id(path))
        if ks is None:
            return None
        ks._image_id = getattr(ks, "_image_id", None) or image_id(path)
        for part in luks:
            if (part["start_lba"] + part["sectors"]) * _SS > total:
                continue
            try:
                vol = _open_volume(f, part, ks, _s3._ROLE_BY_INDEX.get(part["index"]))
                used = ext4_used.fs_used_ranges(lambda off, n: (vol.seek(off), vol.read(n))[1], vol.size)
            except Exception:                           # noqa: BLE001 - no key, unreadable: copied whole
                continue
            if used is not None:
                base = vol.part_offset + vol.segment_offset
                free += [(base + off, n) for off, n in ext4_used.complement(used, vol.size)]
    if not free:
        return None
    # a gap too small to be worth a seek is copied along with its neighbours
    return ext4_used.merge_ranges(ext4_used.complement(free, total), rawdevice._COPY_MERGE_GAP)


def card_title(path, key_source=None):
    """PAD-1998: ``(title key, version)`` of the Spike 3 card at *path* (an image or
    an SD card in the reader), read off its games volume: the program ``/games/game``
    names and the SD-validation manifest's ``<title>-<version>.sidx``.  Needs the
    key; ``("", "")`` for a part it can't read."""
    from .ext4 import Ext4Reader
    from . import sidx, spike3_modes
    vol = open_games(path, key_source=key_source)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        _state, target = spike3_modes.card_state(reader)
        bits = target.strip("/").split("/")
        title = bits[-2] if len(bits) >= 2 else ""
        version = ""
        try:
            spath, _node = sidx.find_sidx(reader)
            stem = os.path.basename(spath or "").rsplit(".", 1)[0]
            if "-" in stem:
                version = stem.split("-", 1)[1].replace("_", ".")
                title = title or stem.split("-", 1)[0]
        except Exception:                               # noqa: BLE001
            pass
    finally:
        vol.close()
    return title, version


def identify(path, key_source=None):
    """"Fallout LE (Spike 3) 0.82.0" for the Spike 3 card at *path*, or "Stern
    Spike 3 card" when no key the user gave opens it."""
    from .spike3_games import spike3_display, spike3_key_for_path
    try:
        title, version = card_title(path, key_source)
    except Exception:                                   # noqa: BLE001 - no key, unreadable
        title = version = ""
    if not title:
        return "Stern Spike 3 card"
    name = spike3_display(spike3_key_for_path(title), title)
    return ("%s %s" % (name, version)).strip()


def volume_parts(vol):
    """The one-partition disk the engine is handed for *vol*."""
    return [(0, vol.size)]
