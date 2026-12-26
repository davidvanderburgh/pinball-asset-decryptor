"""What a Stern Spike 1 boot is made of, for ``core/warm_start.py`` (PAD-2502).

``image.bin`` is mapped whole.  Measured on the Ghostbusters LE 1.17 rig: the
running game keeps no copy of a picture, of the table saying where the pictures
are, or of a sound's samples.  It reads them from the file each time it shows or
plays one (10,005 pictures moved by a Write came out right in a game loaded from
the stock card's saved boot).  Everything else in the file (the fonts, the
texts, the sound tables with how long each sound is) counts as taken in while
booting.

So the file is two entries.  Its pictures, their table and the samples are LATE,
and all the rest is FROZEN: :func:`cut` says where the first kind is, the saved
boot's record keeps that list, and a later card is measured with the same list
(:func:`around`).  A sound that moved or changed length has changed a table too,
and that is a boot.  Every other file is read while booting.
"""
import hashlib
import mmap
import os

from ...core.warm_start import FROZEN, LATE, File

IMAGE = "image.bin"
#: The app's own files beside the card's.
OURS = ("game.stock",)
#: Finishes "Booting: ... changed" for the part of image.bin a boot reads.
TABLES = "text or a sound's length"
LATE_WORDS = "only pictures or sounds changed"
#: A sound's samples start after its own 8 bytes.
_HEAD = 8


def merged(places):
    """Sorted ``[[offset, length]]`` with what touches or overlaps joined."""
    out = []
    for at, n in sorted(p for p in places if p[1] > 0):
        if out and at <= out[-1][0] + out[-1][1]:
            out[-1][1] = max(out[-1][1], at + n - out[-1][0])
        else:
            out.append([at, n])
    return out


def cut(image, game):
    """Where the pictures and samples are in the file *image* of the game
    program *game*.  Without the picture reader's libraries, or on a card whose
    pictures it cannot place, only the samples: a changed picture boots."""
    from . import spike1
    with open(image, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        places = {(t[0] + _HEAD, 2 * t[1] * t[2])
                  for r in spike1.parse_master(m)["records"] for t in r["tracks"]}
        try:
            from . import spike1_images as pics
            with open(game, "rb") as g:
                lay = pics.locate(g.read())
            end = pics.art_extent(lambda o, n: m[o:o + n], len(m), lay)
            art = pics.read_table(m[:end], lay)
            # Write moves a picture that grew: into another picture's old
            # place or the spare page in front, and the table then says so.
            places.update((r.offset, -(-r.length // pics.ALIGN) * pics.ALIGN)
                          for r in art.records)
            places.add((lay.table, 8 * lay.count))
            places.update((lo, hi - lo) for lo, hi in pics.FrontPage(art, len(m)).free)
        except Exception:                                          # noqa: BLE001
            pass
        size = len(m)
    if any(at < 0 or at + n > size for at, n in places):
        raise ValueError("a sound or picture lies outside image.bin")
    return merged(places)


def around(path, places):
    """A digest of everything in *path* outside *places*."""
    h, at = hashlib.sha1(), 0
    with open(path, "rb") as f:
        for off, n in list(places) + [[os.path.getsize(path), 0]]:
            f.seek(at)
            left = off - at
            while left > 0:
                block = f.read(min(left, 1 << 20))
                if not block:
                    break
                h.update(block)
                left -= len(block)
            at = max(at, off + n)
    return h.hexdigest()


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def what(rel):
    """The word for a file of the game's folder in "Booting: a ... changed"."""
    name = os.path.basename(rel).lower()
    if name == "game":
        return "game program"
    if name.endswith(".hex"):
        return "node board file"
    if rel.startswith("padvm/"):
        return "mode"
    return "game file"


def describe(folder, places):
    """``{rel: File}`` of an unpacked card's game folder."""
    out = {}
    for top, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(top, name)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            if rel in OURS or rel.endswith(".sidx"):
                continue
            st = os.stat(path)
            if rel == IMAGE:
                out[rel] = File(FROZEN, st.st_size, around(path, places), TABLES, None)
                out[rel + " pictures and sounds"] = File(
                    LATE, st.st_size, None, "picture or sound", "%d %d" % (st.st_mtime_ns, st.st_ino))
            else:
                out[rel] = File(FROZEN, st.st_size, sha1(path), what(rel), None)
    return out
