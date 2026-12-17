"""PAD-2159: Cactus Canyon's text, in its ARM program, edited in place."""
import os
import struct

from pinball_decryptor.core import text_manifest
from pinball_decryptor.plugins.cgc import pin_text as P
from pinball_decryptor.plugins.cgc import wpc_text as W

RO_OFF, RO_ADDR, DATA_OFF, DATA_ADDR = 0x100, 0x8100, 0x300, 0x10300
LINES = {0x04: b"INSERT COINS", 0x14: b"SLAM TILT", 0x20: b"credits %d",
         0x2c: b"CREDITS %d", 0x38: b"NOT POINTED"}
POINTED = (0x04, 0x14, 0x19, 0x20, 0x2c)        # 0x19: TILT, folded in


def _elf():
    raw = bytearray(0x600)
    raw[:6] = b"\x7fELF\x01\x01"
    struct.pack_into("<H", raw, 18, 40)                      # EM_ARM
    rodata = bytearray(0x48)
    for at, s in LINES.items():
        rodata[at:at + len(s)] = s
    raw[RO_OFF:RO_OFF + len(rodata)] = rodata
    for i, at in enumerate(POINTED):
        struct.pack_into("<I", raw, DATA_OFF + 4 * i, RO_ADDR + at)
    names = b"\0.rodata\0.data\0.shstrtab\0"
    raw[0x400:0x400 + len(names)] = names
    shdrs = [(0, 0, 0, 0, 0, 0),
             (1, 1, 2, RO_ADDR, RO_OFF, len(rodata)),
             (9, 1, 3, DATA_ADDR, DATA_OFF, 0x20),
             (15, 3, 0, 0, 0x400, len(names))]
    for i, h in enumerate(shdrs):
        struct.pack_into("<IIIIII", raw, 0x500 + 40 * i, *h)
    struct.pack_into("<I", raw, 0x20, 0x500)
    struct.pack_into("<HHH", raw, 0x2e, 40, len(shdrs), 3)
    return bytes(raw)


def test_only_pointed_at_capital_lines_with_their_padding():
    rows = {r["original"]: r["budget"] for r in P.scan(_elf())}
    # a folded tail, lowercase and an unreferenced line are left out
    assert rows == {"INSERT COINS": 15, "CREDITS %d": 11}
    assert P.fit("CREDITS %d", "free", 11) == (
        None, "has to keep the game's codes (%d) as they are")
    assert P.fit("INSERT COINS", "pad coins 21590", 15)[0] is not None
    assert P.fit("INSERT COINS", "pad coins 215900", 15)[0] is None


def test_write_edits_the_program_in_place_then_takes_them_back(tmp_path):
    p = str(tmp_path / "proj")
    os.makedirs(p)
    pin = os.path.join(p, "pin")
    with open(pin, "wb") as f:
        f.write(_elf())
    assert W.extract_text(p) == 2
    rows = text_manifest.load(p)
    for r in rows:
        r["replacement"] = {"INSERT COINS": "pad coins 2159",
                            "CREDITS %d": "FREE"}.get(r["original"], "")
    text_manifest.save(p, rows)
    logs = []
    assert W.apply_text_edits(p, lambda m, *a: logs.append(m)) == 1
    raw = open(pin, "rb").read()
    at = RO_OFF + 0x04
    assert raw[at:at + 16] == b"PAD COINS 2159\0\0"
    assert raw[RO_OFF + 0x14:RO_OFF + 0x1d] == b"SLAM TILT"
    assert any("keep the game's codes" in m for m in logs)
    W.extract_text(p)                      # offers the shipped lines again
    assert "INSERT COINS" in {r["original"] for r in text_manifest.load(p)}
    for r in rows:
        r["replacement"] = ""
    text_manifest.save(p, rows)
    W.apply_text_edits(p)
    assert open(pin, "rb").read() == _elf()
