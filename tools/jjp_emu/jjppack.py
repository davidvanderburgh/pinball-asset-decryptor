#!/usr/bin/env python3
"""Pack a changed game into its install ISO, reusing the last build (PAD-2703).

Write used to send the whole game partition through partclone, gzip and split, then have
xorriso write a whole new ISO, however small the change was.  Here the game is packed in
pieces that stand alone (rootpieces.py), and the last ISO this app built already holds most
of them:

    jjppack.py pack --raw sda3.raw --iso STOCK.iso --last LAST_BUILD.iso --work DIR
    jjppack.py swap --last LAST_BUILD.iso --work DIR [--carry FILE NAME]...
    jjppack.py check --iso BUILT.iso

``pack`` leaves the changed pieces in DIR, or every piece when there is no last build to go
by; ``swap`` puts them into the last build in place (isoedit.py), which reads as the OLD ISO
until one small write at the end and as the NEW one after it.  With every piece in DIR the
caller has xorriso write a new ISO instead.

What a piece was packed from is known from a record inside the ISO itself, so it can never be
separated from it: an empty gzip member at the end of the first piece, with the record in its
header's extra field.  gunzip reads past it.  It also makes any two builds differ in that
piece's last bytes, which is where jjpstore.identity() looks to tell one game from another.

Progress is ``Completed: N%`` lines and the answer one ``Result: {json}`` line; any failure is
exit 1 and a plain sentence.  Standard library, partclone.ext4 and Linux.
"""
import argparse
import collections
import glob
import hashlib
import json
import os
import shutil
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isoedit                                                      # noqa: E402
import jjpstore                                                     # noqa: E402
import rootpieces                                                   # noqa: E402

FOLDER = "/home/partimag/img/"
CARRIED = "pad_project.zip"
VERSION = 1
EDGE = 64 << 10
#: a gzip member with an extra field and nothing in it: FLG 4, no time, XFL 0, OS unknown
_GZ = b"\x1f\x8b\x08\x04\0\0\0\0\0\xff"
_TAG = b"PD"
_EMPTY = b"\x03\0" + bytes(8)                       # no data, its CRC32 and its length
#: the ISO may be this much bigger than what is in it before a whole new one is written
SPARE = 0.30
#: left free on the drive the ISO is on
DISK_FLOOR = 512 << 20


class PackError(Exception):
    pass


# ============================================================================ the record
def record_member(record):
    body = zlib.compress(json.dumps(record, separators=(",", ":"), sort_keys=True).encode(), 9)
    extra = _TAG + struct.pack("<H", len(body)) + body
    if len(extra) > 0xFFFF:
        raise PackError("the record of this build is too long")
    return _GZ + struct.pack("<H", len(extra)) + extra + _EMPTY


def split_record(tail):
    """``(record, bytes of it)`` when *tail*, the end of a first piece, ends in one; else ``(None, 0)``."""
    if not tail.endswith(_EMPTY):
        return None, 0
    at = tail.rfind(_GZ)
    while at >= 0:
        try:
            n, = struct.unpack_from("<H", tail, at + 10)
            body = tail[at + 12:at + 12 + n]
            if (at + 12 + n + len(_EMPTY) == len(tail) and body[:2] == _TAG
                    and struct.unpack_from("<H", body, 2)[0] == n - 4):
                record = json.loads(zlib.decompress(body[4:]))
                return (record, len(tail) - at) if isinstance(record, dict) else (None, 0)
        except (struct.error, zlib.error, ValueError):
            pass
        at = tail.rfind(_GZ, 0, at)
    return None, 0


def _edges(read, size):
    h = hashlib.sha256(read(0, min(EDGE, size)))
    h.update(read(max(0, size - EDGE), min(EDGE, size)))
    return h.hexdigest()


def _file_edges(path):
    with open(path, "rb") as f:
        def read(at, n):
            f.seek(at)
            return f.read(n)
        size = os.path.getsize(path)
        return [size, _edges(read, size)]


