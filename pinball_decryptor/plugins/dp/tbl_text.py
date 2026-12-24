"""Editable screen text in Dutch Pinball's Python games (PAD-2159).

The Big Lebowski (``<ver>/start``, Linux) and Bride of Pinbot 2.0
(``<ver>/start.exe``, Windows) are PyInstaller 3 builds of a Python 2.7
game.  The program ends in a CArchive: a table of entries, one of which is
the PYZ, a zlib-compressed store of every module's code object, the game's
own (``game.*``, ``dp.*``) among them.  The lines the game draws in code -
``set_text``, ``show_message``, ``label_text`` and the like - are string
constants in those code objects, so the Text tab's rows are those
constants (core/py27_text finds them), under the program's path.

Most of what these games show are pictures (``.cdmd`` sequences, on the
Images tab), so the rows are the smaller set of words the code draws itself.

A Write may make a line longer or shorter: it re-marshals the edited code
objects, rebuilds the PYZ with a fresh table of contents, and moves
everything after it in the CArchive by the difference (its table and the
cookie that tells the boot loader where the archive starts).  Nothing in
the program checks the archive's bytes.  A line has to keep the Python
format codes it has (``%s``, ``{0}``): the game fills them in.

Alice in Wonderland (AAIW) is a native program under /opt on its disk image
and never in a project, so it has no rows.
"""
from __future__ import absolute_import

import os
import re
import struct
import zlib

from ...core import py27_text
from ...core.translate import GameWords

_COOKIE = b"MEI\x0c\x0b\x0a\x0b\x0e"
_COOKIE_LEN = 8 + 16 + 64          # magic, 4 ints, the Python library's name
_ENTRY = struct.Struct("!iiiiBc")
_PYZ_MAGIC = b"PYZ\x00"
_PROGRAMS = ("start", "start.exe")
#: the game's own packages; the rest is Python's library and the engine's
_PACKAGES = ("game", "dp")
_SHOW_CALLS = {"set_text", "show_message", "label_text", "display_text",
               "show_text"}
_FIELD = re.compile(r"(^|_)(text|title|message|caption|label|banner)$"
                    r"|^MODE_[A-Z_]+$", re.I)
_CODE_RE = re.compile(r"%[-+ 0#]*\d*(?:\.\d+)?[a-zA-Z]|\{[^{}]*\}")
_SKIP_DIRS = {"text", ".orig", "logs", "_DECODED VIDEOS"}


class _Entry(object):
    __slots__ = ("pos", "clen", "ulen", "flag", "typ", "name_raw", "size")

    @property
    def name(self):
        return self.name_raw.rstrip(b"\x00").decode("utf-8", "replace")


