"""Generators for tiny but format-valid game files.

Each function builds the smallest file that satisfies a manufacturer's
detection + extraction rules — typically a handful of bytes wrapped in
the right container.  This lets us exercise the full
extract -> modify -> write pipeline end-to-end without shipping any
copyrighted real game data.

Formats covered:
  - PB .upd     (gzip+tar with game/<key>/ internal prefix)
  - Spooky .ed  (plain tar.gz)
  - Spooky .scooby (plain tar.gz, different ext)
  - Spooky .looney (plain tar)
  - Spooky P3 .zip  (plain ZIP, name pattern triggers detection)
  - Spooky AES .pkg (R&M + AC; keys are baked into the plugin)
  - BOF .fun    (gpg symmetric — requires gpg binary at test time)

Formats deliberately NOT synthesized (too complex / not testable in CI):
  - Spooky GPG symmetric .pkg (UM/H78) — needs gpg + non-trivial wrapping
  - Spooky GPG-signed .pkg (Beetlejuice) — needs gpg + signing key dance
  - Spooky Clonezilla .iso/.zip — would need a valid partclone image
  - JJP .iso — would need a valid Clonezilla restore image
"""

import io
import os
import shutil
import struct
import subprocess
import tarfile
import zipfile


# ---------------------------------------------------------------------------
# Pinball Brothers .upd
# ---------------------------------------------------------------------------

def make_pb_upd(out_path, game_key="abba", extra_files=None):
    """Generate a minimal valid PB .upd file.

    Args:
        out_path: where to write the .upd
        game_key: one of pb's GAME_DB keys; the file's internal layout
            uses that game's `internal_dir` so detect_game() picks it.
        extra_files: optional dict of {relpath_inside_internal_dir: bytes}
            for write-back round-trip tests.
    """
    from pinball_decryptor.plugins.pb.games import GAME_DB
    internal_dir = GAME_DB[game_key]["internal_dir"]

    files = {
        "main.cfg": b"# synthetic PB config\nversion=test\n",
        "audio/intro.wav": b"RIFFsynthetic-wav-data",
        "video/title.mp4": b"\x00\x00\x00\x18ftypmp42synthetic-mp4",
    }
    if extra_files:
        files.update(extra_files)

    with tarfile.open(out_path, "w:gz") as tar:
        for relpath, data in files.items():
            info = tarfile.TarInfo(name=f"{internal_dir}/{relpath}")
            info.size = len(data)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    return out_path


# ---------------------------------------------------------------------------
# Spooky plain tar.gz formats — .ed, .scooby, TCM .pkg
# ---------------------------------------------------------------------------

def make_spooky_targz(out_path, files=None):
    """Generate a minimal plain tar.gz with arbitrary contents.

    Used for .ed (Evil Dead), .scooby (Scooby-Doo), and tcm-*.pkg.
    """
    files = files or {
        "game/data.bin": b"hello synthetic",
        "game/config.json": b'{"version": "test"}',
    }
    with tarfile.open(out_path, "w:gz") as tar:
        for relpath, data in files.items():
            info = tarfile.TarInfo(name=relpath)
            info.size = len(data)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    return out_path


def make_spooky_plain_tar(out_path, files=None):
    """Generate a minimal plain (uncompressed) tar — for .looney."""
    files = files or {"game/data.bin": b"looney tunes test"}
    with tarfile.open(out_path, "w:") as tar:
        for relpath, data in files.items():
            info = tarfile.TarInfo(name=relpath)
            info.size = len(data)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    return out_path


def make_spooky_p3_zip(out_path, files=None):
    """Generate a minimal plain ZIP — for P3 DMD games (AMH, Jetsons, etc.)."""
    files = files or {
        "Jetsons/ATTRACT.VID": b"\x80\x20\x40\x20\x40\x08\x0f\x00",
        "Jetsons/SFX/snd1.wav": b"RIFF...synthetic",
    }
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for relpath, data in files.items():
            zf.writestr(relpath, data)
    return out_path


# ---------------------------------------------------------------------------
# Spooky AES .pkg (R&M, AC) — uses the known keys baked into the plugin
# ---------------------------------------------------------------------------

def make_spooky_aes_pkg(out_path, key_name="rm_pkg", files=None):
    """Generate a minimal AES-256-CBC .pkg (rm_pkg or ac_pkg).

    Builds a tiny ZIP in memory, encrypts it via the plugin's
    own encrypt_aes_pkg helper.
    """
    from pinball_decryptor.plugins.spooky.crypto import (
        AES_KEYS, encrypt_aes_pkg)

    files = files or {
        "game.txt": b"R&M synthetic content",
        "config.json": b'{"version": "test"}',
    }

    # Write a tiny intermediate ZIP, then encrypt it.
    tmp_zip = str(out_path) + ".tmp.zip"
    with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for relpath, data in files.items():
            zf.writestr(relpath, data)
    try:
        encrypt_aes_pkg(tmp_zip, str(out_path), AES_KEYS[key_name])
    finally:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
    return out_path


# ---------------------------------------------------------------------------
# American Pinball AES .pkg — uses the universal key baked into the plugin
# ---------------------------------------------------------------------------

def make_ap_aes_pkg(out_path, files=None):
    """Generate a minimal American Pinball AES-256-CBC .pkg.

    Builds a tiny ZIP in memory and encrypts it with the plugin's own
    encrypt_aes_pkg helper (universal AP key).
    """
    from pinball_decryptor.plugins.ap.crypto import encrypt_aes_pkg

    files = files or {
        "game.txt": b"AP synthetic content",
        "config.yaml": b"version: test\n",
    }

    tmp_zip = str(out_path) + ".tmp.zip"
    with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for relpath, data in files.items():
            zf.writestr(relpath, data)
    try:
        encrypt_aes_pkg(tmp_zip, str(out_path))
    finally:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
    return out_path


# ---------------------------------------------------------------------------
# BOF .fun — gpg symmetric over a tar.gz, requires gpg binary
# ---------------------------------------------------------------------------

