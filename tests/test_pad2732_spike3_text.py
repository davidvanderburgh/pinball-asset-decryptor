"""PAD-2732: the lines a Spike 3 game program draws itself (a Fallout song's title over its Radio intro) are on the
Text tab and are written into every copy of the 64-bit program: shorter ones where they are, longer ones in the
zeros after the program's third load segment, with every reference to them moved."""
import json
import os
import struct

import pytest

from pinball_decryptor.core import text_manifest
from pinball_decryptor.plugins.stern import engine
from pinball_decryptor.plugins.stern import progtext as PT
from pinball_decryptor.plugins.stern import progtext64 as P64
from pinball_decryptor.plugins.stern import spike3_settings

RET = 0xD65F03C0
TEXT, RO, REL, DATA = 0x1000, 0x2000, 0x3000, 0x8000     # file offset == address, but for DATA (+0x10000)
DATA_VA = DATA + 0x10000


class _Game:
    """A 64-bit program of four load segments; the third one's end to DATA is zeros."""

    def __init__(self, room=True):
        self.code, self.ro, self.ptrs, self.room = [], bytearray(), [], room

    def string(self, s):
        va = RO + len(self.ro)
        self.ro += s.encode() + b"\0"
        self.ro += b"\0" * (-len(self.ro) % 8)
        return va

    def loads(self, target, *after):
        """adrp x0 / add x0 for *target*, then *after*."""
        at = TEXT + 4 * len(self.code)
        pages = ((target & ~0xFFF) - (at & ~0xFFF)) >> 12
        self.code += [0x90000000 | ((pages & 3) << 29) | (((pages >> 2) & 0x7FFFF) << 5),
                      0x91000000 | ((target & 0xFFF) << 10), *after, RET]

    def pointer(self, target):
        self.ptrs.append(target)
        return DATA_VA + 8 * (len(self.ptrs) - 1)

    def build(self):
        b = bytearray(0xA000)
        code = b"".join(struct.pack("<I", w) for w in self.code)
        b[TEXT:TEXT + len(code)] = code
        b[RO:RO + len(self.ro)] = self.ro
        rela = b"".join(struct.pack("<QQq", DATA_VA + 8 * k, 1027, t) for k, t in enumerate(self.ptrs))
        b[REL:REL + len(rela)] = rela
        for k, t in enumerate(self.ptrs):
            struct.pack_into("<Q", b, DATA + 8 * k, t)
        names = b"\0.text\0.rodata\0.rela.dyn\0.data\0.shstrtab\0"
        noff = len(b)
        b += names + b"\0" * (-len(names) % 8)
        sh_off = len(b)

        def sh(name, typ, flags, va, off, size):
            return struct.pack("<IIQQQQIIQQ", names.index(name) if name else 0, typ, flags, va, off, size, 0, 0, 8, 0)
        b += sh(b"", 0, 0, 0, 0, 0)
        b += sh(b".text", 1, 6, TEXT, TEXT, len(code))
        b += sh(b".rodata", 1, 2, RO, RO, len(self.ro))
        b += sh(b".rela.dyn", 4, 2, REL, REL, len(rela))
        b += sh(b".data", 1, 3, DATA_VA, DATA, 0x1000)
        b += sh(b".shstrtab", 3, 0, 0, noff, len(names))
        third = REL + 0x100 if self.room else DATA
        segs = [(0, 0, TEXT), (TEXT, TEXT, 0x1000), (RO, RO, third - RO), (DATA, DATA_VA, 0x1000)]
        b[:64] = b"\x7fELF\x02\x01\x01" + b"\0" * 9 + struct.pack(
            "<HHIQQQIHHHHHH", 3, 183, 1, 0, 64, sh_off, 0, 64, 56, len(segs), 64, 6, 5)
        for k, (off, va, n) in enumerate(segs):
            b[64 + 56 * k:120 + 56 * k] = struct.pack("<IIQQQQQQ", 1, 4, off, va, va, n, n, 0x1000)
        return bytes(b)


def _fallout(room=True):
    g = _Game(room)
    iron, fever = g.string("BIG IRON"), g.string("URANIUM FEVER")
    vs, unused = g.string("SHERIFF VS MAXIMUS"), g.string("NOBODY SHOWS THIS")
    counted = g.string("COUNTED LINE")
    g.loads(iron)
    g.pointer(iron)
    g.pointer(fever)
    g.loads(vs)
    g.pointer(vs + len("SHERIFF VS "))
    g.loads(counted, 0xD2800001 | (len("COUNTED LINE") << 5))        # mov x1, #12
    assert unused
    return g.build()


def _shown(raw):
    """The text at every reference of the program: what the game would draw."""
    out = []
    va2off = P64.seg_funcs(raw)[1]
    held, _at, rels = P64._relatives(raw)[:3]
    for va in held:
        o = va2off(va)
        out.append(raw[o:raw.index(b"\0", o)].decode())
    for k in range(TEXT, RO, 4):
        w, x = struct.unpack_from("<II", raw, k)
        if w & 0x9F000000 == 0x90000000:
            imm = ((w >> 29) & 3) | (((w >> 5) & 0x7FFFF) << 2)
            o = va2off((k & ~0xFFF) + (imm << 12) + ((x >> 10) & 0xFFF))
            out.append(raw[o:raw.index(b"\0", o)].decode())
    return sorted(out)


def _rows(raw):
    return {r["text"]: r for r in PT.enumerate_program_strings(raw)}


