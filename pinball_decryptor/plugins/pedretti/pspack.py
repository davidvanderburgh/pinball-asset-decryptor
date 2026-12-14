"""PinSound ``.pspack`` sound packs (PAD-2105).

The Funhouse 2.0 kit (Pedretti Gaming's "Rudy's Nightmare") plays its sound
on a PinSound XL board; its update carries the sound as two packs,
``update/Funhouse_20.pspack`` (the kit's own) and
``update/Funhouse_Original.pspack`` (the 1990 game's).

A pack is one file, every byte XOR'd with a single key byte that differs per
pack (0x40, 0xB5); it decodes to a text header, a text index and the data::

    PINSOUNDPSPACK\\n 2\\n <name>\\n <id>\\n <total size, 12 digits>\\n
    0.0\\n 0.0.0\\n \\n EOH\\n
    type\\t1|offset\\t0|size\\t3380|addr\\t0|filepath\\t/config.pinsound|\\n
    ... one line per entry ...
    \\n EOM\\n
    <data: each entry at offset from here>

Type 1 entries are plain OGG files (``/voice/<addr>-<nnnn>_<name>/<file>.ogg``,
likewise sfx, jingle, music).  Most have a type 2 twin, ``<file>__PREVIEW.ogg``:
a smaller copy of the same sound whose bytes are XOR'd with the key once more.
``/config.pinsound`` (type 1) and ``config.pinsound`` (type 3) are encrypted
and are carried through untouched.  The game asks for a sound by its ``addr``, so a sound is
replaced by putting new data under the same entry.  Nothing in the pack is a
checksum of its data: the header's total size is the one field that follows
the data.
"""

import os

MAGIC = b"PINSOUNDPSPACK"
_EOH = b"\nEOH\n"
_EOM = b"\nEOM\n"


class PackError(ValueError):
    """Not a PinSound pack, or a damaged one."""


def pack_key(first_byte):
    """The XOR key of a pack whose first byte is *first_byte*."""
    return first_byte ^ MAGIC[0]


def _xor(data, key):
    if not key:
        return bytes(data)
    table = bytes(b ^ key for b in range(256))
    return bytes(data).translate(table)


def is_pspack(head):
    """True if *head* (a pack's first bytes) decodes to the pack magic."""
    if len(head) < len(MAGIC):
        return False
    return _xor(head[:len(MAGIC)], pack_key(head[0])) == MAGIC


class Entry:
    __slots__ = ("type", "offset", "size", "addr", "filepath")

    def __init__(self, type, offset, size, addr, filepath):
        self.type = type
        self.offset = offset
        self.size = size
        self.addr = addr
        self.filepath = filepath

    @property
    def relpath(self):
        """The entry's path with no leading slash (``voice/.../x.ogg``)."""
        return self.filepath.lstrip("/")


class Pack:
    """A decoded pack: header fields, entries in index order, and a reader
    for each entry's data."""

    def __init__(self, key, header, entries, data, data_base):
        self.key = key
        self.header = header          # list of str, the lines before EOH
        self.entries = entries
        self._data = data             # the whole decoded pack (bytes)
        self._base = data_base

    @property
    def name(self):
        return self.header[2] if len(self.header) > 2 else ""

    def read(self, entry):
        start = self._base + entry.offset
        return self._data[start:start + entry.size]


def parse(raw):
    """Decode a pack from its file bytes *raw*."""
    if not is_pspack(raw[:32]):
        raise PackError("not a PinSound sound pack")
    key = pack_key(raw[0])
    data = _xor(raw, key)
    eoh = data.find(_EOH)
    if eoh < 0:
        raise PackError("pack header has no end")
    header = data[:eoh].decode("latin-1").split("\n")
    pos = eoh + len(_EOH)
    eom = data.find(_EOM, pos - 1)
    if eom < 0:
        raise PackError("pack index has no end")
    entries = []
    for line in data[pos:eom].decode("latin-1").split("\n"):
        if not line:
            continue
        fields = {}
        for part in line.rstrip("|").split("|"):
            k, _, v = part.partition("\t")
            fields[k] = v
        try:
            entries.append(Entry(int(fields["type"]), int(fields["offset"]),
                                 int(fields["size"]), int(fields["addr"]),
                                 fields["filepath"]))
        except (KeyError, ValueError):
            raise PackError(f"bad pack index line: {line[:80]!r}")
    base = eom + len(_EOM)
    for e in entries:
        if e.offset < 0 or base + e.offset + e.size > len(data):
            raise PackError(f"pack entry runs past the end: {e.filepath}")
    return Pack(key, header, entries, data, base)


def read_file(path):
    with open(path, "rb") as f:
        return parse(f.read())


def build(pack, replace=None):
    """The pack's file bytes, with each entry whose ``relpath`` is a key of
    *replace* holding that value (bytes) as its data.  The data is laid out
    in the original's offset order; an unchanged pack rebuilds byte for
    byte."""
    replace = replace or {}
    unknown = set(replace) - {e.relpath for e in pack.entries}
    if unknown:
        raise PackError("not in the pack: " + ", ".join(sorted(unknown)))
    order = sorted(pack.entries, key=lambda e: e.offset)
    blobs, new = [], {}
    off = 0
    for e in order:
        blob = replace.get(e.relpath)
        if blob is None:
            blob = pack.read(e)
        new[id(e)] = (off, len(blob))
        blobs.append(blob)
        off += len(blob)
    lines = []
    for e in pack.entries:
        o, s = new[id(e)]
        lines.append(f"type\t{e.type}|offset\t{o}|size\t{s}|addr\t{e.addr}"
                     f"|filepath\t{e.filepath}|\n")
    index = "".join(lines).encode("latin-1")
    header = list(pack.header)

    def head(total):
        h = list(header)
        if len(h) > 4:
            h[4] = str(total).zfill(len(header[4]) or 12)
        return "\n".join(h).encode("latin-1") + _EOH

    body_len = len(index) + len(_EOM) + off
    total = len(head(0)) + body_len
    out = head(total) + index + _EOM + b"".join(blobs)
    if len(out) != total:
        raise PackError("pack size field does not add up")
    return _xor(out, pack.key)


PREVIEW_SUFFIX = "__PREVIEW.ogg"
TYPE_SOUND = 1
TYPE_PREVIEW = 2


def sound_entries(pack):
    """The pack's sounds: its type 1 OGG entries (no previews, no config)."""
    return [e for e in pack.entries
            if e.type == TYPE_SOUND and e.relpath.lower().endswith(".ogg")]


def preview_of(relpath):
    """The relpath of the preview twin of sound *relpath*."""
    return relpath[:-len(".ogg")] + PREVIEW_SUFFIX


def sound_replacements(pack, sounds):
    """*sounds* ``{sound relpath: OGG bytes}`` as a :func:`build` replace
    dict that also puts the new sound in each one's preview twin, so the
    board never has an old preview of a replaced sound."""
    previews = {e.relpath for e in pack.entries if e.type == TYPE_PREVIEW}
    out = {}
    for rel, blob in sounds.items():
        out[rel] = blob
        twin = preview_of(rel)
        if twin in previews:
            out[twin] = _xor(blob, pack.key)
    return out


def extract(pack, out_dir):
    """Write every sound of *pack* as a file under *out_dir*; returns their
    relpaths."""
    done = []
    for e in sound_entries(pack):
        dest = os.path.join(out_dir, *e.relpath.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(pack.read(e))
        done.append(e.relpath)
    return done
