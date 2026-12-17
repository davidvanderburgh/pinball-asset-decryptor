"""A Barrels of Fun game's Godot screens as a project the stock Godot editor
opens (PAD-2125).

A BoF game is one Godot 4 program with its pack appended (Labyrinth's a
format 2 pack, Godot 4.4; Winchester's and Dune's format 3, Godot 4.5; the
directory encrypted on some).  GDRE Tools can't read those packs as they are,
but PAD can (:mod:`.pck_directory`), so Extract copies the files into a plain
stock pack and has GDRE recover that into ``godot_project/``, through the
Spike 3 engine (:mod:`..stern.spike3_godot_project`, PAD-2090) without its
editor stand-ins for Stern's node types.

Write builds the project's changed scripts, scenes, pictures and fonts
against the game's own pack and gives them to the native packer
(:func:`.may_packer.pack_pck`), which puts them in, new files too, and
rewrites the directory.
"""

from __future__ import annotations

import os
import shutil
import struct

from ..stern import godot_pck as G
from ..stern import spike3_godot_project as GP
from . import pck_directory

PROJECT_DIR = GP.PROJECT_DIR
_CHUNK = 8 << 20
_HDR = 4 + 5 * 4 + 8 + 16 * 4


def _long(path):
    import sys
    return ("\\\\?\\" if sys.platform == "win32" else "") + os.path.abspath(path)


def engine(binary, pckdir):
    """``(major, minor, patch)`` of the Godot the pack was made with."""
    with open(_long(binary), "rb") as f:
        f.seek(pckdir.pck_off + 8)
        return struct.unpack("<3I", f.read(12))


def _path(praw):
    p = praw.rstrip(b"\0").decode("utf-8")
    return p[6:] if p.startswith("res://") else p


class DirPack:
    """The game's pack as :func:`GP.build` reads one (a
    :class:`godot_pck.Pack` look-alike): entries at their offsets in the
    program file."""

    def __init__(self, binary, pckdir):
        ver = engine(binary, pckdir)
        self.header = (G.MAGIC + struct.pack("<5I", 2, ver[0], ver[1], ver[2], 0)
                       + b"\0" * (_HDR - 24))
        self.file_base = 0
        self.origin = 0
        start = pckdir.pck_off + pckdir.base
        self.entries = [G.Entry(_path(e["praw"]), start + e["ofs"], e["size"],
                                e["md5"], e["flags"], e["praw"])
                        for e in pckdir.entries]
        self.by_path = {e.path: e for e in self.entries}

    def version(self):
        return struct.unpack_from("<4I", self.header, 4)


class _Reader:
    def __init__(self, path):
        self._f = open(_long(path), "rb")

    def __call__(self, off, n):
        self._f.seek(off)
        return self._f.read(n)

    def close(self):
        self._f.close()


def write_stock_pack(binary, pckdir, dest, cancel=None):
    """A plain format 2 pack at *dest* with every file of the game's pack:
    what GDRE Tools recovers the project from."""
    cancel = cancel or (lambda: False)
    pack = DirPack(binary, pckdir)
    order = sorted(pack.entries, key=lambda e: e.offset)
    raws = {e.path: G.raw_path("res://" + e.path) for e in order}
    dir_len = 4 + sum(4 + len(raws[e.path]) + 36 for e in order)
    file_base = _HDR + dir_len
    file_base += (-file_base) % 16
    placed, pos = {}, 0
    for e in order:
        placed[e.path] = pos
        pos += e.size + (-e.size) % 16
    head = bytearray(pack.header)
    struct.pack_into("<Q", head, 24, file_base)
    body = bytearray(struct.pack("<I", len(order)))
    for e in order:
        raw = raws[e.path]
        body += struct.pack("<I", len(raw)) + raw
        body += struct.pack("<QQ", placed[e.path], e.size) + e.md5
        body += struct.pack("<I", 0)
    read = _Reader(binary)
    try:
        with open(_long(dest), "wb") as out:
            out.write(bytes(head) + bytes(body)
                      + b"\0" * (file_base - _HDR - len(body)))
            for e in order:
                if cancel():
                    return False
                left, src = e.size, e.offset
                while left:
                    b = read(src, min(_CHUNK, left))
                    if not b:
                        raise G.PckError("the pack ended inside %s" % e.path)
                    out.write(b)
                    src += len(b)
                    left -= len(b)
                out.write(b"\0" * ((-e.size) % 16))
    finally:
        read.close()
    return True