def test_the_lines_the_program_draws_are_listed():
    rows = _rows(_fallout())
    assert {"BIG IRON", "URANIUM FEVER", "SHERIFF VS MAXIMUS"} <= set(rows)
    assert "NOBODY SHOWS THIS" not in rows
    assert rows["BIG IRON"]["growable"] and rows["URANIUM FEVER"]["growable"]
    assert not rows["COUNTED LINE"]["growable"]       # its length is in the code


def test_a_shorter_title_goes_where_the_old_one_was():
    raw = _fallout()
    new, n = P64.patch(raw, {"BIG IRON": "PAD"})
    assert n == 1 and len(new) == len(raw)
    assert _shown(new).count("PAD") == 2 and "BIG IRON" not in _shown(new)
    assert P64._loads(new) == P64._loads(raw)


def test_a_longer_title_moves_and_every_reference_follows():
    raw, title = _fallout(), "BIG IRON BY MARTY ROBBINS"
    new, n = P64.patch(raw, {"BIG IRON": title})
    assert n == 1 and len(new) == len(raw)
    assert _shown(new).count(title) == 2 and "BIG IRON" not in _shown(new)
    assert "URANIUM FEVER" in _shown(new)
    # the segment now reaches over the new text, and stays short of the next one
    before, after = P64._loads(raw)[2], P64._loads(new)[2]
    assert after[3] == after[4] > before[3] and after[1] + after[3] < DATA
    assert title in _rows(new)


def test_a_line_whose_length_is_in_the_code_keeps_its_place():
    raw, said = _fallout(), []
    new, n = P64.patch(raw, {"COUNTED LINE": "COUNTED LINE AND MORE"}, lambda m, k="": said.append((k, m)))
    assert n == 0 and new == raw
    assert any("COUNTED LINE" in m for _k, m in said)


def test_a_name_at_the_end_of_a_longer_line():
    raw = _fallout()
    new, n = P64.patch(raw, {"SHERIFF VS MAXIMUS": "SHERIFF AGAINST LUCY MACLEAN", "MAXIMUS": "LUCY MACLEAN"})
    assert n == 2
    assert {"SHERIFF AGAINST LUCY MACLEAN", "LUCY MACLEAN"} <= set(_shown(new))
    # renaming only the long line leaves the short name as it was
    new, n = P64.patch(raw, {"SHERIFF VS MAXIMUS": "NOBODY"})
    assert n == 1 and {"NOBODY", "MAXIMUS"} <= set(_shown(new))


def test_no_room_and_the_option_off_keep_lines_to_their_length():
    for raw, kw in ((_fallout(room=False), {}), (_fallout(), {"longer": False, "why": "it is off"})):
        said = []
        new, n = P64.patch(raw, {"BIG IRON": "BIG IRON BY MARTY ROBBINS", "URANIUM FEVER": "FEVER"},
                           lambda m, k="": said.append(m), **kw)
        assert n == 1 and "FEVER" in _shown(new) and "BIG IRON" in _shown(new)
        assert any("BIG IRON" in m for m in said)


def test_every_copy_of_the_program_gets_the_lines(monkeypatch):
    raw, got = _fallout(), []

    def fake(card, patch, log=None, key_source=None):
        got.extend(patch(raw, rel, k == 0) for k, rel in enumerate(("fallout_le/game", "fallout_le/game.pad")))
    monkeypatch.setattr(spike3_settings, "_patch_in_place", fake)
    said = []
    assert spike3_settings.text("card", {"BIG IRON": "PAD IRON"}, log=lambda m, k="": said.append(m)) == 1
    assert len(got) == 2 and all(_shown(g).count("PAD IRON") == 2 for g in got)
    assert sum("PAD IRON" in m for m in said) == 1


def _project(tmp_path, rows):
    text_manifest.save(str(tmp_path), rows)
    return str(tmp_path)


def _row(path, original, replacement="", **kw):
    return dict({"path": path, "scene": "", "original": original, "replacement": replacement,
                 "budget": len(original)}, **kw)


def test_only_the_programs_edited_lines_go_to_the_program(tmp_path):
    p = _project(tmp_path, [_row("/fallout_le/assets/x.radium", "SCENE", "SCENA"),
                            _row("/fallout_le/game", "BIG IRON", "PAD IRON", grow=True),
                            _row("/fallout_le/game", "URANIUM FEVER", grow=True)])
    assert engine.spike3_program_edits(p) == {"BIG IRON": "PAD IRON"}


def test_a_project_from_before_gets_the_rows_once(tmp_path, monkeypatch):
    scenes = [_row("/fallout_le/assets/x.radium", "SCENE")]
    p = _project(tmp_path, scenes)
    monkeypatch.setattr(engine, "_spike3_project", lambda d: False)
    assert not engine.program_text_needs_refresh(p, scenes)          # another maker's era: nothing to add
    monkeypatch.setattr(engine, "_spike3_project", lambda d: True)
    assert engine.program_text_needs_refresh(p, scenes)
    with open(os.path.join(p, text_manifest.RELDIR, engine._PROGRAM_MODES_FILE), "w", encoding="utf-8") as f:
        json.dump({"era": "spike3"}, f)
    assert not engine.program_text_needs_refresh(p, scenes + [_row("/fallout_le/game", "BIG IRON", grow=True)])


@pytest.mark.parametrize("raw", [b"", b"\x7fELF\x01\x01" + b"\0" * 80, b"\x7fELF\x02\x01" + b"\0" * 80])
def test_anything_else_has_no_rows(raw):
    assert not PT.enumerate_program_strings(raw)