class _Archive(object):
    """A PyInstaller CArchive at the end of *raw*, and the PYZ in it."""

    def __init__(self, raw):
        at = raw.rfind(_COOKIE, max(0, len(raw) - 65536))
        if at < 0:
            raise ValueError("not a PyInstaller program")
        length, tocoff, toclen, pyvers = struct.unpack_from("!iiii", raw,
                                                            at + 8)
        self.raw, self.cookie_at = raw, at
        self.pkg = at + _COOKIE_LEN - length
        self.tocoff, self.toclen, self.length = tocoff, toclen, length
        self.entries = []
        p, end = self.pkg + tocoff, self.pkg + tocoff + toclen
        while p < end:
            e = _Entry()
            e.size, e.pos, e.clen, e.ulen, e.flag, e.typ = \
                _ENTRY.unpack_from(raw, p)
            e.name_raw = raw[p + _ENTRY.size:p + e.size]
            self.entries.append(e)
            p += e.size
        zs = [e for e in self.entries if e.typ == b"z"]
        if len(zs) != 1 or zs[0].flag:
            raise ValueError("no plain PYZ in the program")
        self.pyz = zs[0]
        start = self.pkg + self.pyz.pos
        pyz = raw[start:start + self.pyz.clen]
        if pyz[:4] != _PYZ_MAGIC or pyz[4:8] != py27_text.MAGIC:
            raise ValueError("the PYZ is not Python 2.7")
        self.pyz_data = pyz
        r = py27_text._Reader(pyz)
        r.i = struct.unpack_from("!i", pyz, 8)[0]
        self.modules = []           # [(name, typecode, pos, len)]
        for name, info in r.obj():
            kind, pos, n = info
            self.modules.append((name.text(), kind, pos, n))

    def game_modules(self):
        for name, _k, pos, n in self.modules:
            if name.split(".")[0] in _PACKAGES:
                yield name, pos, n

    def code(self, pos, n):
        """A module's marshalled code object, behind a fake 8-byte .pyc
        header so py27_text can read it."""
        return py27_text.MAGIC + b"\x00" * 4 + zlib.decompress(
            self.pyz_data[pos:pos + n])

    def rebuilt(self, changed):
        """The program with modules *changed* ({name: .pyc bytes}) put in."""
        blobs, toc = [], []
        at = 12
        for name, kind, pos, n in self.modules:
            blob = (zlib.compress(changed[name][8:], 9) if name in changed
                    else self.pyz_data[pos:pos + n])
            toc.append((name, kind, at, len(blob)))
            blobs.append(blob)
            at += len(blob)
        out = [b"\x5b", struct.pack("<i", len(toc))]
        for name, kind, pos, n in toc:
            raw = name.encode("utf-8")
            out += [b"(", struct.pack("<i", 2), b"s", struct.pack("<i",
                    len(raw)), raw, b"(", struct.pack("<i", 3)]
            out += [b"i" + struct.pack("<i", v) for v in (kind, pos, n)]
        pyz = (_PYZ_MAGIC + py27_text.MAGIC + struct.pack("!i", at)
               + b"".join(blobs) + b"".join(out))

        raw, z = self.raw, self.pyz
        delta = len(pyz) - z.clen
        z_start = self.pkg + z.pos
        table = []
        for e in self.entries:
            pos = e.pos + delta if e.pos > z.pos else e.pos
            n = len(pyz) if e is z else e.clen
            un = len(pyz) if e is z else e.ulen
            table.append(_ENTRY.pack(e.size, pos, n, un, e.flag, e.typ)
                         + e.name_raw)
        toc_at = self.pkg + self.tocoff
        cookie = (_COOKIE + struct.pack("!iiii", self.length + delta,
                                        self.tocoff + delta, self.toclen,
                                        struct.unpack_from(
                                            "!i", raw, self.cookie_at + 20)[0])
                  + raw[self.cookie_at + 24:self.cookie_at + _COOKIE_LEN])
        return b"".join([
            raw[:z_start], pyz, raw[z_start + z.clen:toc_at],
            b"".join(table), raw[toc_at + self.toclen:self.cookie_at],
            cookie, raw[self.cookie_at + _COOKIE_LEN:]])


def _shown(text):
    """Is constant *text* a line a player reads?"""
    if not re.search(r"[A-Za-z]{2}", text) or len(text) > 200:
        return False
    if any(c in text for c in "\n\r\t") or text.strip() != text.strip(" "):
        return False
    rest = _CODE_RE.sub("", text)
    # file names, module paths and identifiers are code, not words
    if re.match(r"^[\w.\-/]+$", rest) and not re.search(r"[A-Z]{2}|\s", rest):
        return False
    return not re.search(r"\.(png|wav|ogg|cdmd|py|ttf|txt|json)$", rest, re.I)


def _spans(data):
    return [(a, b, t) for a, b, t in py27_text.spans(
        data, _SHOW_CALLS, set(), _FIELD) if _shown(t)]


def is_program(raw):
    try:
        _Archive(raw)
    except (ValueError, struct.error, IndexError, TypeError, zlib.error):
        return False
    return True


def scan(raw):
    """``[{"original", "budget", "grow"}]``, one per distinct line the
    game's code draws."""
    arc = _Archive(raw)
    rows, seen = [], set()
    for _name, pos, n in arc.game_modules():
        try:
            data = arc.code(pos, n)
            found = _spans(data)
        except (ValueError, zlib.error, struct.error, IndexError):
            continue
        for _a, _b, text in found:
            if text not in seen:
                seen.add(text)
                rows.append({"original": text, "budget": max(256, len(text)),
                             "grow": True})
    return rows


