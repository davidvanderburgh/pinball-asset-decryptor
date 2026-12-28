"""Stern Spike 2 ``.sidx`` manifest regeneration.

Every moddable file on the data partition is indexed in ``/spk/index/<title>.sidx``
by a per-file record carrying the file's size, a keyed **HMAC-SHA1** digest, and a
plain **MD5**.  Stern's ``spk`` re-validates these; a mod with a stale record fails
SD validation.  So after a size-neutral Write we recompute the changed file's
record with the manifest's global validation key.

Two record formats exist in the wild — **same keyed scheme, different layout**, and
a given manifest uses one throughout:

  * ``FI64`` (80-byte payload): ``HMAC-SHA1(K, file)`` @37, ``MD5(file)`` @57.
    Led Zeppelin, Godzilla, Metallica, Batman, Elvira, …
  * ``FINF`` (60-byte payload): ``HMAC-SHA1(K, file)`` @21, ``MD5(file)`` @41.
    TMNT, Deadpool, King Kong, Munsters, Avengers, Jurassic Park, …

The split is per-title (NOT chronological). Sizes are unchanged (size-neutral) so
only the two digest fields need rewriting.  ``K`` was recovered by
reverse-engineering the validator and verified global across cards and both
formats (it reproduces real stored digests, including ``image.bin``).

The header word @0x34 (live on FINF cards, ``0xffffffff`` on FI64) is intentionally
left untouched: disassembly of both on-card ``.sidx`` parsers (``spk`` and the
``spike_menu`` shell) and the game firmware shows none of them read offset 0x34,
and a hardware test forcing it to ``0xffffffff`` still failed — it is not an
enforced integrity word.
"""

import hashlib
import hmac
import os
import struct

# Global Spike 2 SIDX manifest HMAC-SHA1 key (16 bytes).
SIDX_KEY = bytes.fromhex("8e1f5543c2f54a11673a282a2f87c006")

# Per-format record payload field offsets: ``tag -> (hmac_off, md5_off)``.  Both
# carry a 20-byte HMAC-SHA1(K, file) then a 16-byte MD5(file), just at different
# offsets within the record's payload.  Verified 300/300 on real cards of each
# format (Led Zeppelin = FI64, TMNT = FINF).
_FORMATS = {"FI64": (37, 57), "FINF": (21, 41)}
_HMAC_LEN = 20
_MD5_LEN = 16

# Per-format file-SIZE fields: ``tag -> (struct_fmt, offset, offset, ...)``.
# Every record stores its file's size TWICE, and both copies have to move
# together or the manifest disagrees with itself.  Recovered by correlating
# each record against the real on-card file size and keeping only the offsets
# that matched every record: all 9704 on an Elvira 1.13.0 card (FI64) and all
# 1349 on a TMNT Pro 1.58.0 card (FINF).  Only needed by a write that changes a
# file's length -- everything else on a Spike 2 card is size-neutral.
_SIZE_FIELDS = {"FI64": ("<Q", 8, 24), "FINF": ("<I", 4, 12)}


def find_sidx(reader):
    """Locate the ``/spk/index/*.sidx`` manifest on *reader*'s partition.

    Returns ``(path, inode)`` or ``(None, None)``.  The manifest lives on the
    same data partition as ``image.bin`` (verified), so the caller's existing
    reader can both find and patch it.

    PAD-1100: the primary image's own (``/spk/index`` at the partition root,
    never a compact multi-boot card's ``img1/spk/index``), and of several
    there the newest (:func:`.info.index_name`).

    PAD-2595: that folder is looked in first.  The walk of the whole card, for one that keeps
    its index lower down, reads the record of every file on it: 7 to 11 s of a build whose
    stock card is on a hard disk and no longer in Windows' memory.
    """
    from .info import index_name, other_image_path
    folder = getattr(reader, "folder_inode", lambda _path: None)("/spk/index")
    if folder is not None:
        here = {path[1:]: ("/spk/index" + path, node) for path, _ino, node
                in reader.iter_regular_files(root_ino=folder, min_size=1, max_depth=0)
                if path.endswith(".sidx")}
        if here:
            return here[index_name(here)]
    root, deeper = {}, None
    for path, ino, node in reader.iter_regular_files(min_size=1, max_depth=20):
        if not path.endswith(".sidx") or "/spk/index/" not in path \
                or other_image_path(path):
            continue
        if path.startswith("/spk/index/") and path.count("/") == 3:
            root[path.rsplit("/", 1)[-1]] = (path, node)
        elif deeper is None:
            deeper = (path, node)         # a layout with the tree lower down
    if root:
        return root[index_name(root)]
    return deeper or (None, None)


