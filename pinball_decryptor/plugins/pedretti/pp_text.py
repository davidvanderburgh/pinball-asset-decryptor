"""Editable display text in TOTAN Remake's program ``update/pp`` (PAD-2159).

TOTAN runs ``pp``, the same CGC engine as Cactus Canyon's ``pin``
(``plugins/cgc/pin_text.py``), built for 64-bit ARM.  Every word it puts on
the display is a C string in the program's ``.rodata``.  On 64-bit ARM the
program reaches a string in one of three ways:

* code builds its address with ``adrp`` + ``add`` (or a single ``adr``);
* a pointer table in ``.data`` / ``.data.rel.ro`` holds it, written at load
  time by an ``R_AARCH64_RELATIVE`` relocation (the program is a PIE);
* rarely, a plain 64-bit word holding the address.

So a row is a capitals line in ``.rodata`` that one of those points at the
start of, and nothing points inside of.  Lines the compiler copies with
plain loads (``ldr`` from the string, for a short ``strcpy`` it inlined) are
left out: the code copies a fixed number of bytes there, so a changed line
would be cut short or run on.

Edits are made in place, exactly as on Cactus Canyon: the new line may use
the original's bytes plus the NUL padding the linker left after it, and a
shorter one ends with a NUL so the font draws exactly the new words.  A
longer line would mean moving it and rewriting every instruction pair that
builds its address, which this doesn't do, so TOTAN text never grows.
"""
from __future__ import absolute_import

import os
import struct

from ...core.translate import GameWords
from ..cgc import pin_text

_ELF_MAGIC = b"\x7fELF"
_EM_AARCH64 = 183
_R_AARCH64_RELATIVE = 1027
PROGRAM = "update/pp"


def _sections(raw):
    """``{name: (addr, offset, size, type)}`` of a little-endian AArch64
    ELF, or None."""
    try:
        if raw[:4] != _ELF_MAGIC or raw[4] != 2 or raw[5] != 1:
            return None
        if struct.unpack_from("<H", raw, 18)[0] != _EM_AARCH64:
            return None
        shoff = struct.unpack_from("<Q", raw, 0x28)[0]
        shentsize, shnum, shstrndx = struct.unpack_from("<HHH", raw, 0x3a)
        hdrs = [struct.unpack_from("<IIQQQQ", raw, shoff + i * shentsize)
                for i in range(shnum)]
        strtab = hdrs[shstrndx][4]
        out = {}
        for name, typ, _flags, addr, off, size in hdrs:
            end = raw.index(b"\x00", strtab + name)
            if typ != 8:                                   # not NOBITS
                out[raw[strtab + name:end].decode("latin-1")] = (
                    addr, off, size, typ)
        return out
    except (struct.error, ValueError, IndexError):
        return None


def is_program(raw):
    s = _sections(raw)
    return bool(s and ".rodata" in s and ".text" in s)


def _sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def _code_refs(raw, text):
    """``(addrs, loads)``: addresses code builds with adrp+add or adr, and
    ``(addr, size)`` of the plain loads it makes from a page it built."""
    addr, off, size, _t = text
    n = size // 4
    words = struct.unpack_from("<%dI" % n, raw, off)
    page = {}
    addrs, loads = set(), []
    for i, w in enumerate(words):
        pc = addr + 4 * i
        if (w & 0x9F000000) == 0x90000000:                 # adrp
            imm = ((w >> 5) & 0x7FFFF) << 2 | (w >> 29) & 3
            page[w & 31] = (pc & ~0xFFF) + (_sext(imm, 21) << 12)
            continue
        if (w & 0x9F000000) == 0x10000000:                 # adr
            imm = ((w >> 5) & 0x7FFFF) << 2 | (w >> 29) & 3
            addrs.add(pc + _sext(imm, 21))
            page.pop(w & 31, None)
            continue
        if (w & 0xFF800000) == 0x91000000:                 # add xd, xn, #imm
            rn, rd = (w >> 5) & 31, w & 31
            if rn in page:
                sh = 12 if w & 0x00400000 else 0
                addrs.add(page[rn] + (((w >> 10) & 0xFFF) << sh))
            if rd != rn or rn not in page:
                page.pop(rd, None)
            continue
        if (w & 0x3B000000) == 0x39000000:          # ldr/str unsigned imm
            rn, rt = (w >> 5) & 31, w & 31
            if rn in page and w & 0x00400000:              # a load
                sz = (w >> 30) & 3
                if w & 0x04000000 and (w >> 23) & 1:       # 128-bit SIMD
                    sz = 4
                nbytes = 1 << sz
                loads.append((page[rn] + ((w >> 10) & 0xFFF) * nbytes,
                              nbytes))
            if not (w & 0x04000000):
                page.pop(rt, None)
            continue
        if (w & 0x3B400000) == 0x29400000:          # ldp signed offset
            rn = (w >> 5) & 31
            if rn in page:
                opc = w >> 30
                simd = bool(w & 0x04000000)
                nbytes = (4 << opc) if simd else (8 if opc & 2 else 4)
                loads.append((page[rn] + _sext((w >> 15) & 0x7F, 7) * nbytes,
                              2 * nbytes))
            if not (w & 0x04000000):
                page.pop(w & 31, None)
                page.pop((w >> 10) & 31, None)
            continue
        # anything else that writes a general register forgets its page
        if (w & 0x1F000000) not in (0x14000000, 0x15000000, 0x16000000,
                                    0x17000000):           # not b/bl
            page.pop(w & 31, None)
    return addrs, loads


