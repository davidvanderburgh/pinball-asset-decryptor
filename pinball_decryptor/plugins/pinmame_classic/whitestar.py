"""Stern Whitestar (1999-2005) ROM zips for the emulator (PAD-2809).

A Whitestar game is a zip of its chips, and PinMAME finds it by the zip's name and the
chips by theirs.  A zip can be called anything, and one built by Write has some chips
changed, so :func:`identify` goes by what is in it: the chips PinMAME knows (by CRC32,
free from the zip's directory), then the chips' names, then the zip's own name.
:func:`stage` lays the chips out as PinMAME wants them.
"""

import os
import shutil
import zipfile
from dataclasses import dataclass
from typing import Optional

from .whitestar_games import ROMS, ROMSETS


@dataclass(frozen=True)
class WhitestarMatch:
    """What :func:`identify` found in a zip."""
    romset: str             # the PinMAME romset to run ("lotr")
    title: str              # its name and version
    exact: bool             # every chip is the one PinMAME knows
    files: tuple            # (the name PinMAME wants, the zip's member)
    missing: tuple          # the chips the zip doesn't have

    @property
    def runnable(self):
        return not self.missing


def _base(name):
    return name.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _place(romset, by_crc, by_name):
    """``(members by CRC, members by name only, missing)`` of a romset's files."""
    sure, named, missing = {}, {}, []
    for i in ROMSETS[romset][3]:
        name, crc = ROMS[i]
        if crc in by_crc:
            sure[name] = by_crc[crc]
        elif name.lower() in by_name:
            named[name] = by_name[name.lower()]
        else:
            missing.append(name)
    return sure, named, missing


def identify(path) -> Optional[WhitestarMatch]:
    """The Whitestar game in the zip *path*, or None."""
    if not path.lower().endswith(".zip") or not os.path.isfile(path):
        return None
    try:
        with zipfile.ZipFile(path) as zf:
            members = [i for i in zf.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, OSError):
        return None
    by_crc = {i.CRC: i.filename for i in members}
    by_name = {_base(i.filename): i.filename for i in members}
    stem = _base(path)[:-4]
    best, found = None, None
    for romset, (_title, _year, parent, files) in ROMSETS.items():
        sure, named, missing = _place(romset, by_crc, by_name)
        # the program or the display chip says which version it is; the sound chips and the
        # sound processor's program are shared by many
        if not any(ROMS[i][0] in sure or ROMS[i][0] in named for i in files[:2]):
            continue
        rank = len(sure) + len(named), len(sure), romset == stem, not parent
        if best is None or rank > best:
            best, found = rank, (romset, sure, named, missing)
    if found is None:
        return None
    romset, sure, named, missing = found
    return WhitestarMatch(romset, ROMSETS[romset][0], not named and not missing,
                          tuple(dict(sure, **named).items()), tuple(missing))


def stage(path, match, work_dir):
    """Write ``<work_dir>/<romset>.zip`` with the chips under the names PinMAME loads, and
    return its path."""
    os.makedirs(work_dir, exist_ok=True)
    out = os.path.join(work_dir, match.romset + ".zip")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as dst:
        for name, member in match.files:
            with src.open(member) as r, dst.open(name, "w") as w:
                shutil.copyfileobj(r, w, 1 << 20)
    return out


def chip(path, match, which):
    """The bytes of the game's program (0) or its display chip (1)."""
    name = ROMS[ROMSETS[match.romset][3][which]][0]
    with zipfile.ZipFile(path) as zf:
        return zf.read(dict(match.files)[name])
