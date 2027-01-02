"""The display pictures of Chicago Gaming's WPC remakes (PAD-2782).

Medieval Madness, Attack from Mars and Monster Bash draw their dot-matrix display from the original Williams game ROM
(see :mod:`.wpc_text`), so its pictures are read and written by the Williams plugin's :mod:`..williams.wpc_images`.
Extract puts them in ``dmd_pictures/``, one PNG a picture at one pixel a dot, and they are in the baseline, so a change
made in any program is found.  Write puts changed ones in the ROM of the project folder, always starting from the
ROM as the game shipped it (``.orig/``), and the lines of the Text tab go into the same new ROM after them.

parity: Cactus Canyon and Pulp Fiction never open a Williams ROM: their pictures are in display_art/ and in the game's
own files.
"""

import os

from ...core import staged_originals
from ...core.longpath import ext as _lp
from ..williams import wpc_art, wpc_images
from . import wpc_text

PICTURES_DIR = "dmd_pictures"


def _folders(project):
    """``[(folder of the PNGs, ROM's path in the project)]``."""
    rels = wpc_text.find_roms(project)
    if len(rels) == 1:
        return [(PICTURES_DIR, rels[0])]
    return [(PICTURES_DIR + "/" + os.path.splitext(rel.rsplit("/", 1)[-1])[0], rel) for rel in rels]


def homes(project):
    """What :mod:`..williams.wpc_images` takes: the folders of PNGs and the ROM each came from, as it was."""
    if not os.path.isdir(_lp(os.path.join(project, PICTURES_DIR))):
        return []
    return [(folder, staged_originals.pristine_path(project, os.path.join(project, *rel.split("/"))))
            for folder, rel in _folders(project)]


def extract(project, log, progress=None, cancel=None):
    """Every picture of the game's ROM to ``dmd_pictures/``.  Their number; a ROM that can't be read is logged."""
    total = 0
    for folder, rel in _folders(project):
        with open(_lp(os.path.join(project, *rel.split("/"))), "rb") as f:
            raw = f.read()
        try:
            screens, frames = wpc_images.extract(raw, project, folder, progress, cancel)
        except wpc_art.ArtError as e:
            log("The pictures of %s can't be read (%s)." % (rel, e), "warning")
            continue
        log("Display pictures: %d pictures and %d animation frames in %s/ (change them on the Images tab)."
            % (screens, frames, folder), "success")
        total += screens + frames
    return total


def apply(project, log):
    """Put the changed pictures into the game's ROM in the project.  ``(number written, {ROMs made anew})``."""
    from ...core.checksums import read_checksums
    written, rebuilt = 0, set()
    if not os.path.isdir(_lp(os.path.join(project, PICTURES_DIR))):
        return 0, rebuilt
    for folder, rel in _folders(project):
        files = wpc_images.changed(project, folder)
        if not files:
            continue
        kept = staged_originals.snapshot_path(project, rel)
        if kept is None:
            staged_originals.snapshot(project, rel, read_checksums(project).get(rel))
            kept = staged_originals.snapshot_path(project, rel)
        if kept is None:
            raise ValueError("%s has changed since the extract and no copy of the original is kept" % rel)
        with open(_lp(kept), "rb") as f:
            raw = f.read()
        new, n, _left_out = wpc_images.put(raw, files, log)
        if not n:
            continue
        new = bytearray(new)
        if not wpc_text.balance(new):
            raise ValueError("%s: the ROM's checksum can't be balanced" % rel)
        with open(_lp(os.path.join(project, *rel.split("/"))), "wb") as f:
            f.write(new)
        rebuilt.add(rel)
        written += n
    return written, rebuilt