def _data_refs(raw, secs):
    out = set()
    for name, (_a, off, size, typ) in secs.items():
        if typ == 4 and name.startswith(".rela"):          # SHT_RELA
            for i in range(size // 24):
                _o, info, add = struct.unpack_from("<QQq", raw, off + 24 * i)
                if info & 0xFFFFFFFF == _R_AARCH64_RELATIVE:
                    out.add(add)
    for name in (".data", ".data.rel.ro", ".rodata", ".init_array"):
        if name in secs:
            _a, off, size, _t = secs[name]
            start = off + (-off % 8)
            out.update(struct.unpack_from(
                "<%dQ" % ((off + size - start) // 8), raw, start))
    return out


def spans(raw):
    """``[(offset, text, room)]`` of the display lines in ``.rodata``."""
    secs = _sections(raw)
    if not secs or ".rodata" not in secs or ".text" not in secs:
        return []
    r_addr, r_off, r_size, _t = secs[".rodata"]
    refs, loads = _code_refs(raw, secs[".text"])
    refs |= _data_refs(raw, secs)
    body = raw[r_off:r_off + r_size]
    loaded = set()
    for a, n in loads:
        if r_addr <= a < r_addr + r_size:
            loaded.update(range(a, a + n))
    out = []
    for m in pin_text._STR_RE.finditer(body):
        s, e = m.start(), m.end()
        if (s and body[s - 1]) or e >= len(body) or body[e]:
            continue                                   # not a whole C string
        va = r_addr + s
        if va not in refs:
            continue
        pad = e
        while pad < len(body) and body[pad] == 0:
            pad += 1
        if any(v in refs for v in range(va + 1, r_addr + e + 1)):
            continue                                   # a folded tail
        if any(v in loaded for v in range(va, r_addr + pad)):
            continue                                   # an inlined copy
        text = body[s:e].decode("latin-1")
        if not pin_text._shown(text):
            continue
        if any(v in refs for v in range(r_addr + e + 1, r_addr + pad)):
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


def _edit(rel, live, want):
    with open(live, "rb") as f:
        raw = bytearray(f.read())
    done, refused = set(), []
    for off, text, room in spans(bytes(raw)):
        if text not in want:
            continue
        new, why = pin_text.fit(text, want[text], room)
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


def extract_text(project, log=None):
    """Write ``update/pp``'s lines to ``text/strings.tsv``, keeping
    replacements already typed.  Returns the number of rows; never raises."""
    from ...core import staged_originals, text_manifest
    log = log or (lambda *a, **k: None)
    src = (staged_originals.snapshot_path(project, PROGRAM)
           or os.path.join(project, *PROGRAM.split("/")))
    try:
        with open(src, "rb") as f:
            raw = f.read()
    except OSError:
        return 0
    rows = scan(raw) if is_program(raw) else []
    if not rows:
        return 0
    try:
        kept = {r["original"]: r["replacement"]
                for r in text_manifest.load(project) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    for r in rows:
        r["path"] = PROGRAM
        r["replacement"] = kept.get(r["original"], "")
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
    """Write the Text tab's edits into ``update/pp``.  Returns the number of
    lines written."""
    from ...core import text_files, text_manifest
    if not os.path.isfile(os.path.join(project, *PROGRAM.split("/"))):
        return 0
    try:
        edits = text_manifest.changed(project)
    except (OSError, ValueError):
        edits = {}
    mine = {k: dict(v) for k, v in edits.items() if k == PROGRAM}
    rels = set(mine) | text_files.pending(project, {PROGRAM})
    return text_files.rebuild(project, rels, mine, _edit, log_cb=log_cb)


class ProgramWords(GameWords):
    """What Translate has to know of these lines (PAD-2402)."""

    def held(self, row, words):
        return pin_text.fit(row["original"], words, row.get("budget") or len(row["original"]))[0]
