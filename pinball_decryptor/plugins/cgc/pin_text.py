"""Editable display text in Cactus Canyon Remastered's program (PAD-2159).

Cactus Canyon runs ``pin``, a native 32-bit ARM rewrite of the game (not the
WPC ROM in ``ccdata/rom``, which it never opens).  Every word it puts on the
display is a C string in the program's ``.rodata``, reached through an
absolute 32-bit pointer: a ``char*`` table in ``.data`` or a literal pool
next to the code that uses it.

So a row is a capitals line in ``.rodata`` that some aligned 32-bit word in
the program points at the start of.  Edits are made in place: the new line
may use the original's bytes plus the NUL padding the linker left after it
(the next string starts on a 4-byte boundary), and a shorter one ends with a
NUL so the font draws exactly the new words.  A longer line would mean moving
it and every pointer to it, which can't be done safely in code that builds
addresses from literal pools, so lines never grow.

Left out on purpose: a string another pointer lands inside (the linker folded
a shorter line into its tail, and an edit would change both), lines with
lowercase letters or identifier marks (``_``, file names, debug ``printf``),
and strings reached only as base + offset (no pointer to find).

Pulp Fiction's ``pin`` (1.02) is built the same way, and gives 128 rows: its
service, test and audit screens.  Its in-play words (JACKPOT, GAME OVER) are
not strings at all but pictures packed inside the program, so they are not
on this tab.  The program checks only its audits, adjustments and SPI
packets, never itself, and an edit changes the bytes of the line alone.
There is no Pulp Fiction rig, so that was checked on the card's own program
rather than run.
"""
from __future__ import absolute_import

import os
import re
import struct

_ELF_MAGIC = b"\x7fELF"
_EM_ARM = 40
_PROGRAMS = ("pin",)
_SKIP_DIRS = {"text", ".orig", "logs", "build", "dmd", "pad_mods", "modes"}
_STR_RE = re.compile(rb"[\x20-\x7e]{3,}")
# printf conversions the program fills in; they stay exactly as they are
_CODE_RE = re.compile(r"%[-+ 0#]*\d*(?:\.\d+)?[a-zA-Z]|#\d+#")
_ALLOWED = re.compile(r"^[A-Z0-9 !\"#&'()*+,\-./:;<=>?@\[\]$]*$")
_WORD = re.compile(r"[A-Z]{3}")


def _sections(raw):
    """``{name: (addr, offset, size)}`` of a little-endian ARM32 ELF, or
    None."""
    try:
        if raw[:4] != _ELF_MAGIC or raw[4] != 1 or raw[5] != 1:
            return None
        if struct.unpack_from("<H", raw, 18)[0] != _EM_ARM:
            return None
        shoff = struct.unpack_from("<I", raw, 0x20)[0]
        shentsize, shnum, shstrndx = struct.unpack_from("<HHH", raw, 0x2e)
        hdrs = [struct.unpack_from("<IIIIII", raw, shoff + i * shentsize)
                for i in range(shnum)]
        strtab = hdrs[shstrndx][4]
        out = {}
        for name, typ, _flags, addr, off, size in hdrs:
            end = raw.index(b"\x00", strtab + name)
            if typ != 8:                                   # not NOBITS
                out[raw[strtab + name:end].decode("latin-1")] = (
                    addr, off, size)
        return out
    except (struct.error, ValueError, IndexError):
        return None


def is_program(raw):
    s = _sections(raw)
    return bool(s and ".rodata" in s)


def _shown(text):
    rest = _CODE_RE.sub("", text)
    # lamp and switch tags ("GI3G", "PL4.3", "W4EL") are names in the
    # program, not lines a player reads: a display line has a word in it
    if not _WORD.search(rest):
        return False
    return bool(_ALLOWED.match(rest))


def spans(raw):
    """``[(offset, text, room)]`` of the display lines in ``.rodata``: *room*
    is how many bytes an edit may use (the text plus the padding after it,
    less the closing NUL)."""
    secs = _sections(raw)
    if not secs or ".rodata" not in secs:
        return []
    r_addr, r_off, r_size = secs[".rodata"]
    words = set()
    for name in (".data", ".rodata", ".text", ".data.rel.ro"):
        if name in secs:
            _a, off, size = secs[name]
            start = off + (-off % 4)
            words.update(struct.unpack_from(
                "<%dI" % ((off + size - start) // 4), raw, start))
    body = raw[r_off:r_off + r_size]
    found = []
    for m in _STR_RE.finditer(body):
        s, e = m.start(), m.end()
        if (s and body[s - 1]) or e >= len(body) or body[e]:
            continue                                   # not a whole C string
        found.append((s, e))
    out = []
    for s, e in found:
        va = r_addr + s
        if va not in words:
            continue
        if any(v in words for v in range(va + 1, r_addr + e + 1)):
            continue                                   # a folded tail
        text = body[s:e].decode("latin-1")
        if not _shown(text):
            continue
        pad = e
        while pad < len(body) and body[pad] == 0:
            pad += 1
        nxt = r_addr + pad
        if pad < len(body) and any(v in words for v in range(
                r_addr + e + 1, nxt)):
            pad = e + 1                     # padding someone points at
        out.append((r_off + s, text, (pad - s) - 1))
    return out


def scan(raw):
    rows, seen = [], set()
    for _off, text, room in spans(raw):
        if text in seen:
            continue
        seen.add(text)
        rows.append({"original": text, "budget": room, "fixed": True})
    return rows


def find_programs(project):
    """``[rel]`` of the ARM programs named ``pin`` the game runs."""
    out = []
    if not os.path.isdir(project):
        return out
    for root, dirs, files in os.walk(project):
        rel_root = os.path.relpath(root, project).replace(os.sep, "/")
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                         and not (rel_root == "." and d in _SKIP_DIRS))
        for fn in sorted(files):
            if fn not in _PROGRAMS:
                continue
            path = os.path.join(root, fn)
            try:
                with open(path, "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            if is_program(raw) and spans(raw):
                out.append(fn if rel_root == "." else rel_root + "/" + fn)
    return out


def fit(orig, new, room):
    """*new* as the program will hold it, or ``(None, why)``."""
    new = new.upper()
    if _CODE_RE.findall(new) != _CODE_RE.findall(orig):
        return None, "has to keep the game's codes (%s) as they are" % (
            " ".join(_CODE_RE.findall(orig)) or "none")
    rest = _CODE_RE.sub("", new)
    if not _ALLOWED.match(rest):
        bad = sorted(set(c for c in rest if not _ALLOWED.match(c)))
        return None, "uses characters the game's font doesn't have (%s)" % (
            "".join(bad))
    if len(new) > room:
        return None, "is longer than the %d characters there is room for" % (
            room)
    return new, None


def _edit(rel, live, want):
    with open(live, "rb") as f:
        raw = bytearray(f.read())
    done, refused = set(), []
    for off, text, room in spans(bytes(raw)):
        if text not in want:
            continue
        new, why = fit(text, want[text], room)
        if new is None:
            refused.append((text, why))
            continue
        b = new.encode("latin-1")
        raw[off:off + room] = b + b"\x00" * (room - len(b))
        done.add(text)
    if done:
        with open(live, "wb") as f:
            f.write(raw)
    return done, list({t: w for t, w in refused}.items())