def game_pieces(ed, part):
    """``{name: Source}`` of the partition's pieces in an open ISO, in order."""
    head = "%s%s.ext4-ptcl-img.gz." % (FOLDER, part)
    return collections.OrderedDict((p[len(FOLDER):], isoedit.Source(ed.path, at, size))
                                   for p, (at, size) in sorted(ed.files().items()) if p.startswith(head))


def read_build(ed, part):
    """``(record, first piece without its record)`` of an ISO this tool packed; a PackError says why not.

    Every piece must be there with the size and the ends it was written with."""
    have = game_pieces(ed, part)
    if not have:
        raise PackError("it holds no game")
    if max(at + n for at, n in ed.live) * isoedit.SECTOR > os.path.getsize(ed.path):
        raise PackError("it is cut short")
    name, first = next(iter(have.items()))
    n = min(first.size, 0xFFFF + 64)
    record, own = split_record(ed.read_at(first.offset + first.size - n, n))
    if record is None or record.get("version") != VERSION:
        raise PackError("it was not packed this way")
    first = first._replace(size=first.size - own)
    packed = record.get("packed") or []
    if record.get("names") != list(have) or len(packed) != len(have):
        raise PackError("its pieces are not the ones it was built with")
    for src, was in zip([first] + list(have.values())[1:], packed):
        if [src.size, _edges(lambda at, k: ed.read_at(src.offset + at, k), src.size)] != was:
            raise PackError("its pieces are not the ones it was built with")
    return record, first


def mounted(path):
    """Whether a loop device has *path* open.  Linux keeps what it read through one, and gives
    the same one to the next mount: changing the file under it would show a mix of old and new."""
    path = os.path.realpath(path)
    for loop in glob.glob("/sys/block/loop*/loop/backing_file"):
        try:
            with open(loop, encoding="utf-8", errors="surrogateescape") as f:
                if f.read().rstrip("\n") == path:
                    return True
        except OSError:
            pass
    return False


def last_build(last, stock, part):
    """:func:`read_build` of the last ISO, when it was made from the same stock ISO."""
    if not last or not os.path.isfile(last):
        raise PackError("there is no earlier build")
    if os.stat(last).st_nlink > 1:
        raise PackError("the earlier build is shared with another file")
    if mounted(last):
        raise PackError("the earlier build is mounted")
    try:
        with isoedit.IsoEdit(last, readonly=True) as ed:
            record, first = read_build(ed, part)
    except (isoedit.IsoError, OSError, struct.error, IndexError) as e:
        raise PackError(str(e))
    if not stock or record.get("stock") != stock:
        raise PackError("the earlier build was made from another ISO")
    return record, first


# ============================================================================ packing
def room_for(last, sizes):
    """Whether pieces of *sizes* can go into the ISO *last*: on the drive, and without leaving
    it much bigger than what is in it."""
    with isoedit.IsoEdit(last, readonly=True) as ed:
        now = os.path.getsize(last)
        _at, then = ed.claim(sizes)
        full = sum(n for _a, n in ed.live) * isoedit.SECTOR
    if then > full * (1 + SPARE):
        return False
    return then - now + DISK_FLOOR <= shutil.disk_usage(os.path.dirname(os.path.abspath(last))).free


