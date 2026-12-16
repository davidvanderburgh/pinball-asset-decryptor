"""PAD-2149: the color profile on everything a Spike 3 game draws, and the emulator's color
preview on Spike 3.

Spike 3's 64-bit game program carries the same Radium drawing shaders as Spike 2's; the
corrected ones go into the zeros after its first load segment, in place
(shader_profile.patch64), and a record of what changed lets a rebuild start from the stock
program.  A synthetic program stands in for a card's here (no Stern program goes in the repo).
"""
import os
import struct

import pytest

from pinball_decryptor.core import colour_profile as cp
from pinball_decryptor.plugins.stern import shader_profile as sp
from pinball_decryptor.plugins.stern import stock_scan64 as S64

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHADER = (b"precision mediump float;\nvarying vec2 v;\nuniform sampler2D t;\n"
          b"uniform vec4 colorTransformAdd;\nvoid main()\n{\n"
          b"    vec4 c = texture2D(t, v);\n    gl_FragColor = c + colorTransformAdd * c.a;\n}\n")
SH_AT = 0x800            # the shader's file offset == its address
RELA_AT = 0x700
CODE = 0x10000
DATA = 0x11000


def _adrp(rd, pages):
    return 0x90000000 | ((pages & 3) << 29) | (((pages >> 2) & 0x7FFFF) << 5) | rd


def _add(rd, rn, imm):
    return 0x91000000 | ((imm & 0xFFF) << 10) | (rn << 5) | rd


def _prog(load0_end=0x1000, code=CODE):
    """A tiny AArch64 PIE: LOAD0 (R) holds the shader and .rela.dyn, LOAD1 (RX) an adrp + add
    making the shader's address, LOAD2 (RW) a pointer a RELATIVE relocation fills with it."""
    data = code + 0x1000
    size = data + 0x10
    shstr = b"\x00.text\x00.rela.dyn\x00.shstrtab\x00"
    sh_str_at = size
    shoff = (sh_str_at + len(shstr) + 7) & ~7
    b = bytearray(shoff + 4 * 64)
    b[:4] = b"\x7fELF"
    b[4], b[5], b[6] = 2, 1, 1
    struct.pack_into("<HHI", b, 0x10, 3, 183, 1)
    struct.pack_into("<QQQ", b, 0x18, 0, 0x40, shoff)
    struct.pack_into("<IHHHHHH", b, 0x30, 0, 64, 56, 3, 64, 4, 3)
    for i, (fl, off, fsz) in enumerate(((4, 0, load0_end), (5, code, 0x1000), (6, data, 0x10))):
        struct.pack_into("<IIQQQQQQ", b, 0x40 + 56 * i, 1, fl, off, off, off, fsz, fsz, 0x1000)
    b[SH_AT:SH_AT + len(SHADER)] = SHADER
    struct.pack_into("<QQq", b, RELA_AT, data, S64.R_RELATIVE, SH_AT)
    struct.pack_into("<II", b, code, _adrp(0, (SH_AT >> 12) - (code >> 12)), _add(0, 0, SH_AT & 0xFFF))
    struct.pack_into("<I", b, code + 8, 0xD65F03C0)          # ret
    b[sh_str_at:sh_str_at + len(shstr)] = shstr
    for i, (name, typ, off, sz) in enumerate(((0, 0, 0, 0), (1, 1, code, 0x1000),
                                              (7, 4, RELA_AT, 24), (17, 3, sh_str_at, len(shstr)))):
        struct.pack_into("<IIQQQQIIQQ", b, shoff + 64 * i, name, typ, 0, off, off, sz, 0, 0, 8,
                         24 if typ == 4 else 0)
    return bytes(b)


def _bw():
    return dict(cp.PRESETS)["bw"]


def _load0(raw):
    return struct.unpack_from("<QQ", raw, 0x40 + 0x20)


def _text_at(raw, va):
    return raw[va:raw.index(b"\x00", va)].decode("ascii")


def test_the_corrected_shader_goes_after_the_first_segment_and_both_references_follow():
    raw = _prog()
    out, report = sp.patch64(raw, _bw())
    assert len(out) == len(raw)
    assert [r[3] for r in report] == ["corrected"]
    assert out[SH_AT:SH_AT + len(SHADER)] == SHADER               # the stock text stays put
    a, u = struct.unpack_from("<II", out, CODE)
    pages = ((a >> 29) & 3) | (((a >> 5) & 0x7FFFF) << 2)
    pages -= (1 << 21) if pages & (1 << 20) else 0
    new = ((CODE >> 12) + pages) * 0x1000 + ((u >> 10) & 0xFFF)
    assert 0x1000 <= new < 0x10000                                # in the zeros after LOAD0
    assert "gl_FragColor = pad_cp(" in _text_at(out, new)
    assert struct.unpack_from("<q", out, RELA_AT + 16)[0] == new  # the relocated pointer too
    fsz, msz = _load0(out)
    assert fsz == msz and new + len(_text_at(out, new)) < fsz <= 0x10000
    assert sp.profile_in(out).name == _bw().name
    assert sp.tunable_in(out) is not None                         # the multi-boot menu can tune it


