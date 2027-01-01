#!/usr/bin/env python3
"""Change a Barrels of Fun game program where it lies (PAD-2730).

A Write swaps a few files in a 2.8 GB program.  ``plugins/bof/pck_directory.plan_rewrite`` says what the new
program is made of, in order: ``["copy", old offset, length]`` for what it keeps and ``["data", offset in the
blob, length]`` for what is new.  This moves the kept parts to their new places inside the same file and then
writes the new ones, so nothing is copied out of Linux and back.

The order makes it safe.  Kept parts stay in order and never overlap, so a part moving towards the end can only
land on a later part that moves the same way, and one moving towards the start on an earlier one: the first kind
go last part first, each from its own end, the second kind first part first.

    splice.py PROGRAM PLAN.json BLOB

Prints ``Completed: N%``.  Exit 3: refused, and the program is as it was.  ``Changing the program`` is printed
before the first byte is written: a failure after it leaves a program nobody may use.
Python's own library only; runs on Linux (WSL too) and on a Mac, and in the app itself.
"""
import json
import os
import sys

BLOCK = 8 << 20
STARTED = "Changing the program"
EXIT_REFUSED = 3


class Refused(Exception):
    """The plan does not fit the file; nothing was written."""


def layout(pieces, size, blob_size):
    """``(moves, puts, new size)``: moves ``(from, to, length)``, puts ``(blob offset, to, length)``."""
    moves, puts, at, kept = [], [], 0, 0
    for kind, start, length in pieces:
        if length <= 0 or start < 0:
            raise Refused("a part with no length")
        if kind == "copy":
            if start < kept or start + length > size:
                raise Refused("the kept parts are out of order, or past the end of the program")
            kept = start + length
            moves.append((start, at, length))
        elif kind == "data":
            if start + length > blob_size:
                raise Refused("new data past the end of its file")
            puts.append((start, at, length))
        else:
            raise Refused("unknown part %r" % (kind,))
        at += length
    return moves, puts, at


def _exactly(f, at, n):
    f.seek(at)
    data = f.read(n)
    if len(data) != n:
        raise OSError("short read at %d" % at)
    return data


def apply(path, pieces, blob_path, old_size, say=print, cancelled=lambda: False):
    """Make the file *path*, *old_size* bytes now, what *pieces* says.  False when cancelled part way."""
    with open(path, "r+b", buffering=0) as raw, open(blob_path, "rb") as blob:
        f = _Whole(raw)
        size = os.fstat(raw.fileno()).st_size
        if size != old_size:
            raise Refused("the program is %d bytes, not the %d the plan is for" % (size, old_size))
        moves, puts, new_size = layout(pieces, size, os.fstat(blob.fileno()).st_size)
        right = [m for m in moves if m[1] > m[0]]
        left = [m for m in moves if m[1] < m[0]]
        total = sum(m[2] for m in right + left) + sum(p[2] for p in puts) or 1
        done, shown = 0, -1

        def count(n):
            nonlocal done, shown
            done += n
            if done * 100 // total > shown:
                shown = done * 100 // total
                say("Completed: %d%%" % shown)

        if cancelled():
            return False
        say(STARTED)
        for src, dst, length in reversed(right):
            while length:
                if cancelled():
                    return False
                n = min(BLOCK, length)
                length -= n
                f.write(dst + length, _exactly(f, src + length, n))
                count(n)
        for src, dst, length in left:
            gone = 0
            while gone < length:
                if cancelled():
                    return False
                n = min(BLOCK, length - gone)
                f.write(dst + gone, _exactly(f, src + gone, n))
                gone += n
                count(n)
        for src, dst, length in puts:
            gone = 0
            while gone < length:
                if cancelled():
                    return False
                n = min(BLOCK, length - gone)
                f.write(dst + gone, _exactly(blob, src + gone, n))
                gone += n
                count(n)
        raw.truncate(new_size)
    return True


class _Whole:
    """An unbuffered file whose reads and writes are whole: one call may do less than it was asked."""

    def __init__(self, raw):
        self.raw, self.seek = raw, raw.seek

    def read(self, n):
        parts = []
        while n:
            part = self.raw.read(n)
            if not part:
                break
            parts.append(part)
            n -= len(part)
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def write(self, at, data):
        self.raw.seek(at)
        view = memoryview(data)
        while view:
            view = view[self.raw.write(view):]


def main(argv):
    program, plan, blob = argv
    with open(plan, encoding="utf-8") as f:
        plan = json.load(f)
    try:
        apply(program, plan["pieces"], blob, plan["old_size"], say=lambda s: print(s, flush=True))
    except Refused as e:
        print("Refused: %s" % e, flush=True)
        return EXIT_REFUSED
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