def make_bof_fun(out_path, game_key="labyrinth", files=None):
    """Generate a minimal valid BOF .fun.

    The .fun format is: gpg --symmetric over a tar.gz containing a
    Godot binary (main.x86_64) + companion files.  We use the
    passphrase baked into the plugin's GAME_DB.

    Skips with FileNotFoundError if no `gpg` binary is on PATH.
    """
    if shutil.which("gpg") is None:
        raise FileNotFoundError("gpg binary required for BOF fixtures")

    from pinball_decryptor.plugins.bof.games import GAME_DB
    info = GAME_DB[game_key]
    passphrase = info["passphrase"]

    files = files or {
        "main.x86_64": b"#!/bin/sh\necho synthetic godot bin\n",
        "md5": b"deadbeef  main.x86_64\n",
    }

    # Inner tar.gz
    tmp_tar = str(out_path) + ".tmp.tar.gz"
    with tarfile.open(tmp_tar, "w:gz") as tar:
        for relpath, data in files.items():
            tar_info = tarfile.TarInfo(name=relpath)
            tar_info.size = len(data)
            tar_info.mtime = 0
            tar.addfile(tar_info, io.BytesIO(data))

    # gpg --symmetric --cipher-algo AES256
    try:
        subprocess.run(
            ["gpg", "--batch", "--yes",
             "--passphrase", passphrase,
             "--symmetric", "--cipher-algo", "AES256",
             "--output", str(out_path), tmp_tar],
            check=True, capture_output=True, timeout=30)
    finally:
        if os.path.exists(tmp_tar):
            os.remove(tmp_tar)
    return out_path


# ---------------------------------------------------------------------------
# Williams MAME ROM zip — synthetic ROM bytes embedding a few DMD frames
# ---------------------------------------------------------------------------

def make_williams_rom_zip(out_path, game_key="fish_tales"):
    """Generate a minimal Williams MAME ROM .zip.

    The zip carries the canonical game-ROM + sound-ROM filenames the
    plugin expects, with mostly-zero payloads padded out to the real
    file sizes (so size-based heuristics don't choke).  We embed a few
    synthetic 1024-byte 4-shade DMD frame chunks inside the game ROM
    so the scan pipeline has something plausible to find — useful for
    a tiny end-to-end test without shipping real ROM data.
    """
    from pinball_decryptor.plugins.williams.games import GAME_DB
    info = GAME_DB[game_key]

    def synth_dmd_frame():
        # Three horizontal "lit" stripes at varied densities + blank
        # rows in between.  Each lit row has holes so the solid-band
        # filter doesn't fire, and the bands give the band-spread
        # heuristic something to chew on.
        lit_row = (b"\x00\x00\xff\xff\xff\xff\xff\xff"
                   b"\xff\xff\xff\xff\x00\x00\x00\x00")
        dim_row = (b"\x00\x00\x0f\x0f\x0f\x0f\x0f\x0f"
                   b"\x0f\x0f\x0f\x0f\x00\x00\x00\x00")
        plane = bytearray()
        for r in range(32):
            if 4 <= r < 8:
                plane.extend(lit_row)
            elif 12 <= r < 16:
                plane.extend(dim_row)
            elif 20 <= r < 24:
                plane.extend(lit_row)
            else:
                plane.extend(b"\x00" * 16)
        return bytes(plane) + bytes(plane)  # low + high planes

    # First game-ROM file gets the embedded frames; the rest are filler.
    rom_size = 524288  # 512 KB matches real WPC game ROM
    sound_size = 524288

    primary = bytearray(b"\x00" * rom_size)
    # Place 8 contiguous frames inside the primary ROM at offset 0x4000.
    frame = synth_dmd_frame()
    base = 0x4000
    for i in range(8):
        start = base + i * 1024
        primary[start:start + 1024] = frame
    primary_bytes = bytes(primary)

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        # game ROM(s) — first one is the populated one
        game_roms = info["game_roms"]
        zf.writestr(game_roms[0], primary_bytes)
        for n in game_roms[1:]:
            zf.writestr(n, b"\x00" * 256)  # placeholder; not parsed
        # sound ROM(s) — passthrough copies, no DMD data
        for n in info["sound_roms"]:
            zf.writestr(n, b"\x00" * sound_size)
    return out_path


# ---------------------------------------------------------------------------
# Dutch Pinball — TBL .cdmd video, TBL update .zip, AAIW installer .img,
# and a partclone v2 image (for the pure-Python reader)
# ---------------------------------------------------------------------------

def make_cdmd(nframes=2, w=2, h=2):
    """Build a minimal but format-valid TBL ``.cdmd`` video byte string.

    Header: magic 01 02 15 20 + nframes + canvasW + canvasH, then each
    frame is x,y,w,h + w*h*4 ARGB bytes (here a full-canvas solid colour).
    """
    out = bytearray(b"\x01\x02\x15\x20")
    out += struct.pack("<3I", nframes, w, h)
    for i in range(nframes):
        out += struct.pack("<4I", 0, 0, w, h)
        # opaque colour that varies per frame: A=0xff, R=i, G=0x40, B=0x80
        out += bytes([0xff, i & 0xff, 0x40, 0x80]) * (w * h)
    return bytes(out)


def make_tbl_zip(out_path, version="1.00", delta_bases=None, extra_files=None):
    """Generate a minimal TBL update zip (full, or a delta if delta_bases set).

    Carries a ``<version>/assets/sequences/clip/clip.cdmd`` video plus a
    sound ``.wav`` so detection and the cdmd-decode pass have real input.
    *delta_bases* (a list of compatible base versions) writes the
    ``<version>/delta`` marker that identifies the zip as a delta.
    *extra_files* maps ``<version>``-relative paths to bytes (used to give a
    delta a recognisable changed/added file).
    """
    files = {
        f"{version}/start": b"#!/bin/sh\n",
        f"{version}/assets/sequences/clip/clip.cdmd": make_cdmd(2, 2, 2),
        f"{version}/assets/sequences/clip/clip.wav": b"RIFFsynthetic-wav",
        f"{version}/assets/sound/beep.wav": b"RIFFbeep",
    }
    if delta_bases:
        files[f"{version}/delta"] = (",".join(delta_bases)).encode()
    for rel, data in (extra_files or {}).items():
        files[f"{version}/{rel}"] = data
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for relpath, data in files.items():
            zf.writestr(relpath, data)
    return out_path


