"""Read-only browser over a Stern Spike 2 or Spike 3 card image (or raw device).

Backs the GUI's Partition Explorer: open a ``.raw``/``.img`` card, list its MBR
partitions, walk the ext4 filesystem(s), preview small text files, and extract
files or whole subtrees to disk.  A tester's use cases: pull radium files out
of an old modded card to transfer into a new stock version, read/copy the boot
``.sh`` scripts, and dump partitions/folders to diff a modded card vs stock.

The browsing itself, and the one write (:meth:`CardImage.replace_file`), are
:class:`...core.partition_image.PartitionImage`, shared with every other
maker's disk images (PAD-2426).  What is Stern's own is here: a Spike 3
card's encrypted partitions, the Spike 2 ``.sidx`` validation record that is
refreshed after a replace (including the two stored copies of the file's SIZE
when its length changed), and the settings compiled into the game program.
Renaming, creating and deleting files stay out of scope; that's the engine's
Write path.

``Ext4Reader``/``formats`` are referenced as module globals so tests can swap in
a lightweight fake filesystem.
"""

import os

from ...core.partition_image import (            # noqa: F401  (re-exported)
    _EXTENDED_TYPES, _FAT_TYPES, PREVIEW_CAP, S_IFDIR, S_IFLNK, S_IFMT, S_IFREG,
    Entry, HoleWriteError, Partition, PartitionImage, _extent_writes)
from . import formats, sidx
from .ext4 import Ext4Reader


#: a Spike 3 partition is browsed through its decryption only: the card is
#: changed by Write (spike3_write), which re-encrypts what it touches, never by
#: a byte patch here (PAD-1586)
ENCRYPTED_NOTE = (
    "this partition is encrypted (a Spike 3 card): it can be browsed and its "
    "files extracted, but a file is changed on the card with the Replace tabs "
    "and Write")