def extract(binary, output_dir, log, cancel=None, executor=None):
    """Recover the Godot pack of program *binary* into
    ``<output_dir>/godot_project``.  ``True`` when the project was made."""
    cancel = cancel or (lambda: False)
    try:
        pckdir = pck_directory.read(binary)
    except pck_directory.DirectoryError as e:
        log("Godot project left out: the pack's file list can't be read "
            "(%s)." % e, "warning")
        return False
    if pckdir is None:
        log("Godot project left out: this game's pack has no file list PAD "
            "can read.", "warning")
        return False
    executor = executor or GP._executor()
    why = GP.gdre_missing(executor, log)
    if why:
        log("Godot project left out: %s." % why, "warning")
        return False
    card_path = os.path.basename(binary)
    ver = "%d.%d.%d" % engine(binary, pckdir)
    tmp = os.path.join(output_dir, ".pad_godot_tmp")
    os.makedirs(tmp, exist_ok=True)
    try:
        stock = os.path.join(tmp, "game.pck")
        log("Godot project: copying the %d files of the pack (Godot %s)..."
            % (len(pckdir.entries), ver), "info")
        if not write_stock_pack(binary, pckdir, stock, cancel):
            return False
        dest = os.path.join(output_dir, PROJECT_DIR)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        os.makedirs(dest, exist_ok=True)
        log("Godot project: recovering it with GDRE Tools (this takes a "
            "few minutes)...", "info")
        out = GP._gdre(executor, "--recover=%s --output=%s"
                       % (GP._q(executor, stock), GP._q(executor, dest)),
                       timeout=3600)
        GP.finish_project(dest, card_path, G.parse_file(stock),
                          standins=False)
        stats = [ln.strip() for ln in out.splitlines()
                 if ln.strip().startswith(("Successfully converted",
                                           "Failed conversions",
                                           "Scripts not decompiled"))]
        log("Godot project saved in %s/ (%s). Open it with Godot %s."
            % (PROJECT_DIR, "; ".join(" ".join(s.split()) for s in stats)
               or "recovered", ver), "success")
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def changed(assets_dir, baseline, log=None):
    """:func:`GP.changed` for the Extract in *assets_dir* (``{}`` when it
    has no project)."""
    if not os.path.isdir(os.path.join(assets_dir, PROJECT_DIR)):
        return {}
    return GP.changed(assets_dir, baseline, log)


def build(binary, todo, work_dir, log, cancel=None, name=None):
    """``(subs, adds)``: the files the project's changes (*todo*, from
    :func:`changed`) put into the pack of program *binary*, each
    ``{entry path: bytes}``.  Raises :class:`G.PckError` for a script that
    doesn't parse or a file that can't go in."""
    pckdir = pck_directory.read(binary)
    if pckdir is None:
        raise G.PckError("this game's pack has no file list PAD can read")
    pack = DirPack(binary, pckdir)
    name = name or os.path.basename(binary)
    subs, adds = {}, {}
    read = _Reader(binary)
    try:
        for n, (card_path, (proj, eng, items)) in enumerate(sorted(todo.items())):
            if card_path != name:
                log("Godot project: it was made from %s, not %s; its changes "
                    "go into %s." % (card_path, name, name), "warning")
            b = GP.build(pack, read, proj, eng, items,
                         os.path.join(work_dir, "project_%d" % n), log,
                         cancel=cancel)
            if b is None:
                return None
            subs.update(b.subs)
            adds.update(b.adds)
            log("Godot project: %d changed file(s)%s to put in." % (
                b.n_script + b.n_scene + b.n_picture + b.n_other,
                (" (%d new)" % b.n_new) if b.n_new else ""), "info")
    finally:
        read.close()
    return subs, adds
