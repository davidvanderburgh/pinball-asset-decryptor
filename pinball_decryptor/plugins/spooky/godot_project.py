"""Looney Tunes' Godot screens as a project the stock Godot editor opens
(PAD-2125).

Spooky's Looney Tunes is a Godot 4.1 game whose resources are a plain pack
(format 2, no encryption) appended to the program, ``main.x86_64``::

    ELF program | pack | u64 pack size | "GDPC"

and its file_base counts from the start of the program, not the pack (no
relative-file-base flag).  Extract recovers the pack with GDRE Tools into
``godot_project/`` through the Spike 3 engine
(:mod:`..stern.spike3_godot_project`, PAD-2090), without the editor stand-ins
for Stern's own node types; Write builds the project's changed scripts,
scenes, pictures and fonts back into the pack and the pack back onto the
program, which then goes into the update in place of the extracted one.
"""

from __future__ import annotations

import os
import shutil
import struct

from ..stern import godot_pck as G
from ..stern import spike3_godot_project as GP

#: the folder of the project in an Extract (kept out of the update)
PROJECT_DIR = GP.PROJECT_DIR
_TRAILER = 12
_CHUNK = 8 << 20


def embedded_pack(path):
    """``(start, size)`` of the pack appended to program *path*, or ``None``
    when it has none."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            if end < _TRAILER + 4:
                return None
            f.seek(end - _TRAILER)
            size, magic = struct.unpack("<Q4s", f.read(_TRAILER))
            if magic != G.MAGIC or size <= 0 or size > end - _TRAILER:
                return None
            start = end - _TRAILER - size
            f.seek(start)
            if f.read(4) != G.MAGIC:
                return None
            return start, size
    except OSError:
        return None


class _Reader:
    """``read(offset, n)`` over the pack inside a program."""

    def __init__(self, path, start):
        self._f = open(path, "rb")
        self._start = start

    def __call__(self, off, n):
        self._f.seek(self._start + off)
        return self._f.read(n)

    def close(self):
        self._f.close()


def extract(binary, output_dir, log, progress=None, cancel=None):
    """Recover the pack of program *binary* (inside *output_dir*) into
    ``godot_project/``.  ``True`` when the project was made."""
    where = embedded_pack(binary)
    if where is None:
        log("Godot project left out: %s carries no Godot pack."
            % os.path.basename(binary), "warning")
        return False
    rel = os.path.relpath(binary, output_dir).replace(os.sep, "/")
    read = _Reader(binary, where[0])
    try:
        return GP.extract_projects([(rel, read)], output_dir, log,
                                   progress=progress, cancel=cancel,
                                   standins=False,
                                   origins={rel: where[0]}) > 0
    except G.PckError as e:
        log("Godot project left out: %s" % e, "warning")
        return False
    finally:
        read.close()


def build_programs(assets_dir, baseline, work_dir, log, cancel=None):
    """``{program path in the update: rebuilt program file}`` for every
    project whose files changed since the Extract; ``{}`` when none did.
    Raises :class:`GP.ProjectError` (a :class:`G.PckError`) for a script
    that doesn't parse or a file that can't go in."""
    cancel = cancel or (lambda: False)
    todo = GP.changed(assets_dir, baseline, log)
    out = {}
    for n, (rel, (proj, engine, items)) in enumerate(sorted(todo.items())):
        binary = os.path.join(assets_dir, *rel.split("/"))
        where = embedded_pack(binary)
        if where is None:
            raise G.PckError("%s carries no Godot pack" % rel)
        start, _size = where
        read = _Reader(binary, start)
        try:
            pack = G.parse(read, start)
            b = GP.build(pack, read, proj, engine, items,
                         os.path.join(work_dir, "project_%d" % n), log,
                         cancel=cancel)
            if b is None or cancel():
                return {}
            if not b.subs and not b.adds:
                continue
            staged = os.path.join(work_dir, "%d_%s" % (n, os.path.basename(rel)))
            with open(staged, "wb") as f, open(binary, "rb") as src:
                left = start
                while left:
                    chunk = src.read(min(_CHUNK, left))
                    if not chunk:
                        raise G.PckError("%s ended before its pack" % rel)
                    f.write(chunk)
                    left -= len(chunk)
                size = G.rewrite(pack, read, f, b.subs, adds=b.adds or None)
                f.write(struct.pack("<Q", size) + G.MAGIC)
            shutil.copymode(binary, staged)
            n_files = b.n_script + b.n_scene + b.n_picture + b.n_other
            log("Godot project: %d changed file(s)%s built into %s."
                % (n_files, (" (%d new)" % b.n_new) if b.n_new else "", rel),
                "info")
            out[rel] = staged
        finally:
            read.close()
    return out
