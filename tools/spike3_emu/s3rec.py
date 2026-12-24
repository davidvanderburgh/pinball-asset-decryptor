#!/usr/bin/env python3
"""s3rec.py - the games a rig slot recorded, kept when a save state is loaded
into it (PAD-2381 with PAD-2353's timeline).

    python3 s3rec.py carry OLD_DUMP NEW_DUMP

A load puts the save's /connectivity in place of the slot's, and the flight
recorder's history (/dump/pad_history) is in there: every game played since
the save was made would be gone from the timeline. OLD_DUMP is the slot's
/dump as it was, NEW_DUMP the save's, already in place and the game not
running yet.

The slot's own history stays, whatever the save had in its place. From the save
comes only the file its recorder was writing, under the name the recorder has
in memory. (It opens the file for each write, so nothing here changes a file
the loaded game holds open.)

Two runs from one save have the same session number (the second its boot
began) and the same clock, and the reader joins files by that number: the
second run's switches would land in the first run's games. So the earlier
run's files are given a number of their own, the second its first one began.

The mode log, the health log and the crash records of those games stay too.
Nothing here ever stops a load.
"""
import os
import re
import shutil
import struct
import sys

NAME = re.compile(r"^(\d{10})-(\d{3})\.(part|rec|crash|cut)$")   # core/flight_record.py HISTORY_NAME
HEAD = struct.Struct("<IBBHII")                                   # and its record: ms, kind, node, id, a, b
SESSION, SESSION_CONT, MARK, MAGIC = 0x01, 0x03, 0x60, 0x52444150
GAME_START, CRASHED = 1, 12
LOG_MAX = 4 << 20                   # what rec_games.sh takes of a log


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def _write(path, blob):
    with open(path, "wb") as f:
        f.write(blob)


def session(blob):
    """The session number a history file starts with, or None."""
    if len(blob) < HEAD.size:
        return None
    _ms, kind, _node, _id, a, b = HEAD.unpack_from(blob)
    return b if kind in (SESSION, SESSION_CONT) and a == MAGIC else None


def renumbered(blob, old, new):
    out = bytearray(blob)
    for at in range(0, len(out) - HEAD.size + 1, HEAD.size):
        ms, kind, node, rid, a, b = HEAD.unpack_from(out, at)
        if kind in (SESSION, SESSION_CONT) and a == MAGIC and b == old:
            HEAD.pack_into(out, at, ms, kind, node, rid, a, new)
    return bytes(out)


def worth_keeping(blob):
    """A game or a crash is in it (not only the attract mode)."""
    return any(kind == MARK and node in (GAME_START, CRASHED)
               for _ms, kind, node, _id, _a, _b in HEAD.iter_unpack(blob[:len(blob) // HEAD.size * HEAD.size]))


def _names(folder):
    try:
        return sorted(n for n in os.listdir(folder) if NAME.match(n))
    except OSError:
        return []


def history(old, new):
    writing = {n: _read(os.path.join(new, n)) for n in _names(new) if n.endswith(".part")}
    shutil.rmtree(new, ignore_errors=True)
    if os.path.isdir(old):
        shutil.copytree(old, new)           # its budget and its off switch too
    else:
        os.makedirs(new)
    saved = {session(b) for b in writing.values()} - {None}
    if not saved and _names(new):
        # saved before its recorder had written anything: the slot's last run may be from the same save
        saved = {session(_read(os.path.join(new, _names(new)[-1])))} - {None}
    taken = {n[:14] for n in writing}
    number = {}
    for n in _names(new):
        path = os.path.join(new, n)
        blob = _read(path)
        base, ending = n.split(".")
        if base in taken and not worth_keeping(blob):
            os.unlink(path)                 # the save's own file, and nothing was played in it
            continue
        s = session(blob)
        if s in saved:
            # never the save's own number, never before it
            number.setdefault(s, max(int(base[:10]), s + 1))
            _write(path, renumbered(blob, s, number[s]))
        if ending == "part":
            ending = "cut"                  # its run ended without finishing it, as the recorder says at a boot
        if base in taken:
            used = {m[:14] for m in _names(new)} | taken
            base = next(b for b in ("%s-%03d" % (base[:10], i) for i in range(999, -1, -1)) if b not in used)
        if "%s.%s" % (base, ending) != n:
            os.replace(path, os.path.join(new, "%s.%s" % (base, ending)))
    for n, blob in writing.items():
        _write(os.path.join(new, n), blob)


def log(old, new, name, last):
    """The slot's *name* goes in as the older ``name.1`` beside the save's own,
    which the loaded game may hold open; what was in ``.1`` with it, or one
    further back when that would be too long."""
    def was(n):
        return os.path.join(old, "%s.%d" % (name, n) if n else name)

    def now(n):
        return os.path.join(new, "%s.%d" % (name, n))
    for n in range(1, last + 1):
        if os.path.exists(now(n)):
            os.unlink(now(n))
    newest, before = _read(was(0)), _read(was(1))
    joined = len(newest) + len(before) <= LOG_MAX
    if newest or before:
        _write(now(1), before + newest if joined else newest)
    for n in range(2, last + 1):
        src = was(n if joined else n - 1)
        if os.path.isfile(src):
            shutil.copy2(src, now(n))


def crashes(old, new):
    try:
        found = [n for n in os.listdir(old) if re.match(r"^crash-\d+\.txt$", n)]
    except OSError:
        return
    os.makedirs(new, exist_ok=True)
    for n in found:
        shutil.copy2(os.path.join(old, n), os.path.join(new, n))


def carry(old, new):
    if not os.path.isdir(old):
        return
    os.makedirs(new, exist_ok=True)
    for step, args in ((history, (os.path.join(old, "pad_history"), os.path.join(new, "pad_history"))),
                       (log, (old, new, "mode.log", 3)), (log, (old, new, "pad_health", 1)),
                       (crashes, (os.path.join(old, "pad_crashes"), os.path.join(new, "pad_crashes")))):
        try:
            step(*args)
        except (OSError, ValueError, StopIteration) as e:
            print("[s3rec] NOTE: the slot's earlier recordings were not all kept (%s: %s)" % (type(e).__name__, e))


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "carry":
        sys.exit(__doc__)
    carry(sys.argv[2], sys.argv[3])