def test_a_rebuild_starts_from_the_stock_program():
    raw = _prog()
    once, _r = sp.patch64(raw, _bw())
    assert sp.unpatch64(once) == raw
    assert sp.patch64(once, _bw())[0] == once                     # the same profile twice: no drift
    rec = dict(cp.PRESETS)["recommended"]
    other, _r = sp.patch64(once, rec)
    assert sp.unpatch64(other) == raw and sp.profile_in(other).name != _bw().name
    assert sp.patch64(once, None) == (raw, [])                    # No change: the stock program
    assert sp.unpatch64(raw) == raw


def test_no_room_leaves_the_program_as_it_is():
    raw = bytearray(_prog())
    raw[0x3000] = 1                                               # the zeros are not all zeros
    out, report = sp.patch64(bytes(raw), _bw())
    assert out == bytes(raw)
    assert [r[3] for r in report] == ["no room in the game program"]
    tight = _prog(code=0x1000 + 0x100, load0_end=0x1000)          # code right after: too small
    out, report = sp.patch64(tight, _bw())
    assert out == tight and report[0][3] == "no room in the game program"


def test_only_a_64_bit_program_is_patched():
    assert sp.is_a64(_prog())
    assert not sp.is_a64(b"\x7fELF\x01\x01\x01" + bytes(64))


def test_spike3_shows_per_file_colour_like_spike2():
    from pinball_decryptor.plugins.stern.manufacturer import SternManufacturer
    m = SternManufacturer()
    for era, want in (("spike1", False), ("spike2", True), ("spike3", True)):
        m._era = era
        assert m.colour_profile_on_display() is want


def test_a_spike3_card_bakes_only_each_clips_own_profile(monkeypatch):
    from pinball_decryptor.plugins.stern import engine
    monkeypatch.setattr(engine, "_is_spike3", lambda d: True)
    monkeypatch.setattr(cp, "active", lambda a: _bw())
    monkeypatch.setattr(cp, "asset_map", lambda a, kind, rels: {"video/b.mp4": _bw()})
    edits = [("a.mp4", None, None), ("b.mp4", None, None)]
    assert engine._colour_baked_videos("x", edits, object()) == {"video/b.mp4"}


def test_spike3_colour_patches_each_program_and_says_so(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_settings
    raw = _prog()
    got = {}

    def fake(card, patch, log=None, key_source=None):
        got["title"] = patch(raw, "t/game", True)
        got["pad"] = patch(raw, "modes/game.pad", False)
        got["other"] = patch(b"not a program", "x", False)
    monkeypatch.setattr(spike3_settings, "_patch_in_place", fake)
    said = []
    report = spike3_settings.colour("card", _bw(), log=lambda m, level="info": said.append(m))
    assert got["title"] == got["pad"] != raw and got["other"] == b"not a program"
    assert [r[3] for r in report] == ["corrected"]
    assert said and "1 of the game's 1 drawing shaders" in said[0]


def test_the_machine_screen_reaches_a_spike3_run():
    from pinball_decryptor.webui import emulate_core
    with open(os.path.join(REPO, "tools", "spike3_emu", "s3launch.sh"), encoding="utf-8") as f:
        assert "--screen-glsl) export PAD_SCREEN_GLSL=" in f.read()
    with open(os.path.join(REPO, "tools", "spike3_emu", "s3run.sh"), encoding="utf-8") as f:
        assert 'RENV+=(PAD_SCREEN_GLSL="$PAD_SCREEN_GLSL")' in f.read()
    cmd = emulate_core.spike3_launch_cmd(r"D:\cards\x.raw", 3, 240, screen_glsl="/mnt/c/s.glsl")
    if cmd is None:
        pytest.skip("no Spike 3 launcher here")
    i = cmd.index("--screen-glsl")
    assert cmd[i + 1] == "/mnt/c/s.glsl"
    assert "--screen-glsl" not in emulate_core.spike3_launch_cmd(r"D:\cards\x.raw", 3, 240)


def test_guided_setup_in_black_and_white_is_still_walked(tmp_path):
    """A black-and-white profile greys the whole screen, the Guided Setup
    highlight too, so the rig's auto-walk could not find its cyan row and the
    run never left Guided Setup. The title plus a screen with no colour at all
    is now enough; a coloured page with no highlight still is not."""
    pytest.importorskip("numpy")
    pytest.importorskip("PIL.Image")
    from PIL import Image
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import test_pad1360_s3_guided_setup_title as G
    P = G.P
    grey = str(tmp_path / "grey.png")
    Image.open(G.frame(tmp_path / "gs.png")).convert("L").convert("RGB").save(grey)
    assert P.highlighted_row(grey) is None
    assert P.is_guided_setup(grey)
    assert not P.is_guided_setup(G.frame(tmp_path / "no_row.png", cyan=False))
