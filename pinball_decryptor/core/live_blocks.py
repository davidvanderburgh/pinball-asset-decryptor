"""Can a changed Blocks mode go into the game that is running, or must the game start again for it? (PAD-2746)

Try it hands the emulator a folder: the mode runtime, the modes, and what they play. After a change the same folder is
made once more and compared with the one the game was started with. When only blocks differ, each changed mode's blocks
go to the game by themselves (tools/blkwatch_core.py's ``live``). What a runtime reads only as the game starts, like a
clip, a mode's own settings or a mode that is new, needs a fresh start, and :func:`why` says so in the user's words.

Stern's Spike 2 has its own rules (plugins/stern/live_blocks.py): its modes are compiled."""
import hashlib
import os

#: the lines of a mode in Pinball Brothers' padmodes.cfg that are its blocks (tools/padvm/pbblocks.h, pb_cfg)
PB_WORDS = ("bvars", "btimers", "bfile", "bstock", "bs", "bxy", "bgi", "bfx", "bmenu", "bbuttons", "bsave", "bstart",
            "bwatch", "bset")
PB_CFG = "padmodes.cfg"
#: the run's own marks in the folder (core.block_watch), another one each time
MARKS = ("watch.id", "watch.fast")
SOUNDS = (".wav", ".ogg", ".mp3", ".flac", ".oga")
CLIPS = (".ogv", ".webm", ".mp4", ".mkv", ".mov", ".avi", ".pvid", ".raw", ".cdmd")
PICTURES = (".png", ".jpg", ".jpeg", ".bmp", ".gif")


class Staged:
    """One Try it folder as the game gets it. ``blocks``: ``{the watched mode's key: its blocks, as the game reads
    them}``; ``rest``: ``{file: digest}`` of everything else, the blocks left out."""

    def __init__(self, blocks=None, rest=None):
        self.blocks, self.rest = dict(blocks or {}), dict(rest or {})


def _key(line):
    """The key in a ``bwatch <blocks> <key>`` line."""
    words = line.split()
    return words[2].decode("ascii", "replace") if len(words) == 3 else ""


def _split_cfg(data, blocks):
    """padmodes.cfg without the blocks of its watched modes, which go in *blocks*."""
    kept, mode = [], []

    def close():
        mine = [ln for ln in mode if ln.split(b" ", 1)[0].decode("ascii", "replace") in PB_WORDS]
        key = next((_key(ln) for ln in mine if ln.startswith(b"bwatch ")), "")
        if key:
            blocks[key] = b"\n".join(mine) + b"\n"
            kept.extend(ln for ln in mode if ln not in mine)
        else:
            kept.extend(mode)
        del mode[:]
    for ln in data.replace(b"\r\n", b"\n").split(b"\n"):
        if ln.split(b" ", 1)[0] == b"mode":
            close()
        mode.append(ln)
    close()
    return b"\n".join(kept)


def read(folder):
    """The :class:`Staged` of the Try it folder *folder*."""
    out = Staged()
    for at, _dirs, files in os.walk(folder):
        for fn in files:
            path = os.path.join(at, fn)
            rel = os.path.relpath(path, folder).replace(os.sep, "/")
            if rel in MARKS:
                continue
            small = fn == PB_CFG or fn.endswith(".blk")
            h = hashlib.sha256()
            with open(path, "rb") as f:
                if small:
                    data = f.read()
                    if fn == PB_CFG:
                        data = _split_cfg(data, out.blocks)
                    else:
                        key = next((_key(ln) for ln in data.splitlines() if ln.startswith(b"bwatch ")), "")
                        if key:
                            out.blocks[key] = data
                            data = b"blocks"
                    h.update(data)
                else:
                    for part in iter(lambda: f.read(1 << 20), b""):
                        h.update(part)
            out.rest[rel] = h.hexdigest()
    return out


def why(old, new):
    """Why the game must start again to get from *old* to *new* (two :class:`Staged`), or ``""``: the blocks alone
    changed. The words follow "because"."""
    changed = sorted(f for f in set(old.rest) | set(new.rest) if old.rest.get(f) != new.rest.get(f))
    modes = {f for f in changed if f.endswith(".mode")}
    gone, came = set(old.blocks) - set(new.blocks), set(new.blocks) - set(old.blocks)
    if came or any(f not in old.rest for f in modes):
        return "the game reads its list of modes only when it starts, and a mode is new"
    if gone or any(f not in new.rest for f in modes):
        return "the game reads its list of modes only when it starts, and a mode is gone"
    for kinds, what in ((CLIPS, "clips"), (SOUNDS, "sounds"), (PICTURES, "pictures")):
        if any(f.lower().endswith(kinds) for f in changed):
            return "the game loads its %s only when it starts, and one of them changed" % what
    if any(f.endswith(".blk") for f in changed):
        return "a mode is too big to change while the game runs"
    if changed:
        return "the game reads a mode's name, time, start and screen only when it starts, and one of them changed"
    return ""