def pack(raw, iso, last, work, part, progress=None):
    """-> ``{"reuse", "pieces", "written", "bytes", "why"}``; *reuse* False means DIR holds every piece."""
    stock = jjpstore.identity(iso)
    old = first = None
    why = ""
    try:
        old, first = last_build(last, stock, part)
    except PackError as e:
        why = str(e)
    prefix = part + ".ext4-ptcl-img.gz."

    def run(before):
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        return rootpieces.pack(raw, work, prefix, old=before, progress=progress)

    record, names, written = run(old)
    if old is not None and (record["ranges"] != old["ranges"] or len(written) == len(names)):
        old, why = None, "every piece changed"
    if old is not None:
        if written and names[0] not in written:         # it carries the record, so it goes in again
            with open(os.path.join(work, names[0]), "wb") as f:
                for b in rootpieces._chunks([first]):
                    f.write(b)
            written = [names[0]] + written
        if not room_for(last, [os.path.getsize(os.path.join(work, n)) + 0xFFFF for n in written]):
            old, why = None, "the earlier build has no room for the changed pieces"
            record, names, written = run(None)
    packed = [_file_edges(os.path.join(work, n)) if n in written else old["packed"][i]
              for i, n in enumerate(names)]
    if written:
        out = dict(record, version=VERSION, names=names, stock=stock, packed=packed)
        with open(os.path.join(work, names[0]), "ab") as f:
            f.write(record_member(out))
    return {"reuse": old is not None, "pieces": len(names), "written": written, "why": why,
            "bytes": sum(os.path.getsize(os.path.join(work, n)) for n in written)}


def swap(last, work, part, carry=(), progress=None):
    """The pieces in *work* and the ``(file, name)`` files of *carry* into the ISO *last*."""
    prefix = part + ".ext4-ptcl-img.gz."
    items = [(FOLDER + n, isoedit.file_source(os.path.join(work, n)))
             for n in sorted(os.listdir(work)) if n.startswith(prefix)]
    items += [("/" + name, isoedit.file_source(path)) for path, name in carry]
    total = max(1, sum(s.size for _p, s in items))
    was = os.path.getsize(last)
    with isoedit.IsoEdit(last) as ed:
        for r in list(ed.trees[0].root.recs):
            if r.node is None and r.name.startswith(CARRIED):
                ed.remove("/" + r.name)
        try:
            shas = ed.put(items, progress=(lambda n: progress(n, total)) if progress else None)
            # read back from the drive before anything points at it
            for (p, sha), now in zip(shas.items(), isoedit.hash_sources([ed.source(p) for p in shas])):
                if sha != now:
                    raise PackError("%s did not read back as it was written" % p)
        except BaseException:
            os.truncate(last, was)                      # still the old ISO, and its old size
            raise
        ed.commit()
        ed.compact(slack=int(os.path.getsize(last) * 0.05))
        read_build(ed, part)
        return {"bytes": total, "spare": ed.hole_bytes()}


def check(iso, part):
    with isoedit.IsoEdit(iso, readonly=True) as ed:
        record, _first = read_build(ed, part)
        for t in ed.trees:
            for n in record["names"]:
                if t.find(FOLDER + n) is None:
                    raise PackError("the ISO does not list %s" % n)
    return {"pieces": len(record["names"])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--raw", required=True)
    p.add_argument("--iso", required=True)
    p.add_argument("--last", default="")
    p.add_argument("--work", required=True)
    s = sub.add_parser("swap")
    s.add_argument("--last", required=True)
    s.add_argument("--work", required=True)
    s.add_argument("--carry", nargs=2, action="append", default=[], metavar=("FILE", "NAME"))
    c = sub.add_parser("check")
    c.add_argument("--iso", required=True)
    for x in (p, s, c):
        x.add_argument("--part", default="sda3")
    a = ap.parse_args(argv)
    shown = [-1]

    def progress(done, total):
        pct = int(done * 100 / total) if total else 100
        if pct > shown[0]:
            shown[0] = pct
            print("Completed: %d%%" % min(100, pct), flush=True)
    try:
        if a.verb == "pack":
            got = pack(a.raw, a.iso, a.last, a.work, a.part, progress)
        elif a.verb == "swap":
            got = swap(a.last, a.work, a.part, a.carry, progress)
        else:
            got = check(a.iso, a.part)
    except (PackError, isoedit.IsoError, rootpieces.PieceError, OSError, struct.error) as e:
        print("Failed: %s" % e, flush=True)
        return 1
    print("Result: " + json.dumps(got), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
