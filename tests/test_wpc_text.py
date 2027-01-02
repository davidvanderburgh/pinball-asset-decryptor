"""PAD-2159: the Text tab on Chicago Gaming's WPC remakes (plugins/cgc/wpc_text.py)."""
import os
import struct

from pinball_decryptor.core import text_manifest
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.cgc import wpc_text as W

N = 0x20000                     # 128 KB: pages 0-3 paged, the last 32 KB fixed


def _put(raw, at, data):
    raw[at:at + len(data)] = data


def _rom():
    raw = bytearray(N)
    # a paged string (page 1) with a same-page pointer
    _put(raw, 0x40ff, b"\0INSERT COINS\0")
    _put(raw, 0x4010, struct.pack(">H", 0x4100))
    # a fixed-area string with the game's codes, pointed at from the fixed area
    _put(raw, N - 0x8000 + 0x1ff, b"\0AWARD %b CREDIT%q1b\\S\0")
    _put(raw, N - 0x8000 + 0x20, struct.pack(">H", 0x8200))
    # a string nothing points at, and one that is code
    _put(raw, 0x300, b"\0NOT REFERENCED\0")
    _put(raw, 0x4400, b"\0ab_c\0")
    _put(raw, 0x4020, struct.pack(">H", 0x4401))
    s_at = N - 0x8000 + 0x7FEE
    raw[s_at + 1] = 0x06                    # the version byte
    raw[s_at] = 0
    W.balance(raw)
    assert W.is_wpc_rom(bytes(raw))
    return bytes(raw)


def _project(tmp_path):
    p = tmp_path / "proj"
    (p / "mbdata" / "rom").mkdir(parents=True)
    (p / "mbdata" / "rom" / "mb_106b.bin").write_bytes(_rom())
    (p / "mbdata" / "rom" / "xxMB_G11.rom").write_bytes(_rom())
    (p / "emumm").write_bytes(b"\x7fELF...\0./mbdata/rom/\0mb_106b.bin\0")
    generate_checksums(str(p))
    return str(p)


def test_only_the_rom_the_game_runs_and_its_referenced_lines(tmp_path):
    p = _project(tmp_path)
    assert W.find_roms(p) == ["mbdata/rom/mb_106b.bin"]
    assert W.extract_text(p) == 2
    rows = {r["original"]: r for r in text_manifest.load(p)}
    assert set(rows) == {"INSERT COINS", "AWARD %b CREDIT%q1b\\S"}
    assert all(r["fixed"] and r["budget"] == len(o) for o, r in rows.items())


def test_fit_keeps_codes_capitals_and_length():
    assert W.fit("INSERT COINS", "pad coins") == ("PAD COINS\0\0\0", None)
    assert W.fit("AWARD %b CREDIT", "GIVE %B FREE") == ("GIVE %b FREE\0\0\0",
                                                        None)
    assert W.fit("AWARD %b CREDIT", "GIVE FREE")[0] is None
    assert W.fit("INSERT COINS", "INSERT MORE COINS")[0] is None
    assert W.fit("INSERT COINS", "COINS {}")[0] is None


def test_balance_keeps_the_sum_and_the_version():
    raw = bytearray(_rom())
    raw[0x4100:0x410c] = b"ZZZZZZZZZZZZ"
    assert not W.is_wpc_rom(bytes(raw))
    assert W.balance(raw)
    assert W.is_wpc_rom(bytes(raw))
    assert raw[N - 0x8000 + 0x7FEF] == 0x06


def test_write_edits_in_place_then_takes_them_back(tmp_path):
    p = _project(tmp_path)
    W.extract_text(p)
    rom = os.path.join(p, "mbdata", "rom", "mb_106b.bin")
    stock = open(rom, "rb").read()
    rows = text_manifest.load(p)
    for r in rows:
        r["replacement"] = {"INSERT COINS": "pad coins",
                            "AWARD %b CREDIT%q1b\\S": "NO CODES"}.get(
                                r["original"], "")
    text_manifest.save(p, rows)
    logs = []
    assert W.apply_text_edits(p, lambda m, *a: logs.append(m)) == 1
    raw = open(rom, "rb").read()
    assert len(raw) == len(stock) and W.is_wpc_rom(raw)
    assert raw[0x4100:0x410d] == b"PAD COINS\0\0\0\0"
    assert any("keep the game's codes" in m for m in logs)
    # a scan after the Write still offers the shipped line
    assert {r["original"] for r in text_manifest.load(p)} >= {"INSERT COINS"}
    W.extract_text(p)
    assert "INSERT COINS" in {r["original"] for r in text_manifest.load(p)}
    for r in rows:
        r["replacement"] = ""
    text_manifest.save(p, rows)
    W.apply_text_edits(p)
    assert open(rom, "rb").read() == stock