def parse_records(data):
    """Parse a ``.sidx`` into ``{path: payload_offset}`` + header CRC + format.

    Records follow the ``STRS`` path block, each ``<tag>`` + u32 len + payload,
    where ``<tag>`` is ``FI64`` or ``FINF`` (one format per manifest); record *i*
    belongs to path *i*.  Paths have no leading slash (e.g.
    ``led_zeppelin_pro/image.bin``).  Returns ``({}, None, None)`` if it isn't a
    recognised sidx.  The returned ``fmt`` ("FI64"/"FINF") selects the digest
    offsets for :func:`record_field_writes`.
    """
    si = data.find(b"STRS")
    if si < 0 or len(data) < 0x38:
        return {}, None, None
    strs_len = struct.unpack_from("<I", data, si + 4)[0]
    paths = [p for p in data[si + 8:si + 8 + strs_len].split(b"\x00") if p]
    pos = si + 8 + strs_len
    # Every record in a manifest shares one tag — read it from the first record.
    tag = data[pos:pos + 4].decode("latin1")
    if tag not in _FORMATS:
        return {}, None, None
    tag_b = tag.encode("latin1")
    payload_offs = []
    while pos + 8 <= len(data) and data[pos:pos + 4] == tag_b:
        ln = struct.unpack_from("<I", data, pos + 4)[0]
        payload_offs.append(pos + 8)
        pos += 8 + ln
    recs = {paths[i].decode("latin1"): payload_offs[i]
            for i in range(min(len(paths), len(payload_offs)))}
    hdr_crc = struct.unpack_from("<I", data, 0x34)[0]
    return recs, hdr_crc, tag


def digests(data):
    """``(HMAC-SHA1(K, data), MD5(data))`` for an in-memory file."""
    return (hmac.new(SIDX_KEY, data, hashlib.sha1).digest(),
            hashlib.md5(data).digest())


#: PAD-1777: the open :class:`one_build` memos, ``{(path, size, mtime_ns):
#: (hmac, md5)}``; outside a build there are none and every file is hashed
_BUILD_MEMOS = []


class one_build:
    """For the length of one card build, :func:`digests_file` hashes a file
    once: the build hashes every grown and staged file for its own manifest
    edits and again when it writes the new manifest (8 s of an unchanged
    Godzilla build).  A file is known by its identity (or path), size and modification
    time, so one rewritten in between is hashed again."""

    def __enter__(self):
        _BUILD_MEMOS.append({})
        return self

    def __exit__(self, *exc):
        _BUILD_MEMOS.pop()
        return False


def _stamp(path):
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return None
    # the file itself where the system says which it is: the build names one
    # file both with and without the long-path prefix
    who = ((st.st_dev, st.st_ino) if st.st_ino else
           os.path.normcase(os.path.abspath(os.fspath(path))))
    return (who, st.st_size, st.st_mtime_ns)


