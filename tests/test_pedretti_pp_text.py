"""PAD-2159: TOTAN Remake's text, in its aarch64 program, edited in place."""
import os
import struct

from pinball_decryptor.core import text_manifest
from pinball_decryptor.plugins.pedretti import pp_text as P

TEXT_OFF, TEXT_ADDR = 0x80, 0x1000
RO_OFF, RO_ADDR = 0x100, 0x8100
RELA_OFF = 0x200
LINES = {0x04: b"INSERT COINS", 0x14: b"SLAM TILT", 0x20: b"credits %d",
         0x2c: b"CREDITS %d", 0x38: b"GAME OVER", 0x48: b"NOT POINTED"}


def _adrp(rd, pc, target):
    imm = (target >> 12) - (pc >> 12)
    return 0x90000000 | (imm & 3) << 29 | ((imm >> 2) & 0x7FFFF) << 5 | rd


def _add(rd, rn, imm):
    return 0x91000000 | (imm & 0xFFF) << 10 | rn << 5 | rd


def _ldr_x(rt, rn, imm):
    return 0xF9400000 | (imm // 8) << 10 | rn << 5 | rt


def _elf():
    raw = bytearray(0x600)
    raw[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", raw, 18, 183)                     # EM_AARCH64
    rodata = bytearray(0x58)
    for at, s in LINES.items():
        rodata[at:at + len(s)] = s
    raw[RO_OFF:RO_OFF + len(rodata)] = rodata
    a = RO_ADDR
    code = []

    def ref(rd, at, load=False):
        pc = TEXT_ADDR + 4 * len(code)
        code.append(_adrp(rd, pc, a + at))
        code.append(_ldr_x(0, rd, (a + at) & 0xFFF) if load
                    else _add(rd, rd, (a + at) & 0xFFF))
    ref(0, 0x04)                         # INSERT COINS
    ref(1, 0x19)                         # TILT, folded into SLAM TILT
    ref(2, 0x38)
    ref(3, 0x38, load=True)              # an inlined copy of GAME OVER
    ref(4, 0x20)                         # lowercase
    for i, w in enumerate(code):
        struct.pack_into("<I", raw, TEXT_OFF + 4 * i, w)
    # the pointer table entries the loader writes (PIE)
    for i, at in enumerate((0x14, 0x2c)):
        struct.pack_into("<QQq", raw, RELA_OFF + 24 * i, 0x9000 + 8 * i,
                         1027, a + at)
    names = b"\0.text\0.rodata\0.rela.dyn\0.shstrtab\0"
    raw[0x280:0x280 + len(names)] = names
    shdrs = [(0, 0, 0, 0, 0, 0),
             (1, 1, 6, TEXT_ADDR, TEXT_OFF, 4 * len(code)),
             (7, 1, 2, RO_ADDR, RO_OFF, len(rodata)),
             (15, 4, 2, 0x200, RELA_OFF, 48),
             (25, 3, 0, 0, 0x280, len(names))]
    shoff = 0x300
    for i, h in enumerate(shdrs):
        struct.pack_into("<IIQQQQ", raw, shoff + 64 * i, *h)
    struct.pack_into("<Q", raw, 0x28, shoff)
    struct.pack_into("<HHH", raw, 0x3a, 64, len(shdrs), 4)
    return bytes(raw)


def test_only_referenced_capital_lines_with_their_padding():
    assert P.is_program(_elf())
    rows = {r["original"]: r["budget"] for r in P.scan(_elf())}
    # a folded tail, lowercase, an inlined copy and an unreferenced line are
    # left out
    assert rows == {"INSERT COINS": 15, "CREDITS %d": 11}


def test_write_edits_the_program_in_place_then_takes_them_back(tmp_path):
    p = str(tmp_path / "proj")
    os.makedirs(os.path.join(p, "update"))
    pp = os.path.join(p, "update", "pp")
    with open(pp, "wb") as f:
        f.write(_elf())
    assert P.extract_text(p) == 2
    rows = text_manifest.load(p)
    assert {r["path"] for r in rows} == {"update/pp"}
    for r in rows:
        r["replacement"] = {"INSERT COINS": "pad coins 2159",
                            "CREDITS %d": "FREE"}.get(r["original"], "")
    text_manifest.save(p, rows)
    logs = []
    assert P.apply_text_edits(p, lambda m, *a: logs.append(m)) == 1
    raw = open(pp, "rb").read()
    at = RO_OFF + 0x04
    assert raw[at:at + 16] == b"PAD COINS 2159\0\0"
    assert len(raw) == len(_elf())
    assert any("keep the game's codes" in m for m in logs)
    assert P.ensure_manifest(p)
    P.extract_text(p)                      # offers the shipped lines again
    assert "INSERT COINS" in {r["original"] for r in text_manifest.load(p)}
    for r in rows:
        r["replacement"] = ""
    text_manifest.save(p, rows)
    P.apply_text_edits(p)
    assert open(pp, "rb").read() == _elf()


def test_totan_offers_the_text_tab_and_never_grows():
    from pinball_decryptor.plugins.pedretti.manufacturer import (
        PedrettiManufacturer)
    m = PedrettiManufacturer()
    assert m.capabilities.replace_text
    assert m.text_can_grow is False
    assert "Funhouse 2.0 has no text" in m.text_empty_hint