def make_aaiw_img(out_path, hint_name=True):
    """Generate a tiny file with an AAIW-shaped MBR (2 parts: FAT + Linux).

    Only the 512-byte MBR matters for ``is_aaiw_img`` detection; the rest
    is a sparse placeholder so we don't write gigabytes.
    """
    mbr = bytearray(512)
    # Partition 1: FAT (type 0x0c), start LBA 2048, 1024000 sectors.
    struct.pack_into("<B", mbr, 446 + 4, 0x0c)
    struct.pack_into("<II", mbr, 446 + 8, 2048, 1024000)
    # Partition 2: Linux (type 0x83), start LBA 1026048, 4096000 sectors.
    struct.pack_into("<B", mbr, 446 + 16 + 4, 0x83)
    struct.pack_into("<II", mbr, 446 + 16 + 8, 1026048, 4096000)
    mbr[510:512] = b"\x55\xaa"
    name = out_path
    with open(name, "wb") as f:
        f.write(mbr)
    return out_path


def make_partclone_v2(out_path, used_blocks=(0, 2), totalblock=4,
                      block_size=512, blocks_per_checksum=2):
    """Build a tiny partclone **image format v2** for the reader round-trip.

    Each used block is filled with a recognisable byte (block index + 1).
    Returns ``(path, expected_raw_bytes)`` so a test can assert the restore.
    """
    used = set(used_blocks)
    # --- image_desc_v2 header (110 bytes) ---
    head = bytearray()
    head += b"partclone-image\x00"                 # magic[16]
    head += b"0.3.36".ljust(14, b"\x00")           # ptc_version[14]
    head += b"0002"                                 # version[4]
    head += struct.pack("<H", 0xC0DE)               # endianess
    head += b"EXTFS".ljust(16, b"\x00")             # fs[16]
    head += struct.pack("<4Q", totalblock * block_size, totalblock,
                        len(used), len(used))        # sizes/usedblocks
    head += struct.pack("<I", block_size)            # block_size
    head += struct.pack("<I", 18)                    # feature_size
    head += struct.pack("<H", 2)                     # image_version
    head += struct.pack("<H", 64)                    # cpu_bits
    head += struct.pack("<H", 32)                    # checksum_mode (CRC32)
    head += struct.pack("<H", 4)                     # checksum_size
    head += struct.pack("<I", blocks_per_checksum)   # blocks_per_checksum
    head += bytes([1, 1])                            # reseed, bitmap_mode
    head += struct.pack("<I", 0)                     # header crc (unverified)
    assert len(head) == 110, len(head)

    # --- bitmap (1 bit/block, LSB first) + its CRC ---
    nbytes = (totalblock + 7) // 8
    bitmap = bytearray(nbytes)
    for b in used:
        bitmap[b >> 3] |= 1 << (b & 7)
    body = bytes(bitmap) + b"\x00\x00\x00\x00"

    # --- data blocks (in block order) with interleaved CRCs ---
    expected = bytearray(totalblock * block_size)
    written = 0
    for blk in range(totalblock):
        if blk not in used:
            continue
        data = bytes([(blk + 1) & 0xff]) * block_size
        expected[blk * block_size:(blk + 1) * block_size] = data
        body += data
        written += 1
        if written % blocks_per_checksum == 0:
            body += b"\x00\x00\x00\x00"  # interleaved CRC (unverified)

    with open(out_path, "wb") as f:
        f.write(head + body)
    return out_path, bytes(expected)


# ---------------------------------------------------------------------------
# Stern Spike 1 (raw MBR SD-card .iso; plaintext image.bin container)
# ---------------------------------------------------------------------------

def make_spike1_mbr(out_path, with_logicals=True):
    """A minimal Spike 1 card image: the fixed partition signature (FAT12 at
    LBA 35, 0xDA kernel at 7000, Linux rootfs at 14000) plus an extended
    partition whose EBR chain carries two logical Linux partitions — enough
    for parse_all_partitions / is_spike1_card_parts / detect_spike1_game;
    the partitions hold no filesystems."""
    ext_base = 16384
    total_sectors = ext_base + 4096
    img = bytearray(total_sectors * 512)

    def entry(ptype, lba, sectors, boot=0):
        return bytes([boot, 0, 0, 0, ptype, 0, 0, 0]) + \
            struct.pack("<II", lba, sectors)

    mbr = bytearray(512)
    mbr[446:462] = entry(0x01, 35, 6965, boot=0x80)
    mbr[462:478] = entry(0xda, 7000, 7000)
    mbr[478:494] = entry(0x83, 14000, 2000)
    if with_logicals:
        mbr[494:510] = entry(0x05, ext_base, 4096)
    mbr[510:512] = b"\x55\xaa"
    img[0:512] = mbr

    if with_logicals:
        # EBR 1 at ext_base: logical at +8 (1024 sectors), link to +2048
        ebr1 = bytearray(512)
        ebr1[446:462] = entry(0x83, 8, 1024)
        ebr1[462:478] = entry(0x05, 2048, 2048)
        ebr1[510:512] = b"\x55\xaa"
        img[ext_base * 512:ext_base * 512 + 512] = ebr1
        # EBR 2 at ext_base+2048: logical at +8 (1024 sectors), end of chain
        ebr2 = bytearray(512)
        ebr2[446:462] = entry(0x83, 8, 1024)
        ebr2[510:512] = b"\x55\xaa"
        img[(ext_base + 2048) * 512:(ext_base + 2048) * 512 + 512] = ebr2

    with open(out_path, "wb") as f:
        f.write(img)
    return out_path


