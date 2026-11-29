"""Where a Pinball Brothers game program keeps its score, when the program is stripped (PAD-1677, epic PAD-1654).

The video mode runtime pays a finished play into the player's score through the game's own FreeWPC call,
``score_long_unmultiplied`` (``tools/padvm/padvm_pbio.c``), and reads ``in_game``, ``player_up`` and ``scores``. Alien
4.1.1 keeps its symbol table; 4.1.2 and 4.0 (and other builds) are stripped. So PAD keeps SIGNATURES, made once
from the build with symbols (:func:`make`, a developer's step, needs capstone): for each of the four, the bytes of
small functions of the game's own that hold or use it, every address and branch in them masked. :func:`find` looks
for them in another build's code - each must match exactly once, and every function that uses a variable must agree
on where it is - and gives the addresses, which the mode's ``.vmcfg`` carries (``scoreat``) for that program (its
size) only. Nothing of the maker's program is kept: only these masked patterns.
"""

from __future__ import annotations

import json
import os
import re
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
SIGS = os.path.join(HERE, "score_sigs.json")
NAMES = ("score_long_unmultiplied", "in_game", "player_up", "scores")


# ---------------------------------------------------------------------------------------------- the ELF, by hand
def _sections(blob):
    """{name: (addr, offset, size)} of a little-endian ELF64."""
    if blob[:4] != b"\x7fELF" or blob[4] != 2:
        raise ValueError("not a 64-bit ELF program")
    shoff, = struct.unpack_from("<Q", blob, 0x28)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", blob, 0x3A)
    hdr = [struct.unpack_from("<IIQQQQIIQQ", blob, shoff + i * shentsize) for i in range(shnum)]
    stro = hdr[shstrndx][4]
    out = {}
    for h in hdr:
        end = blob.index(b"\0", stro + h[0])
        out[blob[stro + h[0]:end].decode("ascii", "replace")] = (h[3], h[4], h[5])
    return out


def _text(blob):
    addr, off, size = _sections(blob)[".text"]
    return addr, blob[off:off + size]