def digests_file(path, chunk=1 << 20):
    """:func:`digests` streamed from a file on disk.

    A size-neutral write already holds its replacement in memory, but a
    resizing one (Partition Explorer's Replace) hands the file to the ext4
    driver without ever reading it, and that file can be any size — so its
    record is hashed off the disk rather than pulled into RAM.  Inside
    :class:`one_build` a file already hashed is not read again.
    """
    memo = _BUILD_MEMOS[-1] if _BUILD_MEMOS else None
    key = _stamp(path) if memo is not None else None
    if key is not None and key in memo:
        return memo[key]
    got = _hash_file(path, chunk)
    if key is not None and _stamp(path) == key:     # unchanged while it was read
        memo[key] = got
    return got


def digests_ahead(paths):
    """Hash *paths* side by side into the open build's memo, so each
    :func:`digests_file` that follows finds its answer there (PAD-2327: a
    fresh build with modes hashed 20 s of files one after another).  Outside
    :class:`one_build` there is no memo to fill, and nothing is read."""
    if not _BUILD_MEMOS:
        return
    from ...core import side_by_side
    side_by_side.ahead(digests_file, paths, name="digests-ahead")


def known_md5(path):
    """The hex MD5 of *path* if this build's :func:`digests_file` has
    already hashed this version of it, else ``None``: the build's record
    takes the staged files' MD5s from here rather than reading them again
    (7 s of an unchanged Godzilla build, PAD-1777)."""
    if not _BUILD_MEMOS:
        return None
    key = _stamp(path)
    got = _BUILD_MEMOS[-1].get(key) if key is not None else None
    return got[1].hex() if got is not None else None


def _hash_file(path, chunk):
    h = hmac.new(SIDX_KEY, digestmod=hashlib.sha1)
    m = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
            m.update(b)
    return h.digest(), m.digest()


def manifest_files(data):
    """``{path: (size, md5_hex)}`` for every record in a ``.sidx``, else ``{}``.

    The manifest already stores each indexed file's size and MD5 (the fields
    :func:`record_field_writes` refreshes after a Write), so two cards can be
    diffed file-by-file from their manifests alone — no hashing of the cards
    themselves.  Used by the Compare tab.  A record whose payload is truncated
    is skipped rather than reported with junk digests.
    """
    recs, _crc, fmt = parse_records(data)
    if not recs:
        return {}
    _hmac_off, md5_off = _FORMATS[fmt]
    size_fmt, size_off = _SIZE_FIELDS[fmt][0], _SIZE_FIELDS[fmt][1]
    out = {}
    for path, po in recs.items():
        md5 = data[po + md5_off:po + md5_off + _MD5_LEN]
        if len(md5) < _MD5_LEN:
            continue
        try:
            size = struct.unpack_from(size_fmt, data, po + size_off)[0]
        except struct.error:
            continue
        out[path] = (size, md5.hex())
    return out


def record_field_writes(payload_off, hmac_digest, md5_digest, fmt="FI64",
                        size=None):
    """Sidx-file-relative ``[(offset, bytes), ...]`` to write one record's
    HMAC + MD5 for format *fmt* ("FI64"/"FINF").  The caller maps these through
    the sidx inode to disk.

    Pass *size* only when the write changes the file's LENGTH (the blip-free
    firmware cave is the one case -- it appends a segment to ``game_real``);
    both stored copies of the size are then rewritten alongside the digests.
    Leaving it ``None`` keeps the record's existing size, which is correct for
    every size-neutral write.
    """
    hmac_off, md5_off = _FORMATS.get(fmt, _FORMATS["FI64"])
    out = [(payload_off + hmac_off, hmac_digest),
           (payload_off + md5_off, md5_digest)]
    if size is not None:
        packfmt, *offs = _SIZE_FIELDS.get(fmt, _SIZE_FIELDS["FI64"])
        if struct.calcsize(packfmt) == 4 and size > 0xFFFFFFFF:
            raise ValueError(
                "%s .sidx records store a 32-bit size; %d does not fit"
                % (fmt, size))
        for o in offs:
            out.append((payload_off + o, struct.pack(packfmt, size)))
    return out