def find_programs(project):
    """``[rel]`` of the PyInstaller programs in the project's version
    folders (``1.15/start``, ``1.21/start.exe``)."""
    out = []
    if not os.path.isdir(project):
        return out
    for top in sorted(os.listdir(project)):
        if top in _SKIP_DIRS or top.startswith("."):
            continue
        for fn in _PROGRAMS:
            path = os.path.join(project, top, fn)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                head = f.read(4)
                f.seek(max(0, os.path.getsize(path) - 65536))
                tail = f.read()
            if head in (b"\x7fELF", b"MZ\x90\x00") or head[:2] == b"MZ":
                if _COOKIE in tail:
                    out.append("%s/%s" % (top, fn))
    return out


def fit(orig, new, kind):
    """*new* as it can go in *orig*'s place, or ``(None, why)``."""
    if _CODE_RE.findall(orig) != _CODE_RE.findall(new):
        return None, "has to keep the game's codes (%s) as they are" % (
            " ".join(_CODE_RE.findall(orig)) or "none")
    if kind == b"s" and any(ord(c) > 126 or ord(c) < 32 for c in new):
        bad = sorted(set(c for c in new if ord(c) > 126 or ord(c) < 32))
        return None, "uses characters the game can't show (%s)" % "".join(bad)
    return new, None


def _edit(rel, live, want):
    with open(live, "rb") as f:
        raw = f.read()
    arc = _Archive(raw)
    done, refused, changed = set(), {}, {}
    for name, pos, n in arc.game_modules():
        try:
            data = arc.code(pos, n)
            found = _spans(data)
        except (ValueError, zlib.error, struct.error, IndexError):
            continue
        hits = [s for s in found if s[2] in want]
        if not hits:
            continue
        out = bytearray(data)
        for a, b, text in sorted(hits, reverse=True):
            new, why = fit(text, want[text], data[a:a + 1])
            if new is None:
                refused[text] = why
                continue
            out[a:b] = py27_text.encode(data[a:b], new)
            done.add(text)
        if out != data:
            changed[name] = bytes(out)
    if changed:
        new = arc.rebuilt(changed)
        _Archive(new)                      # it has to read back
        with open(live, "wb") as f:
            f.write(new)
    return done, [(t, w) for t, w in refused.items() if t not in done]


def extract_text(project, log=None):
    """Write the program's lines to ``text/strings.tsv``, keeping
    replacements already typed.  Returns the number of rows; never raises."""
    from ...core import staged_originals, text_manifest
    log = log or (lambda *a, **k: None)
    rows = []
    try:
        for rel in find_programs(project):
            src = (staged_originals.snapshot_path(project, rel)
                   or os.path.join(project, *rel.split("/")))
            with open(src, "rb") as f:
                for r in scan(f.read()):
                    r["path"] = rel
                    rows.append(r)
    except Exception as e:                              # noqa: BLE001
        log("Couldn't read the game's text (%s)." % e, "warning")
        return 0
    if not rows:
        return 0
    try:
        kept = {(r["path"], r["original"]): r["replacement"]
                for r in text_manifest.load(project) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    for r in rows:
        r["replacement"] = kept.get((r["path"], r["original"]), "")
    try:
        text_manifest.save(project, rows)
    except OSError as e:
        log("Couldn't write text/strings.tsv (%s); text skipped." % e,
            "warning")
        return 0
    log("Display text: %d line(s) of the game's program in "
        "text/strings.tsv (edit them on the Text tab)." % len(rows), "info")
    return len(rows)


def ensure_manifest(project, log=None):
    from ...core import text_manifest
    if os.path.isfile(text_manifest.manifest_path(project)):
        return True
    return extract_text(project, log) > 0


def apply_text_edits(project, log_cb=None):
    """Write the Text tab's edits into the game program.  Returns the
    number of lines written."""
    from ...core import text_files, text_manifest
    try:
        edits = text_manifest.changed(project)
    except (OSError, ValueError):
        edits = {}
    progs = set(find_programs(project))
    mine = {k: dict(v) for k, v in edits.items() if k in progs}
    rels = set(mine) | text_files.pending(project, progs)
    return text_files.rebuild(project, rels, mine, _edit, log_cb=log_cb)


class ProgramWords(GameWords):
    """What Translate has to know of these lines (PAD-2402)."""

    def held(self, row, words):
        return fit(row["original"], words, b"s")[0]