class CardImage(PartitionImage):
    """Open a Spike 2 card image/device for read-only browsing.

    *source* is a path to a ``.raw``/``.img`` file, a raw-device path (the card
    itself in a reader — opened sector-aligned through ``RawDeviceFile``, see
    :func:`formats.open_card`), or an already-open, seekable binary object; an
    object is not closed by :meth:`close`.  Use as a context manager.

    *logical* (PAD-749) also lists the partitions inside an extended one,
    numbered on from 5 as Linux numbers them: a Spike 2 machine keeps its own
    logs (the game's ``/log``, the mode runtime's ``mode.log``) on sda6, its
    ``/dump``.  Off by default: the callers that scan every partition of a
    card (Compare, Image Info, the firmware finders) look at the game's files.
    """

    KEEPS_RECORD = True             # the Spike 2 .sidx, Spike 1 checksums

    def __init__(self, source, logical=False, keyfile=None):
        # PAD-2734: the key file to open a Spike 3 card with, for a caller whose
        # home folder isn't the user's (the elevated read); None = look for it
        self._keyfile = keyfile
        # PAD-1586: a Spike 3 card (LUKS2 over ext4) unlocks with the card's
        # key; *spike3_locked* says why its partitions could not be opened.
        self.spike3 = False
        self.spike3_locked = ""
        super().__init__(source, logical=logical)

    def _open_source(self, path):
        return formats.open_card(path)

    def _open_ext(self, offset, size):
        return Ext4Reader(self._f, offset, size)

    def _preview_cap(self):
        return PREVIEW_CAP

    # ---- partitions ---------------------------------------------------------
    def _scan_partitions(self):
        spike3_parts = self._scan_spike3()
        if spike3_parts is not None:
            return spike3_parts
        self._f.seek(0)
        entries = list(formats.parse_mbr_partitions_bytes(self._f.read(512)))
        if self._logical and any(t in _EXTENDED_TYPES for _i, t, _l, _s in entries):
            entries += [e for e in formats.parse_all_partitions_file(self._f) if e[0] >= 4]
        return self._scan_mbr(entries)

    # Roles of a Spike 3 card's encrypted partitions, in the words the tab
    # shows (spike3._ROLE_BY_INDEX: disk order 2, 3, 5, 6).
    _SPIKE3_ROLE_WORDS = {"rootfs": "system", "data": "data",
                          "connectivity": "connectivity", "games": "games"}

    def _scan_spike3(self):
        """The partitions of a Stern Spike 3 card, or ``None`` for any other
        card.  Its p2/p3/p5/p6 are LUKS2 over ext4: each is unlocked with
        the card's key (``Spike3KeySource.discover``: the key beside the
        image or the user's own) and browsed through the decrypted view the
        Spike 3 extract reads.  Logical partitions are always listed (the
        games partition is p6).  Without a key they are listed locked,
        with the reason in :attr:`spike3_locked`."""
        from . import spike3
        from .spike3_keys import Spike3KeySource
        try:
            s3 = spike3.parse_partitions(self._f)
        except Exception:
            return None
        # parity: Spike 3 cards use a different partition layout
        if not spike3.is_spike3_card_parts(s3):
            return None
        self.spike3 = True
        ks = None
        image_id = (os.path.basename(self._source_path).split(".", 1)[0]
                    if self._source_path else None)
        try:
            ks = (Spike3KeySource.from_keyfile(self._keyfile, image_id=image_id) if self._keyfile
                  else Spike3KeySource.discover(image_path=self._source_path, image_id=image_id))
        except Exception as e:                       # noqa: BLE001
            self.spike3_locked = "the key file could not be read (%s)" % e
        if ks is None or not ks.has_any():
            self.spike3_locked = self.spike3_locked or (
                "no Spike 3 key for this card (add it on the Extract tab)")
            ks = None
        parts = []
        for rec in s3:
            index = rec["index"] - 1             # this class's 0-based slots
            lba, sectors = rec["start_lba"], rec["sectors"]
            offset, size = lba * 512, sectors * 512
            ptype = rec["ptype"]
            if rec.get("luks"):
                role = spike3._ROLE_BY_INDEX.get(rec["index"], "")
                if role == "" and rec is spike3.partition_for_role(s3, "games"):
                    role = "games"
                words = self._SPIKE3_ROLE_WORDS.get(role, "encrypted")
                browsable = False
                label = "Encrypted %s (locked)" % words
                if ks is not None:
                    try:
                        self._readers[index] = spike3.open_partition_ext4(
                            self._f, rec, ks, role=role or None)
                        browsable = True
                        label = "Encrypted %s (ext4)" % words
                    except Exception as e:           # noqa: BLE001
                        label = "Encrypted %s (key did not open it)" % words
                        self.spike3_locked = self.spike3_locked or str(e)
                parts.append(Partition(index, ptype, lba, sectors, offset,
                                       size, "ext", browsable, label,
                                       encrypted=True,
                                       read_only=ENCRYPTED_NOTE))
                continue
            if ptype in _FAT_TYPES:
                kind, label = "fat", "FAT (signed boot)"
            elif ptype in _EXTENDED_TYPES:
                kind, label = "extended", "Extended"
            else:
                kind, label = "other", "0x%02X" % ptype
            parts.append(Partition(index, ptype, lba, sectors, offset, size,
                                   kind, False, label))
        return parts

    # ---- the .sidx validation record ------------------------------------------
    def _record_writes(self, reader, rel, data=None, src_path=None, size=None):
        """The file's validation record (HMAC-SHA1 + MD5, and its stored size
        when that changed), so the card still passes Stern's SD validation.
        ``None`` for a file the manifest doesn't index, or a card with none."""
        try:
            _sidx_path, node = sidx.find_sidx(reader)
        except Exception:                            # noqa: BLE001
            node = None
        if node is None:
            return None
        recs, _crc, fmt = sidx.parse_records(reader.read_file_bytes(node))
        po = recs.get(rel)
        if po is None:
            return None
        if data is not None:
            hm, md = sidx.digests(data)
            fields = sidx.record_field_writes(po, hm, md, fmt)
        else:
            hm, md = sidx.digests_file(src_path)
            fields = sidx.record_field_writes(po, hm, md, fmt, size=size)
        writes = []
        for foff, b in fields:
            writes.extend(_extent_writes(reader, node, foff, b))
        return writes

    # ---- game firmware (adjustment defaults) ---------------------------------
    def find_firmwares(self):
        """Yield ``(part_index, path)`` for every browsable partition's game
        ELF.  A Spike 2 card carries several ARM ELFs — the small
        ``spike_menu`` ``game`` on the rootfs and the real ``game_real`` in the
        data partition's game directory — and only the latter holds the
        adjustment table, so the caller tries each until one decodes."""
        for p in self._parts:
            if not p.browsable:
                continue
            reader = self._readers.get(p.index)
            if reader is None:
                continue
            try:
                _img_ino, fw_ino = reader.find_spike_assets()
            except Exception:
                fw_ino = None
            if fw_ino is None:
                continue
            for path, ino, _node in reader.iter_regular_files(
                    min_size=1, max_depth=20):
                if ino == fw_ino:
                    yield p.index, "/" + path.strip("/")
                    break

    def find_firmware(self):
        """First ``(part_index, path)`` game ELF, or ``(None, None)``."""
        for part, path in self.find_firmwares():
            return part, path
        return None, None

    def read_firmware(self, part_index, path):
        """The ELF bytes of the firmware at *part_index*/*path*."""
        reader = self._reader(part_index)
        _ino, node = self._resolve(reader, path)
        return reader.read_file_bytes(node)

    def adjustment_table(self):
        """Decode the card's adjustment-default table.  Tries each partition's
        game ELF and returns ``(AdjustmentTable, part_index, path)`` for the
        first that decodes to a sane table (skips the ``spike_menu`` binary,
        which has no adjustments).  Raises ``ValueError`` if none decode (an
        unrecognised build)."""
        from .adjustments import AdjustmentTable
        last_err = None
        found_any = False
        for part, path in self.find_firmwares():
            found_any = True
            try:
                table = AdjustmentTable(self.read_firmware(part, path))
            except Exception as e:
                last_err = e
                continue
            if table.sane():
                return table, part, path
            last_err = ValueError("decoded table failed the sanity check")
        if not found_any:
            raise FileNotFoundError("game firmware not found on this card")
        raise ValueError("no game firmware on this card exposes an adjustment "
                         "table (%s)" % (last_err or "unrecognized build"))

    def write_adjustment_defaults(self, part_index, path, table, overrides,
                                  high_scores=None, name_overrides=None,
                                  menu_last_id=None, menu_plan=None,
                                  log=None, ranges=None, coin_door=False,
                                  final_wizard=False, topper=False):
        """Patch the game ELF's compiled defaults and write it back in place
        (exact-size, extent-mapped) with the ``.sidx`` record refreshed.

        *overrides* is ``{AD_name: value}`` for the numeric adjustment defaults.
        *name_overrides* is ``{slot label: {initials, name}}`` for the factory
        high-score board (see :mod:`.high_scores`); it needs the matching
        ``HighScoreDefaults`` in *high_scores*.  *menu_last_id* raises the
        operator menu's Feature Adjustments page to end at that adjustment id,
        which is what makes the settings above it reachable on the machine (see
        :mod:`.menu_visibility`); pass the caller's ``widen_plan`` as
        *menu_plan* to save re-scanning the firmware for it.  Every patch is
        composed into ONE buffer so the card is written — and its ``.sidx``
        refreshed — once.  *log* is an optional ``log(text, level)`` for the
        notes only this layer can write.

        *ranges* is ``{AD_name: (min, max)}``: the menu's lowest and highest
        value for those settings (PAD-750), patched beside their defaults.

        *coin_door* gives a Home Edition its coin door (PAD-755,
        :mod:`.coin_door`): the interlock switch linked to its handler.  A
        build that has one already, or can't be read, is left alone and said
        so through *log*.

        *final_wizard* stops the final wizard from ending the game (PAD-786,
        :mod:`.final_wizard`): the player's balls after it are played.  A build
        whose final wizard is not one the app knows is left alone and said so.

        *topper* unlocks the topper-only features without the topper (PAD-1010,
        :mod:`.topper`): the gate that waits for the topper accessory reports it
        present.  A build with no topper-gated feature the app can unlock is
        left alone and said so.

        Returns ``(n_settings, sidx_refreshed)``, where n_settings counts every
        adjustment and high-score slot changed (the menu page is one edit to
        the firmware's code, not a setting, and isn't counted).
        """
        new = table.patched_bytes(overrides, ranges=ranges)
        n = len(set(overrides) | set(ranges or {}))
        new = self._with_master_volume(table, new, overrides, log)
        if name_overrides and high_scores is not None:
            # Re-bind to the already-patched bytes: the adjustment patch only
            # touched 4-byte value fields, so every string offset still holds,
            # but the object must own the buffer it edits.
            from .high_scores import HighScoreDefaults
            hs = HighScoreDefaults(new, table)
            new = hs.patched_bytes(name_overrides)
            n += len(name_overrides)
        if menu_last_id is not None:
            # Last, and on the composed buffer: it rewrites one instruction in
            # .text, which no earlier patch touches, and it verifies itself by
            # re-reading the page out of the result.
            from .menu_visibility import widened_bytes
            new = widened_bytes(table, new, int(menu_last_id), plan=menu_plan)
        if coin_door:
            new = self._with_coin_door(table, new, log)
        if final_wizard:
            new = self._with_final_wizard(new, log)
        if topper:
            title = path.strip("/").split("/")[0]
            new = self._with_topper(new, title, log)
        new = self._with_validator_off(new, log)
        _n, refreshed = self.replace_file_bytes(part_index, path, new)
        return n, refreshed

    @staticmethod
    def _with_validator_off(elf, log=None):
        """*elf* with Stern's self/asset validator switched off (see
        :mod:`.valpatch`), so the program these defaults just changed does not
        put GAME VALIDATION ERROR on the machine (PAD-1887).  A build with
        nothing else to write (remote access alone) never reaches the build's
        own bypass, and the game checks its own program: a changed one with the
        validator still on raises #1, #3 and #6.  Idempotent: an image the
        build already patched comes back unchanged."""
        from . import valpatch
        try:
            overlay, status = valpatch.bypass_overlay(bytes(elf))
        except Exception as e:                          # noqa: BLE001
            if log:
                log("Couldn't switch off the game's SD-card check (%s): the "
                    "machine may show GAME VALIDATION ERROR." % e, "warning")
            return elf
        if not overlay:
            if log and status[0] == "unlocated":
                valpatch.log_status(log, status)
            return elf
        out = bytearray(elf)
        for off, b in overlay.items():
            out[off:off + len(b)] = b
        return bytes(out)

    @staticmethod
    def _with_coin_door(table, elf, log=None):
        """*elf* with its coin door's interlock linked (see :mod:`.coin_door`),
        or unchanged with a note when this build has nothing to fit."""
        from . import coin_door
        p = coin_door.plan(elf, table)
        if p and p["state"] == coin_door.MISSING:
            out = coin_door.patched_bytes(elf, p)
            if log:
                log("Coin door: the game now uses the coin door's interlock "
                    "switch. Opening the door puts up the game's 48V "
                    "DISABLED / CLOSE COIN DOOR message, as on a Pro.",
                    "info")
            return out
        if log:
            if p and p["state"] == coin_door.FITTED:
                log("Coin door: this game already uses its coin door; "
                    "nothing to change.", "info")
            else:
                log("Coin door: this build's switch tables couldn't be read "
                    "with certainty, so its coin door was left as it ships.",
                    "warning")
        return elf

    @staticmethod
    def _with_final_wizard(elf, log=None):
        """*elf* with its final wizard no longer ending the game (see
        :mod:`.final_wizard`), or unchanged with a note when this build's isn't
        one the app knows."""
        from . import final_wizard
        p = final_wizard.plan(elf)
        if p:
            out = final_wizard.patched_bytes(elf, p)
            if log:
                log("Final wizard: once a player has played the final wizard, "
                    "the game no longer ends their game; their remaining balls "
                    "are played.", "info")
            return out
        if log:
            log("Final wizard: this build's final wizard is not one this app "
                "can change, so it still ends the game as it ships.", "warning")
        return elf

    @staticmethod
    def _with_topper(elf, title, log=None):
        """*elf* with the topper-gated feature unlocked (see :mod:`.topper`), or
        unchanged with a note when *title* is not a game this app unlocks (so a
        mod pack carrying the choice onto another title leaves it alone)."""
        from . import topper
        p = topper.plan(elf, title)
        if p:
            out = topper.patched_bytes(elf, p)
            if log:
                log("Topper: %s is now available without the topper accessory "
                    "fitted." % p["feature"], "info")
            return out
        if log:
            log("Topper: this game has no topper feature this app can unlock, "
                "so it was left as it ships.", "warning")
        return elf

    @staticmethod
    def _with_master_volume(table, elf, overrides, log=None):
        """*elf* with the title's built-in master volume moved to match a
        staged Master Volume default.

        The compiled default alone does not decide what a machine comes up at:
        the firmware ignores anything over 63 (Stern ships 64) and a factory
        reset reads a separate byte outright, so the volume the operator sees
        is that byte.  See :mod:`.factory_volume` — including why it declines
        to patch a build it can't read with certainty.
        """
        from .factory_volume import (ADJUSTMENT, MAX_VOLUME, find,
                                     patched_bytes)
        if ADJUSTMENT not in (overrides or {}):
            return elf
        want = min(MAX_VOLUME, max(0, int(overrides[ADJUSTMENT])))
        try:
            spot = find(table)
        except Exception:
            spot = None
        if spot is None:
            if log:
                log("This build's built-in master volume couldn't be located, "
                    "so only the card's default was set — the machine may "
                    "still start at its own volume.", "warning")
            return elf
        if spot["value"] == want:
            return elf
        out = patched_bytes(elf, spot, want)
        if log:
            log("Master volume: the machine will now start at %d instead of "
                "this game's built-in %d (on a fresh card or after a factory "
                "reset)." % (want, spot["value"]), "info")
        return out
