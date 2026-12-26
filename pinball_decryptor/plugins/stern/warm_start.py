"""PAD-2281: what a Stern Spike 2 boot is made of, for ``core/warm_start.py``.

:func:`files` sorts the owner's staged edits by when the game reads them, all
measured on the Godzilla LE 1.17 rig:

* a video clip is opened each time it plays: any size will do;
* ``image.bin`` is mapped whole, so a sound rewritten in place is heard at
  once, but the map is as long as it was: same size only, and nothing the boot
  works out from it may differ (:func:`bank_digest`);
* everything else is read while booting, or is not known: a boot.

Standard library alone, and no import of the rest of the plugin: the rig runs
this with its own Python before a game window has a picture.
"""

import hashlib
import json
import os
import struct

from ...core.warm_start import FROZEN, LATE, SAME_SIZE, File

MANIFEST = "overrides.json"
NEW_FILES = "overrides.new"
#: ``image.bin``'s header: where its sound directory starts (spike2/masterdir.py).
_HDR_MD_OFF = 0x40
_HEADER = 4096


def _sha1(path, start=0, head=0):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        h.update(f.read(head))
        f.seek(start)
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def bank_digest(path):
    """A digest of all of ``image.bin`` that the boot derives something from:
    its header, its sound directory and the sounds an earlier build ADDED,
    which sit behind the directory.

    The bodies in front of it are left out.  The boot reads two windows of
    each, but a build that rewrites one in place makes the boot see the stock
    bytes there (engine.py's window cave, or the bytes put back), so its new
    audio changes no other sound.  An added sound's windows do set how every
    later one decodes, so a new take of one of those is a boot."""
    with open(path, "rb") as f:
        head = f.read(_HEADER)
    if len(head) < _HEADER:
        return _sha1(path)
    off = struct.unpack_from("<I", head, _HDR_MD_OFF)[0]
    if not _HEADER <= off < os.path.getsize(path):
        return _sha1(path)              # not a layout we know: all of it
    return _sha1(path, off, _HEADER)


def _is_clip(path):
    if not path.endswith(".asset"):
        return False
    with open(path, "rb") as f:
        return f.read(8)[4:8] == b"ftyp"


def _what(rel):
    name = os.path.basename(rel)
    if name.startswith("scene.radium"):
        return "scene"
    if name in ("game", "game_real"):
        return "part of the game program"
    if name.endswith(".asset"):
        return "picture"
    return "game file"


def _stamps(stage):
    """``{path: when the app built it}`` from the set's manifest: the staged
    copy's own time is only when it was copied."""
    try:
        with open(os.path.join(stage, MANIFEST), encoding="utf-8") as f:
            return {r["path"]: r.get("mtime") for r in json.load(f).get("files") or []}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def files(stage, game):
    """``{path: core File}`` of the staged edit set's files for the title
    *game* (the set of a multi-boot card holds other titles' too)."""
    stamps, new, out = _stamps(stage), set(), {}
    try:
        with open(os.path.join(stage, NEW_FILES), encoding="utf-8") as f:
            new = {x.strip() for x in f if x.strip() and x[0] != "#"}
    except OSError:
        pass
    for folder, _dirs, names in os.walk(os.path.join(stage, game)):
        for name in names:
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, stage).replace(os.sep, "/")
            st = os.stat(path)
            stamp = stamps.get(rel) or st.st_mtime
            if rel in new:              # a file the card lacks: mounted at boot
                out[rel] = File(FROZEN, st.st_size, _sha1(path), "new file", stamp)
            elif _is_clip(path):
                out[rel] = File(LATE, st.st_size, "", "video", stamp)
            elif rel == game + "/image.bin":
                out[rel] = File(SAME_SIZE, st.st_size, bank_digest(path), "sound", stamp)
            else:
                out[rel] = File(FROZEN, st.st_size, _sha1(path), _what(rel), stamp)
    return out


def offered(mfr):
    """Does *mfr*'s emulator start an edited card from a saved boot?"""
    return mfr.key == "stern" and mfr.current_era in ("spike1", "spike2", "spike3")  # parity: needs a saved boot (criu); SAM and Whitestar have no emulator that keeps one