# ---------------------------------------------------------------------------------------------- making them (once)
def _masked(code, start, lo, hi):
    """(pattern bytes with None for masked, [(insn offset, insn end, operand offset, operand value)]) of a function:
    every rel branch, and every immediate or displacement that falls in [lo, hi) (an address in the program)."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    pat, refs = [], []
    for i in md.disasm(code, start):
        b = list(i.bytes)
        o = i.address - start
        for off, size in ((i.disp_offset, i.disp_size), (i.imm_offset, i.imm_size)):
            if not off or size != 4:
                continue
            v = struct.unpack_from("<i", i.bytes, off)[0]
            rip = off == i.disp_offset and "rip" in i.op_str
            target = i.address + i.size + v if rip else v & 0xFFFFFFFF
            branch = i.group(capstone.CS_GRP_JUMP) or i.group(capstone.CS_GRP_CALL)
            if branch or rip or lo <= target < hi:
                for k in range(size):
                    b[off + k] = None
                refs.append((o, i.size, off, target, "rip" if rip else "abs"))
        pat += b
    return pat, refs


def make(ref_path, max_size=160, per_name=4):
    """Signatures from a build that keeps its symbols (pyelftools + capstone). Returns the json-able dict."""
    from elftools.elf.elffile import ELFFile
    blob = open(ref_path, "rb").read()
    with open(ref_path, "rb") as f:
        e = ELFFile(f)
        syms = list(e.get_section_by_name(".symtab").iter_symbols())
    by = {s.name: s for s in syms}
    taddr, text = _text(blob)
    secs = _sections(blob)
    lo = min(a for a, _o, _s in secs.values() if a)
    hi = max(a + s for a, _o, s in secs.values() if a)
    funcs = sorted((s["st_value"], s["st_size"], s.name) for s in syms
                   if s["st_info"]["type"] == "STT_FUNC" and 0 < s["st_size"] <= max_size and s["st_value"] >= taddr)
    out = {"from_size": len(blob), "bps": by["scores"]["st_size"] // 4, "names": {}}
    fn = by["score_long_unmultiplied"]
    a = fn["st_value"]
    pat, _ = _masked(text[a - taddr:a - taddr + fn["st_size"]], a, lo, hi)
    out["names"]["score_long_unmultiplied"] = [{"pat": _hex(pat), "at": None}, {"pat": INLINED, "at": None}]
    for name in NAMES[1:]:
        want = by[name]["st_value"]
        got = []
        for sname, (sa, _so, ss) in secs.items():          # FreeWPC's own small sections keep their layout
            if sname in ("permanent", "local", "direct", "nvram") and sa <= want < sa + ss:
                got.append({"section": sname, "size": ss, "off": want - sa})
        for fa, fs, fname in funcs:
            pat, refs = _masked(text[fa - taddr:fa - taddr + fs], fa, lo, hi)
            for io, isz, off, target, kind in refs:
                if target == want:
                    got.append({"pat": _hex(pat), "at": [io, isz, off, kind], "fn": fname})
                    break
            if len(got) >= per_name * 3:
                break
        out["names"][name] = got
    return out


#: score_long_unmultiplied as a later compiler built it (Alien 4.1.2 and 4.0, read off their code): score_copy and
#: the multiplier inlined, then a tail jump into score_award - ``mov eax,[rdi]; mov byte [last_multiplier],1;
#: mov [last_score],eax; movzx eax,byte [rdi+4]; mov [last_score+4],al; jmp score_award``
INLINED = "8b 07 c6 05 ?? ?? ?? ?? 01 89 05 ?? ?? ?? ?? 0f b6 47 04 88 05 ?? ?? ?? ?? e9 ?? ?? ?? ??"


def _hex(pat):
    return " ".join("??" if b is None else "%02x" % b for b in pat)


# ---------------------------------------------------------------------------------------------- finding them
def _regex(hexpat):
    return re.compile(b"".join(b"." if t == "??" else re.escape(bytes([int(t, 16)])) for t in hexpat.split()),
                      re.DOTALL)


def find(blob, sigs=None):
    """{name: address, "bps": n} for a game program's bytes, or None when any of the four is not found for sure."""
    if sigs is None:
        with open(SIGS, encoding="utf-8") as f:
            sigs = json.load(f)
    try:
        taddr, text = _text(blob)
        secs = _sections(blob)
    except (ValueError, KeyError, struct.error):
        return None
    out = {}
    for name in NAMES:
        seen = set()
        for s in sigs["names"].get(name, []):
            if "section" in s:
                sec = secs.get(s["section"])
                if sec and sec[2] == s["size"]:
                    seen.add(sec[0] + s["off"])
                continue
            hits = [m.start() for m in _regex(s["pat"]).finditer(text)]
            if len(hits) != 1:
                continue                                  # not this build's, or not only one: no word from it
            h = hits[0]
            if s["at"] is None:
                seen.add(taddr + h)
                continue
            io, isz, off, kind = s["at"]
            v = struct.unpack_from("<i", text, h + io + off)[0]
            seen.add(taddr + h + io + isz + v if kind == "rip" else v & 0xFFFFFFFF)
        if len(seen) != 1:
            return None                                   # none, or functions that disagree: no score
        out[name] = seen.pop()
    out["bps"] = sigs["bps"]
    return out


def cfg_line(blob, sigs=None):
    """The ``.vmcfg`` line for this program: ``scoreat <call> <in_game> <player_up> <scores> <bps> <size> <fnv64>``, or ""."""
    a = find(blob, sigs)
    if not a:
        return ""
    return "scoreat %d %d %d %d %d %d %016x" % (a["score_long_unmultiplied"], a["in_game"], a["player_up"],
                                                a["scores"], a["bps"], len(blob), fnv64(blob))


def fnv64(blob):
    """FNV-1a 64 of the whole program: the door checks it before it trusts a ``scoreat`` line."""
    h = 14695981039346656037
    for b in blob:
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h
