"""PAD-2770: the open project played with no Write.

Each maker's Write first works out what it puts in the update (the changed files, the custom modes, the default
settings) and then packs the whole game.  For Emulate the packing is the slow part and the emulator undoes it at
once.  So a Write pipeline given a :class:`LayOver` hands its set over instead of packing, and the rig
(``tools/xbox_emu/lay_over.py``) makes a copy of the stock game it keeps unpacked, out of links, with that set in it.

It is the Write's own code that makes the set, so a laid-over project and a Write-built update are the same game.
Three things of a Write stay out, since they are for the machine: remote access, the version date and the output file.
"""

import json
import os
import shutil

MANIFEST = "manifest.json"
VERSION = 1
BASELINE = ".checksums.md5"         # the project's record of the original files


def offered(mfr):
    """Does *mfr*'s Emulate tab play the open project this way?"""
    return mfr.plays_project("") is None


class LayOverError(Exception):
    """The set can't be laid over (a path that leaves the game's folder)."""


def clean(rel):
    """*rel* inside the game's folder, with forward slashes.  Raises :class:`LayOverError` for one that leaves it."""
    rel = str(rel).replace("\\", "/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or rel.startswith("/") or ":" in parts[0]:
        raise LayOverError("not a path in the game: %r" % rel)
    return "/".join(parts)


class LayOver:
    """What goes over the stock game.  *folder* takes the small files made for this run, and the manifest."""

    def __init__(self, folder):
        self.folder = folder
        self.puts = {}          # rel -> (path, mode or None); in the order they were given
        self.removes = set()
        self.tree = ""          # a whole game folder in the rig's Linux, instead of a set (Barrels of Fun)
        self.changed = 0        # the project's own changed files, for the log
        self.notes = []         # said in the log beside it
        self._n = 0
        os.makedirs(folder, exist_ok=True)

    def put(self, rel, what, mode=None):
        """*what* (a file's path, or its bytes) as *rel*.  A later one of the same name wins."""
        rel = clean(rel)
        if isinstance(what, (bytes, bytearray)):
            self._n += 1
            path = os.path.join(self.folder, "f%05d" % self._n)
            with open(path, "wb") as f:
                f.write(what)
        else:
            path = os.path.abspath(what)
            if not os.path.isfile(path):
                raise LayOverError("no such file: %s" % path)
        self.removes.discard(rel)
        self.puts.pop(rel, None)
        self.puts[rel] = (path, mode)

    def folder_entry(self, rel, mode=0o755):
        """An (empty) folder the game needs."""
        rel = clean(rel)
        self.puts.pop(rel, None)
        self.puts[rel] = (None, mode)

    def remove(self, rel):
        rel = clean(rel)
        self.puts.pop(rel, None)
        self.removes.add(rel)

    def __bool__(self):
        return bool(self.puts or self.removes or self.tree)

    def write(self, rig_path, carry=False):
        """Write the manifest; returns its folder, which is what the rig is given (``PAD_PROJECT``).  *rig_path* turns
        a path here into the rig's.  *carry*: put every file in the folder too, for a rig that can't see the project
        (a Mac's container gets the folder copied in)."""
        rows = []
        for rel, (path, mode) in self.puts.items():
            if path is None:
                rows.append([rel, None, mode])
                continue
            inside = os.path.dirname(path) == os.path.abspath(self.folder)
            if carry and not inside:
                self._n += 1
                name = "f%05d" % self._n
                _link_or_copy(path, os.path.join(self.folder, name))
                rows.append([rel, name, mode])
            else:
                rows.append([rel, os.path.basename(path) if inside else rig_path(path), mode])
        with open(os.path.join(self.folder, MANIFEST), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"version": VERSION, "put": rows, "remove": sorted(self.removes), "tree": self.tree}, f)
        return self.folder


def _link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def from_files(lay, changed, root):
    """Every rel of *changed* (``{rel: path}`` or names under *root*) put as it is."""
    for rel in sorted(changed):
        lay.put(rel, changed[rel] if isinstance(changed, dict) else os.path.join(root, rel))