def make_spike1_image_bin(front_header=True, multi_track=True, h2_at=None):
    """A tiny but structurally-complete Spike 1 ``image.bin``: front header
    (or erased front page, exercising the fixed-location fallback), header2,
    x5-grouped pointer table, PCM bodies, and master records — one single-
    track mono sound and (optionally) one two-track record whose extra body
    hangs off an ``0a 00`` tag.  Returns ``(blob, expected)`` where expected
    is ``[(idx, [(frames, ch, div), ...]), ...]``.  ``h2_at`` overrides the
    erased-front header2 page (default 0x120000; 0x120038 is the other fixed
    candidate real cards use)."""
    frames1, ch1, div1 = 100, 1, 1
    frames2, ch2, div2 = 60, 2, 2
    frames3, ch3, div3 = 30, 1, 2

    if front_header:
        h2_off = 0x78
        table_off = 0xC0
        body_base = 0x200
    else:
        h2_off = h2_at if h2_at is not None else 0x120000
        table_off = h2_off + 0x48
        body_base = h2_off + 0x100

    def body(seed, frames, ch, div):
        pcm = bytes((seed + i) & 0xff for i in range(2 * ch * frames))
        return struct.pack("<IHH", frames, ch, div) + pcm

    b1 = body(1, frames1, ch1, div1)
    b2 = body(2, frames2, ch2, div2)
    b3 = body(3, frames3, ch3, div3)
    b1_off = body_base
    b2_off = (b1_off + len(b1) + 7) & ~7
    b3_off = (b2_off + len(b2) + 7) & ~7
    md_start = (b3_off + len(b3) + 15) & ~15

    def rec_header(len_ticks):
        return bytes([0x05, 0x04, 0x01]) + struct.pack("<I", len_ticks) + \
            bytes([0x02, 0x00, 0x00, 0x00, 0x00])

    # record 0: single-track, inline pointer at +12
    rec0 = rec_header((frames1 * div1 + 5) // 6) + \
        struct.pack("<Q", b1_off) + bytes.fromhex("100100ff")
    recs = [rec0]
    if multi_track:
        # record 1: sentinel inline field + two 0a-tagged body pointers
        rec1 = rec_header((frames2 * div2 + 5) // 6) + \
            struct.pack("<Q", 1) + \
            b"\x0a\x00" + struct.pack("<Q", b2_off) + \
            b"\x0a\x00" + struct.pack("<Q", b3_off) + \
            bytes.fromhex("100100ff")
        recs.append(rec1)

    rec_offs = []
    pos = md_start
    for r in recs:
        rec_offs.append(pos)
        pos += (len(r) + 7) & ~7
    size = pos

    blob = bytearray(size)
    if front_header:
        struct.pack_into("<7Q", blob, 0, h2_off, size - 36, size - 40,
                         size - 44, size - 48, table_off, table_off)
    else:
        blob[0:0x80] = b"\xff" * 0x80
    struct.pack_into("<6Q", blob, h2_off, 0, h2_off - 1, 0xEE11FFFF,
                     table_off, size - 5, 0x12345678)
    tpos = table_off
    for ro in rec_offs:
        for _ in range(5):
            struct.pack_into("<Q", blob, tpos, ro)
            tpos += 8
    for off, data in ((b1_off, b1), (b2_off, b2), (b3_off, b3)):
        blob[off:off + len(data)] = data
    for off, r in zip(rec_offs, recs):
        blob[off:off + len(r)] = r

    expected = [(0, [(frames1, ch1, div1)])]
    if multi_track:
        expected.append((1, [(frames2, ch2, div2), (frames3, ch3, div3)]))
    return bytes(blob), expected


def make_ext2_fs(files, fs_blocks=512):
    """A minimal but real ext2 filesystem image (1 KB blocks, classic direct
    block pointers) that :class:`Ext4Reader` can walk.

    *files* is ``{path: bytes}`` with ``/``-separated paths; intermediate
    directories are created.  Small scale only: every file must fit in 12
    direct blocks and one single-indirect block (268 KB) and everything in
    one block group.
    """
    BS = 1024
    INODE_SIZE = 128
    N_INODES = 64
    it_blocks = (N_INODES * INODE_SIZE + BS - 1) // BS
    first_data = 3 + it_blocks          # 0 boot, 1 sb, 2 gdt, 3.. itable

    img = bytearray(fs_blocks * BS)

    # superblock (fields Ext4Reader reads)
    sb = bytearray(1024)
    struct.pack_into("<I", sb, 0x00, N_INODES)          # inodes_count
    struct.pack_into("<I", sb, 0x04, fs_blocks)         # blocks_count
    struct.pack_into("<I", sb, 0x14, 1)                 # first_data_block
    struct.pack_into("<I", sb, 0x18, 0)                 # log_block_size
    struct.pack_into("<I", sb, 0x20, 8192)              # blocks_per_group
    struct.pack_into("<I", sb, 0x28, N_INODES)          # inodes_per_group
    struct.pack_into("<H", sb, 0x38, 0xEF53)            # magic
    struct.pack_into("<H", sb, 0x58, INODE_SIZE)        # inode_size
    struct.pack_into("<I", sb, 0x60, 0x2)               # incompat: FILETYPE
    img[1024:2048] = sb

    # group descriptor 0: inode table block
    struct.pack_into("<I", img, 2 * BS + 8, 3)

    next_block = [first_data]
    next_ino = [11]                     # first non-reserved inode

    def alloc_blocks(data):
        """The inode's i_block list: 12 direct blocks, then one single-
        indirect block (a game ELF is bigger than 12 KB, PAD-869)."""
        n = max(1, (len(data) + BS - 1) // BS)
        assert n <= 12 + BS // 4, "make_ext2_fs: file too big"
        start = next_block[0]
        next_block[0] += n
        img[start * BS:start * BS + len(data)] = data
        blocks = list(range(start, start + n))
        if n <= 12:
            return blocks
        ind = next_block[0]
        next_block[0] += 1
        for i, b in enumerate(blocks[12:]):
            struct.pack_into("<I", img, ind * BS + 4 * i, b)
        return blocks[:12] + [ind]

    def write_inode(ino, mode, size, blocks):
        off = 3 * BS + (ino - 1) * INODE_SIZE
        struct.pack_into("<H", img, off, mode)
        struct.pack_into("<I", img, off + 4, size)
        struct.pack_into("<I", img, off + 0x20, 0)      # flags
        for i, b in enumerate(blocks):
            struct.pack_into("<I", img, off + 0x28 + 4 * i, b)

    def dir_block(entries):
        """entries: [(ino, name, ftype)] -> one directory data block."""
        out = bytearray()
        for i, (ino, name, ftype) in enumerate(entries):
            nb = name.encode()
            rec = 8 + ((len(nb) + 3) & ~3)
            if i == len(entries) - 1:
                rec = BS - len(out)
            out += struct.pack("<IHBB", ino, rec, len(nb), ftype) + nb
            out += b"\x00" * (rec - 8 - len(nb))
        return bytes(out)

    # build the tree: dirs as {name: (ino, entries)}, files appended later
    tree = {}                           # dir path -> (ino, [(ino,name,ftype)])
    tree[""] = (2, [(2, ".", 2), (2, "..", 2)])

    def ensure_dir(path):
        if path in tree:
            return tree[path][0]
        parent, _, name = path.rpartition("/")
        pino = ensure_dir(parent)
        ino = next_ino[0]
        next_ino[0] += 1
        tree[path] = (ino, [(ino, ".", 2), (pino, "..", 2)])
        tree[parent][1].append((ino, name, 2))
        return ino

    for path, data in files.items():
        parent, _, name = path.rpartition("/")
        ensure_dir(parent)
        ino = next_ino[0]
        next_ino[0] += 1
        write_inode(ino, 0x8000 | 0o644, len(data), alloc_blocks(data))
        tree[parent][1].append((ino, name, 1))

    for path, (ino, entries) in tree.items():
        data = dir_block(entries)
        write_inode(ino, 0x4000 | 0o755, len(data), alloc_blocks(data))

    assert next_block[0] <= fs_blocks, "make_ext2_fs: filesystem full"
    # what a build may still add to it
    struct.pack_into("<I", img, 1024 + 0x0C, fs_blocks - next_block[0])     # free_blocks_count
    struct.pack_into("<H", img, 2 * BS + 12, fs_blocks - next_block[0])     # the group's own count
    return bytes(img)


def make_spike1_sidx(game_dir, image_bin, extra=None):
    """A real FINF ``.sidx`` manifest whose ``<game_dir>/image.bin`` record
    carries the true HMAC + MD5 of *image_bin* (same key/scheme the shipping
    sidx module validates); *extra* ``{path: bytes}`` adds a record per
    file (the game program's, PAD-869)."""
    import hashlib
    import hmac as hmac_mod

    from pinball_decryptor.plugins.stern.sidx import SIDX_KEY

    files = [("%s/image.bin" % game_dir, image_bin)] + list(
        (extra or {}).items())
    paths = b"".join(p.encode() + b"\x00" for p, _d in files)
    recs = b""
    for _p, data in files:
        payload = bytearray(57)
        struct.pack_into("<I", payload, 4, len(data))
        struct.pack_into("<I", payload, 12, len(data))
        payload[21:41] = hmac_mod.new(SIDX_KEY, data, hashlib.sha1).digest()
        payload[41:57] = hashlib.md5(data).digest()
        recs += b"FINF" + struct.pack("<I", len(payload)) + bytes(payload)
    return (b"SIDX" + b"\x00" * 0x34
            + b"STRS" + struct.pack("<I", len(paths)) + paths + recs)


def make_spike1_game_elf(texts=("SELECT SONG", "BLACK DIAMOND"),
                         spare=True):
    """A tiny static-armel-shaped Spike 1 game ELF (PAD-869): a text PT_LOAD
    holding *texts* as NUL-separated C strings, a data PT_LOAD holding one
    five-language ``lang_text`` group (5 pointers + NULL) per text, the
    page-aligned hole between them, PT_NOTE / PT_GNU_STACK headers, and an
    unloaded ``.debug_frame`` section (*spare*) longer text can be mapped
    from.  Returns ``(elf_bytes, {text: string_va})``."""
    page = 0x1000
    raw = bytearray(17 * page)      # spike1 only takes a game ELF >= 64 KB
    # the strings at 0x100 in the text segment (va 0x8000 + offset)
    vas, off = {}, 0x100
    for t in texts:
        off += 1
        vas[t] = 0x8000 + off
        raw[off:off + len(t)] = t.encode("latin1")
        off += len(t) + 3                   # some NUL padding after each
    # the lang_text groups at file 0x1000 (va 0x11000)
    o = page
    for t in texts:
        for _ in range(5):
            struct.pack_into("<I", raw, o, vas[t])
            o += 4
        o += 4                              # the NULL that ends a group
    names = b"\x00.debug_frame\x00.shstrtab\x00"
    shstr_off = 5 * page
    raw[shstr_off:shstr_off + len(names)] = names
    shoff = shstr_off + 0x100
    secs = [(0, 0, 0, 0)]
    if spare:
        secs.append((1, 1, 2 * page, 3 * page))         # .debug_frame
    secs.append((names.index(b".shstrtab"), 3, shstr_off, len(names)))
    for i, (nm, typ, so, sz) in enumerate(secs):
        struct.pack_into("<10I", raw, shoff + i * 40, nm, typ, 0, 0, so, sz,
                         0, 0, 1, 0)
    phdrs = [(1, 0, 0x8000, page, page, 5, page),           # text
             (1, page, 0x11000, page, 2 * page, 6, page),   # data (+bss)
             (4, 0x100, 0x8100, 0x20, 0x20, 4, 4),          # PT_NOTE
             (0x6474E551, 0, 0, 0, 0, 7, 0x10)]             # PT_GNU_STACK
    raw[0:16] = b"\x7fELF\x01\x01\x01" + b"\x00" * 9
    struct.pack_into("<HHIIIIIHHHHHH", raw, 16, 2, 40, 1, 0x8000, 0x34,
                     shoff, 0x5000000, 0x34, 32, len(phdrs), 40, len(secs),
                     len(secs) - 1)
    for i, (t, po, va, fs, ms, fl, al) in enumerate(phdrs):
        struct.pack_into("<8I", raw, 0x34 + i * 32, t, po, va, va, fs, ms,
                         fl, al)
    return bytes(raw), vas


def make_spike1_pictures(base):
    """A Spike 1 picture area (PAD-870) to sit at file offset *base* of an
    ``image.bin``: one font (``A``, ``B``: 4x3 raw glyphs) and a seven-entry
    picture table - the two glyphs, a raw 16x8 still, a row run-length
    keyframe (flag 4) with a row delta on it, a column run-length frame and a
    4-bit frame, records 8-byte aligned.  Returns ``(area bytes, layout
    kwargs for spike1_images.Layout, {number: frame})``."""
    import numpy as np

    from pinball_decryptor.plugins.pinmame_classic import sam_anim

    yy, xx = np.mgrid[:8, :16]
    glyph_a = np.array([[0, 15, 15, 0], [15, 0, 0, 15], [15, 15, 15, 15]],
                       np.uint8)
    glyph_b = np.array([[15, 15, 15, 0], [15, 15, 0, 15], [15, 15, 15, 0]],
                       np.uint8)
    still = ((xx + yy) % 16).astype(np.uint8)
    key = np.where(xx < 8, 0, 15).astype(np.uint8)
    key[3, 2] = sam_anim.TRANSPARENT
    delta = key.copy()
    delta[4:6, 4:12] = 9
    col = np.zeros((8, 16), np.uint8)
    col[2:6, 3:13] = 7
    nib = ((xx * 3 + yy) % 16).astype(np.uint8)
    frames = {0: glyph_a, 1: glyph_b, 2: still, 3: key, 4: delta, 5: col,
              6: nib}

    def rec(rid, flags, fmt, body, f):
        h, w = f.shape
        return struct.pack("<IIhhB", rid, flags, w, h, fmt) + body

    def scan(f, colm=False):
        return sam_anim._to_scan(f, colm)

    nib_px = nib.reshape(-1)
    recs = [
        rec(1, 0, 0, glyph_a.tobytes(), glyph_a),
        rec(2, 0, 0, glyph_b.tobytes(), glyph_b),
        rec(3, 0, 0, still.tobytes(), still),
        rec(10, 4, 7, sam_anim.rle_encode(scan(key)), key),
        rec(11, 0, 9, sam_anim.delta_encode(scan(key), scan(delta)), delta),
        rec(20, 0, 1, sam_anim.rle_encode(scan(col, True)), col),
        rec(30, 0, 12, (nib_px[0::2] | (nib_px[1::2] << 4))
            .astype(np.uint8).tobytes(), nib),
    ]
    fonts = base
    charset = base + 0x20
    glyphs = base + 0x28
    table = base + 0x48
    at = base + 0x80
    offs = []
    area = bytearray(0x80)
    for r in recs:
        offs.append(at)
        area += r + bytes((-len(r)) % 8)
        at = base + len(area)
    struct.pack_into("<4Q", area, 0, charset, glyphs, 3, 0)
    area[0x20:0x24] = b"AB\x00\x00"
    struct.pack_into("<QqQq", area, 0x28, offs[0], 0, offs[1], 0)
    struct.pack_into("<7Q", area, 0x48, *offs)
    return bytes(area), dict(table=table, count=len(recs), fonts=fonts,
                             font_count=1), frames


def add_spike1_pictures(image_bin):
    """*image_bin* (:func:`make_spike1_image_bin`) with the picture area of
    :func:`make_spike1_pictures` appended, header2's size word kept true.
    Returns ``(blob, layout kwargs, frames)``."""
    from pinball_decryptor.plugins.stern import spike1
    base = (len(image_bin) + 7) & ~7
    area, lay, frames = make_spike1_pictures(base)
    blob = bytearray(image_bin) + bytes(base - len(image_bin)) + area
    h2 = spike1.find_header2(image_bin)
    struct.pack_into("<Q", blob, h2 + 32, len(blob) - 5)
    return bytes(blob), lay, frames


def make_spike1_picture_elf(hooks):
    """A >= 64 KB ARM ELF32 whose symbol table names *hooks* (``{name:
    (value, size)}``, a .data word each), the way the Spike 1 game program
    names ``hook_image_table_flash_offset`` and the rest (PAD-870)."""
    shdr = struct.Struct("<IIIIIIIIII")
    sym = struct.Struct("<IIIBBH")
    data_va, data_off = 0x2000, 0x2000
    data = bytearray()
    strtab = bytearray(b"\x00")
    syms = sym.pack(0, 0, 0, 0, 0, 0)
    for name, (value, size) in hooks.items():
        va = data_va + len(data)
        data += struct.pack("<Q" if size == 8 else "<I", value)
        syms += sym.pack(len(strtab), va, size, 1, 0, 1)
        strtab += name.encode() + b"\x00"
    str_off, sym_off, shoff = 0x3000, 0x6000, 0x9000
    raw = bytearray(0x10000 + 0x100)
    raw[data_off:data_off + len(data)] = data
    raw[str_off:str_off + len(strtab)] = strtab
    raw[sym_off:sym_off + len(syms)] = syms
    raw[0:16] = b"\x7fELF\x01\x01\x01" + b"\x00" * 9
    struct.pack_into("<HHIIIIIHHHHHH", raw, 16, 2, 40, 1, 0x8000, 0, shoff,
                     0x5000000, 0x34, 32, 0, shdr.size, 4, 0)
    sh = shdr.pack(0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    sh += shdr.pack(0, 1, 3, data_va, data_off, len(data), 0, 0, 8, 0)
    sh += shdr.pack(0, 3, 0, 0, str_off, len(strtab), 0, 0, 1, 0)
    sh += shdr.pack(0, 2, 0, 0, sym_off, len(syms), 2, 0, 4, sym.size)
    raw[shoff:shoff + len(sh)] = sh
    return bytes(raw)


def make_spike1_card(out_path, game_dir="GAME_LE", game_elf=None,
                     fs_blocks=1000, **image_kwargs):
    """A complete synthetic Spike 1 card: the fixed MBR/EBR signature with a
    real ext2 filesystem on the first logical partition holding
    ``<game_dir>/image.bin`` (from :func:`make_spike1_image_bin`) and a valid
    ``/spk/index/<game_dir>-0_1.sidx``.  Returns ``(out_path, expected,
    image_bin)`` — enough to run extract_all / write_image / revert_assets
    end to end without a multi-GB fixture.  ``pictures=True`` appends the
    DMD picture area of :func:`add_spike1_pictures` (PAD-870).
    *fs_blocks* is the partition in 1 KB blocks: what the files leave of it
    is the room a build has."""
    pictures = image_kwargs.pop("pictures", False)
    image_bin, expected = make_spike1_image_bin(**image_kwargs)
    if pictures:
        image_bin = add_spike1_pictures(image_bin)[0]
    sidx = make_spike1_sidx(game_dir, image_bin,
                            {"%s/game" % game_dir: game_elf}
                            if game_elf else None)
    fs = make_ext2_fs({
        "%s/image.bin" % game_dir: image_bin,
        "%s/game" % game_dir: game_elf or b"\x7fELF" + b"\x00" * 60,
        "spk/index/%s-0_1.sidx" % game_dir: sidx,
    }, fs_blocks=fs_blocks)
    make_spike1_mbr(out_path)
    with open(out_path, "r+b") as f:
        f.seek((16384 + 8) * 512)       # first logical partition
        f.write(fs)
    return out_path, expected, image_bin


# ---------------------------------------------------------------------------
# Pedretti Funhouse 2.0 kit .code (PAD-2105)
# ---------------------------------------------------------------------------

FH2_SOUND = "/voice/0047385396-0518_vo_gangway/vo_gangway.ogg"
FH2_MUSIC = "/music/0000000001-0001_mus_main/mus_main.ogg"


def make_pspack(name="Funhouse_20", key=0x40, sounds=None):
    """A PinSound ``.pspack``: header, index, data, the whole file XOR'd
    with *key*.  Each sound gets a ``__PREVIEW.ogg`` twin (XOR'd with the
    key a second time, as the kit's are) and the pack carries an opaque
    ``config.pinsound`` entry, as the real ones do."""
    sounds = sounds or {FH2_SOUND: b"OggS-gangway-2.0",
                        FH2_MUSIC: b"OggS-main-music"}
    entries = [(3, 0, "config.pinsound", b"\x8a\x01secretbox-blob")]
    for i, (path, blob) in enumerate(sounds.items()):
        entries.append((1, 100 + i, path, blob))
        entries.append((2, 100 + i, path[:-4] + "__PREVIEW.ogg",
                        bytes(b ^ key for b in blob)))
    data, index, off = b"", "", 0
    for typ, addr, path, blob in entries:
        index += (f"type\t{typ}|offset\t{off}|size\t{len(blob)}|addr\t{addr}"
                  f"|filepath\t{path}|\n")
        data += blob
        off += len(blob)
    head_len = len(f"PINSOUNDPSPACK\n2\n{name}\n1606000000\n{0:012d}\n"
                   f"0.0\n0.0.0\n\nEOH\n")
    body = index.encode() + b"\nEOM\n" + data
    head = (f"PINSOUNDPSPACK\n2\n{name}\n1606000000\n"
            f"{head_len + len(body):012d}\n0.0\n0.0.0\n\nEOH\n").encode()
    return bytes(b ^ key for b in head + body)


#: Funhouse 2.0 asset files in the synthetic update (PAD-2163): name ->
#: (bytes, checked by the game program).  The font sheet's check is shared
#: with a second sheet, as score_big/flare are in the real 1.0 program.
FH2_ASSETS = {
    "update/pinball/assets/fh2/videos/attract.mp4":
        (b"\x00\x00\x00\x18ftypmp42-attract", True),
    "update/pinball/assets/fh2/videos/amode/speedrun.mp4":
        (b"\x00\x00\x00\x18ftypmp42-speedrun", False),
    "update/pinball/assets/fh2/pictures/rudy.png":
        (b"\x89PNG-rudy", True),
    "update/pinball/assets/fh2/generated_fonts/score/score.png":
        (b"\x89PNG-score", True),
}


def make_fh2_program(assets=None, extra_hashes=()):
    """A stand-in for the kit's ``pinterface``: an ELF-ish blob holding each
    checked asset's path and SHA-256 as plain strings, as the real one
    does, padded between them."""
    import hashlib
    assets = FH2_ASSETS if assets is None else assets
    out = b"\x7fELF-arm-game\0ASSET CHECK\0FAILED\0"
    for name, (blob, hashed) in assets.items():
        if hashed:
            out += (name.split("pinball/", 1)[1].encode() + b"\0\0\0"
                    + hashlib.sha256(blob).hexdigest().encode() + b"\0")
    for h in extra_hashes:
        out += h.encode() + b"\0"
    return out + b"\0" * 16


def make_fh2_code(out_path, packs=None, with_packs=True, assets=None,
                  program=None, mtime=0):
    """A Funhouse 2.0 kit update: gzip tar of ``update/`` holding the game
    program, its asset files (*assets*, default :data:`FH2_ASSETS`) and
    (unless *with_packs* is False, like the kit's 1.1 patch) the sound
    packs ``{name: (key, sounds)}``.  *program* is the ``pinterface``
    bytes (default: one checking *assets*), *mtime* every member's time."""
    from pathlib import Path
    out_path = Path(out_path)
    packs = packs or {"Funhouse_20": (0x40, None)}
    assets = FH2_ASSETS if assets is None else assets
    if program is None:
        program = make_fh2_program(assets)
    files = [("update/pinball/pinterface", program, 0o755)]
    files += [(n, b, 0o644) for n, (b, _) in assets.items()]
    if with_packs:
        files[:0] = [(f"update/{n}.pspack", make_pspack(n, k, s), 0o644)
                     for n, (k, s) in packs.items()]
    with tarfile.open(out_path, "w:gz", format=tarfile.GNU_FORMAT) as tar:
        dirs = set()
        for name, blob, mode in files:
            parts = name.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                d = "/".join(parts[:i])
                if d not in dirs:
                    dirs.add(d)
                    ti = tarfile.TarInfo(d)
                    ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                    ti.uname = ti.gname = "janos"
                    ti.mtime = mtime
                    tar.addfile(ti)
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(blob), mode
            ti.uname = ti.gname = "janos"
            ti.mtime = mtime
            tar.addfile(ti, io.BytesIO(blob))
    return out_path


# ---------------------------------------------------------------------------
# Pedretti Tales of the Arabian Nights Remake update zip (PAD-2106)
# ---------------------------------------------------------------------------

#: (name, w, h, extra0, pixels) of the synthetic TOTAN pictures: a 16-bit
#: picture (0x0020 = see-through) and a 32-bit one (bytes B, G, R, A)
TOTAN_PICTURES = (
    ("genie", 4, 2, 0,
     [0xF800, 0x07C0, 0x001F, 0x0020, 0xFFDF, 0x0000, 0x0020, 0x8410]),
    ("spark", 2, 1, 0x80000, bytes([0, 0, 255, 255, 255, 0, 0, 128])),
)
TOTAN_SOUNDS = (("TUNE_GENIE", 4800), ("SD_LAMP", 2400))


def make_cc_usb_so(sounds):
    """An encrypted CGC sound bank (usb.so) holding *sounds* ([(name, pcm)])
    laid out the way CGC's is: records in order, zero fill after each,
    hdr[8]^hdr[0xc] = size."""
    from pinball_decryptor.plugins.cgc import cc_usb_audio as U
    dec = bytearray(16 + len(sounds) * 0x58)
    struct.pack_into("<4I", dec, 0, len(sounds), 0x180A070A, 0, 0x6C84)
    for i, (name, pcm) in enumerate(sounds):
        o = 16 + i * 0x58
        dec[o + 4:o + 4 + len(name)] = name.encode()
        struct.pack_into("<4I", dec, o + 0x44, len(dec),
                         U.frames_for(len(pcm) // 2), len(pcm), len(pcm) // 2)
        dec += pcm + b"\x00" * 800
    struct.pack_into("<I", dec, 8, len(dec) ^ 0x6C84)
    return U._dcs_encrypt(bytes(dec))


def _totan_pp(entries):
    """A minimal aarch64 ELF holding the picture index as ``game_art``."""
    table = b"".join(
        name.encode().ljust(32, b"\x00")
        + struct.pack("<5I", w, h, 0, doff, extra0) + b"\x00" * 8
        for name, w, h, doff, extra0 in entries)
    strtab = b"\x00game_art\x00"
    sym = (b"\x00" * 24
           + struct.pack("<IBBHQQ", 1, 0x11, 0, 1, 0x10000, len(table)))
    data_off = 64
    sym_off = data_off + len(table)
    str_off = sym_off + len(sym)
    sh_off = (str_off + len(strtab) + 7) & ~7
    shdrs = b"\x00" * 64 + b"".join(
        struct.pack("<IIQQQQIIQQ", 0, t, flags, addr, off, size, link, 0, 8,
                    ent)
        for t, flags, addr, off, size, link, ent in (
            (1, 3, 0x10000, data_off, len(table), 0, 0),
            (2, 0, 0, sym_off, len(sym), 3, 24),
            (3, 0, 0, str_off, len(strtab), 0, 0)))
    ehdr = (b"\x7fELF\x02\x01\x01" + b"\x00" * 9
            + struct.pack("<HHIQQQIHHHHHH", 2, 0xB7, 1, 0, 0, sh_off, 0, 64,
                          0, 0, 64, 4, 0))
    body = ehdr + table + sym + strtab
    return body.ljust(sh_off, b"\x00") + shdrs


def _totan_dtt(words):
    """A ``NADP`` picture archive whose ``newimg.bin`` holds *words*."""
    from pinball_decryptor.plugins.cgc import cc_art
    member = words
    body = (b"wmsimg.bin".ljust(16, b"\x00") + struct.pack("<I", 4)
            + b"\x00" * 12 + b"\x00" * 4
            + b"newimg.bin".ljust(16, b"\x00") + struct.pack("<I", len(member))
            + b"\x00" * 12 + member)
    payload = cc_art.cgc_reobfuscate(body)
    crc = cc_art._pin_crc(b"NADP", 0xFFFFFFFF)
    crc = cc_art._pin_crc(payload, crc)
    return struct.pack("<I", crc) + b"NADP" + b"\x00" * 8 + payload


def make_totan_zip(out_path, root=""):
    """A TOTAN Remake update zip shaped like Pedretti's: ``update/pp``,
    ``version.json``, ``andata/{dtt,i2c,usb}.so`` and an updater script,
    all under *root* (``""`` or ``"<dir>/"``)."""
    import zipfile
    words, entries = b"", []
    for name, w, h, extra0, px in TOTAN_PICTURES:
        entries.append((name, w, h, len(words) // 2, extra0))
        words += px if isinstance(px, bytes) else struct.pack(
            f"<{len(px)}H", *px)
    sounds = [(n, bytes((i * (k + 3)) & 0xFF for i in range(2 * k)))
              for n, k in TOTAN_SOUNDS]
    files = {
        "update/pp": _totan_pp(entries),
        "update/version.json": b'{"version":"0.9.92"}',
        "update/andata/dtt.so": _totan_dtt(words),
        "update/andata/i2c.so": b"\xff" * 0x4000,
        "update/andata/usb.so": make_cc_usb_so(sounds),
        "update/game-updater-v2/game-update.sh": b"#!/bin/sh\n",
    }
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob in files.items():
            z.writestr(root + name, blob)
    return out_path
