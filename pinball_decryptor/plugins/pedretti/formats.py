"""Spotting a Funhouse 2.0 kit update (PAD-2105).

Pedretti Gaming's Funhouse 2.0 "Rudy's Nightmare" kit updates from a
``pinball-fh2-<version>.code`` file on the USB stick in its PinSound XL
board: a plain gzip tar of an ``update/`` tree.  The full release (1.0) holds
the game (``update/pinball/pinterface`` and its ``assets/fh2/``), the sound
packs (``update/*.pspack``), the PinSound player and the FAST board's
firmware; a patch release (1.1) holds only the files it changes and is
unpacked over the game the same way.

Its Tales of the Arabian Nights Remake (PAD-2106, built with Planetary
Pinball Supply on CGC's engine) updates from a zip on Pedretti's support
site: ``update/pp`` (the game program), ``update/version.json``,
``update/andata/{dtt.so,i2c.so,usb.so}`` (pictures, sound scripts, sounds)
and the updater's scripts.  The machine installs the ``update`` folder from
a USB drive.
"""

import os
import re
import tarfile
import zipfile

GAME_KEY = "funhouse2"
GAME_DISPLAY = "Funhouse 2.0 (Rudy's Nightmare)"
#: the official update files' name start; the kit's own updates all use it
NAME_PREFIX = "pinball-fh2-"
_MARKS = ("update/pinball/assets/fh2/", "update/pinball/pinterface")
_PEEK_MEMBERS = 64

TOTAN_KEY = "totan_remake"
TOTAN_DISPLAY = "Tales of the Arabian Nights Remake"
#: the members every TOTAN Remake update holds, under its ``update/`` folder
TOTAN_MARKS = ("update/pp", "update/andata/usb.so")


def is_code_update(path):
    """True if *path* is a Funhouse 2.0 kit update (``.code``)."""
    if not str(path).lower().endswith(".code") or not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"\x1f\x8b":
                return False
        with tarfile.open(path, "r|gz") as tar:
            for i, m in enumerate(tar):
                name = m.name.lstrip("./")
                if name.startswith(_MARKS[0]) or name == _MARKS[1] or (
                        name.startswith("update/")
                        and name.endswith(".pspack")):
                    return True
                if i >= _PEEK_MEMBERS:
                    break
    except (tarfile.TarError, OSError, EOFError):
        return False
    return False


def pack_members(names):
    """The sound pack members (``update/<name>.pspack``) among *names*."""
    return [n for n in names
            if n.lstrip("./").startswith("update/")
            and n.lstrip("./").count("/") == 1
            and n.lower().endswith(".pspack")]


def is_patch(path):
    """True for a kit update with no sound packs in it (``pinball-fh2-1010_1.code``, 2.8 MB): it goes on top of the
    full one."""
    if not is_code_update(path):
        return False
    try:
        with tarfile.open(path, "r:gz") as tf:
            return not any(pack_members([m.name]) for m in tf)
    except (tarfile.TarError, OSError, EOFError):
        return False


def update_name_for(name):
    """*name* as a kit update file name: ``pinball-fh2-<name>.code``.

    The kit's own updates (``pinball-fh2-10.code``,
    ``pinball-fh2-1010_1.code``) use only letters, digits, ``-`` and ``_``;
    anything else (spaces too) becomes ``_`` so the board's updater, which is
    not in the update and can't be read, sees a name shaped like its own.
    """
    base = os.path.basename(name)
    stem, ext = os.path.splitext(base)
    if ext.lower() != ".code":
        stem = base if not ext else stem
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_") or "custom"
    if not stem.lower().startswith(NAME_PREFIX):
        stem = NAME_PREFIX + stem
    return os.path.join(os.path.dirname(name), stem + ".code")


def totan_root(path):
    """The folder (``""`` or ``"<dir>/"``) holding ``update/`` in a Tales of
    the Arabian Nights Remake update zip at *path*, or ``None`` if *path* is
    not one."""
    if not str(path).lower().endswith(".zip") or not os.path.isfile(path):
        return None
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    for n in sorted(names, key=len):
        if n.endswith(TOTAN_MARKS[0]):
            root = n[:-len(TOTAN_MARKS[0])]
            if (root == "" or root.endswith("/")) \
                    and root + TOTAN_MARKS[1] in names:
                return root
    return None


def is_totan_update(path):
    """True if *path* is a Tales of the Arabian Nights Remake update zip."""
    return totan_root(path) is not None


def totan_name_for(name):
    """*name* as a ``.zip``: Write builds the update as a zip like the
    official ones."""
    stem, ext = os.path.splitext(name)
    if ext.lower() == ".zip":
        return name
    if ext.lower() in (".code", ".bin"):
        name = stem
    return name + ".zip"
