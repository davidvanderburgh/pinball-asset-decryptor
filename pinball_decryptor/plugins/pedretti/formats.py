"""Spotting a Funhouse 2.0 kit update (PAD-2105).

Pedretti Gaming's Funhouse 2.0 "Rudy's Nightmare" kit updates from a
``pinball-fh2-<version>.code`` file on the USB stick in its PinSound XL
board: a plain gzip tar of an ``update/`` tree.  The full release (1.0) holds
the game (``update/pinball/pinterface`` and its ``assets/fh2/``), the sound
packs (``update/*.pspack``), the PinSound player and the FAST board's
firmware; a patch release (1.1) holds only the files it changes and is
unpacked over the game the same way.
"""

import os
import re
import tarfile

GAME_KEY = "funhouse2"
GAME_DISPLAY = "Funhouse 2.0 (Rudy's Nightmare)"
#: the official update files' name start; the kit's own updates all use it
NAME_PREFIX = "pinball-fh2-"
_MARKS = ("update/pinball/assets/fh2/", "update/pinball/pinterface")
_PEEK_MEMBERS = 64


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
