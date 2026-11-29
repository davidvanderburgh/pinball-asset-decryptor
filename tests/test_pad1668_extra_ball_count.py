"""PAD-1668: a mode gives the player an extra ball through the framework's take-an-extra-ball test's count byte
(portchallenge.extra_ball_lines: `site challenge_extra_ball <addr> <movw> <movt>`, the movw/movt pair = the byte).

The newest builds (the Nov 2026 framework: D&D, King Kong, X-Men, Bond 60th) compile the test to the SAME shape as
every other build; their ports lacked the line only because portchallenge.find() dropped everything on a build with
no challenge route. find() now keeps the extra-ball line there."""
import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import portchallenge as PC

PORTS = Path(__file__).resolve().parents[1] / "tools" / "spike2_emu" / "modes" / "sdk" / "ports"
#: the game programs read off the library cards (read-only), when they are on this machine
ELVES = next((d for d in (os.environ.get("PAD_ELVES", ""), r"C:\tmp\PAD-1668\eb\elf", "/mnt/c/tmp/PAD-1668/eb/elf")
              if d and os.path.isdir(d)), None)


def _test(rx=3, ry=2, count=0x00662660):
    """The take-an-extra-ball test as the game compiles it (X-Men Pro 0.98 0x00291bf8: rX r3, rY r2)."""
    lo, hi = count & 0xFFFF, count >> 16
    return [0xE3000000 | (lo >> 12) << 16 | rx << 12 | lo & 0xFFF,          # movw rX, #lo
            0xE3400000 | (hi >> 12) << 16 | rx << 12 | hi & 0xFFF,          # movt rX, #hi
            0xE5D00000 | rx << 16 | ry << 12,                               # ldrb rY, [rX]
            0xE2900000 | ry << 16,                                          # adds r0, rY, #0
            0x13A00001,                                                     # movne r0, #1
            0xE3500000,                                                     # cmp r0, #0
            0x12400001 | ry << 16 | ry << 12,                               # subne rY, rY, #1
            0x15C00000 | rx << 16 | ry << 12,                               # strbne rY, [rX]
            0xE12FFF1E]                                                     # bx lr


PAD = [0xE1A00000] * 4                                                      # nop


def _elf(words, base=0x10000):
    return SimpleNamespace(words=tuple(words), text_va=base)


def _count_byte(line):
    _site, _key, _addr, movw, movt = line.split()
    movw, movt = int(movw, 16), int(movt, 16)
    return ((movt >> 16 & 0xF) << 12 | movt & 0xFFF) << 16 | (movw >> 16 & 0xF) << 12 | movw & 0xFFF


def test_the_old_shape_godzilla_le_116():
    w = PAD + _test(3, 2, 0x007CA5C8) + PAD
    assert PC.extra_ball_lines(_elf(w)) == ["site  challenge_extra_ball 0x00010010 0xe30a35c8 0xe340307c"]


def test_the_newest_builds_shape_xmen_pro_098_and_other_registers():
    lines = PC.extra_ball_lines(_elf(PAD + _test() + PAD, 0x00291BE8))
    assert lines == ["site  challenge_extra_ball 0x00291bf8 0xe3023660 0xe3403066"]
    assert _count_byte(lines[0]) == 0x00662660                              # the count byte, absolute
    other = PC.extra_ball_lines(_elf(PAD + _test(1, 12, 0x00841234) + PAD))
    assert len(other) == 1 and _count_byte(other[0]) == 0x00841234


def test_two_tests_or_a_broken_one_write_nothing():
    assert PC.extra_ball_lines(_elf(PAD + _test() + PAD + _test(1, 2, 0x007CA5C8) + PAD)) == []
    broken = _test()
    broken[6] = 0x12422002                                                  # subne r2, r2, #2: not the test
    assert PC.extra_ball_lines(_elf(PAD + broken + PAD)) == []
    assert PC.extra_ball_lines(_elf(PAD * 4)) == []


def _tiny_elf(words, va=0x10000):
    """A one-segment ARM program: no flag name table, so no challenge route at all."""
    code = struct.pack("<%dI" % len(words), *words)
    hdr = bytearray(0x54)
    hdr[:4] = b"\x7fELF"
    struct.pack_into("<I", hdr, 0x1C, 0x34)
    struct.pack_into("<HH", hdr, 0x2A, 32, 1)
    struct.pack_into("<8I", hdr, 0x34, 1, 0x54, va, va, len(code), len(code), 5, 4)
    return bytes(hdr) + code


def test_find_keeps_the_extra_ball_test_on_a_build_with_no_challenge_route():
    lines, notes = PC.find(_tiny_elf(PAD + _test() + PAD))
    assert lines == ["site  challenge_extra_ball 0x00010010 0xe3023660 0xe3403066"] and notes
    assert PC.find(_tiny_elf(PAD * 4)) == ([], ["no FG_ flag name table"])


NEWEST = ["dungeons_and_dragons_le-1.00", "dungeons_and_dragons_le-1.10", "dungeons_and_dragons_le-1.11",
          "dungeons_and_dragons_pro-1.10", "dungeons_and_dragons_pro-1.11", "james_bond_60th_le-1.11",
          "king_kong_le-0.97", "king_kong_le-1.00", "king_kong_le-1.01", "king_kong_pro-0.97", "king_kong_pro-1.01",
          "uncanny_xmen_le-0.98", "uncanny_xmen_pro-0.98"]


def _site(key):
    return [l for l in (PORTS / ("%s.port" % key)).read_text(encoding="utf-8").splitlines()
            if l.startswith("site  challenge_extra_ball ")]


def test_the_xmen_ports_carry_the_count_byte():
    assert _site("uncanny_xmen_pro-0.98") == ["site  challenge_extra_ball 0x00291bf8 0xe3023660 0xe3403066"]
    assert _site("uncanny_xmen_le-0.98") == ["site  challenge_extra_ball 0x00319eb8 0xe30d3f88 0xe3403065"]
    assert _count_byte(_site("uncanny_xmen_pro-0.98")[0]) == 0x00662660
    assert _site("godzilla_le-1.16") == ["site  challenge_extra_ball 0x002b2cd8 0xe30a35c8 0xe340307c"]   # as it was


def test_every_shipped_port_has_the_extra_ball_test_once():
    missing = [p.stem for p in sorted(PORTS.glob("*.port")) if len(_site(p.stem)) != 1]
    assert missing == []


@pytest.mark.parametrize("key", NEWEST)
def test_the_newest_ports_carry_what_find_reads_off_the_game(key):
    elf = os.path.join(ELVES or "", key + ".0.elf")
    if not ELVES or not os.path.isfile(elf):
        pytest.skip("the game program is not on this machine")
    lines, _notes = PC.find(elf)
    assert [l for l in lines if l.startswith("site  challenge_extra_ball ")] == _site(key)


# ---- the game's own award (`site extra_ball_award`) --------------------------------------------------------------
def _mov(top, r, v):
    return top | (v >> 12) << 16 | r << 12 | v & 0xFFF


HEAD_64 = [0xE92D4070, 0xE1A06000, 0xEBFFFEE7, 0xE3500000, 0x1A00000B, 0xE30A2280, 0xE340205E, 0xE1C240D0,
           0xE1943005, 0x08BD8070, 0xE1A00004, 0xE1A01005, 0xEB05074C, 0xE3560000, 0x11C600F0, 0xE3A00002,
           0xE8BD8070]                                     # X-Men Pro 0.98 0x00291f2c: the points are 64-bit
HEAD_32 = [0xE92D4010, 0xE1A04000, 0xEBFFFEE7, 0xE3500000, 0x1A000009, 0xE3003884, 0xE3403054, 0xE5930000,
           0xE3500000, 0x08BD8010, 0xEBFF171A, 0xE3540000, 0x15840000, 0xE3A00002, 0xE8BD8010]   # Beatles 1.29


def _award(count=0x00662660, head=HEAD_64):
    """bl <player up> ; the count + 1 ; the player's own + 1 ; audit ; lamp ; mov r0, #1 ; pop (as the head pops)."""
    return head + [0xEBFC2E13, _mov(0xE3000000, 3, count & 0xFFFF), _mov(0xE3400000, 3, count >> 16), 0xE3A01001,
                   0xE5D32000, 0xE0822001, 0xE5C32000, 0xE2402001, 0xE3A00049, 0xE0833002, 0xE5D32008, 0xE0822001,
                   0xE5C32008, 0xEB007BDF, 0xEBFFFF82, 0xE3A00001, head[-1]]


def _award_inline_player(count=0x0076C170):
    """Batman 1.13 0x003474d0: the player's number read in place, the count in r2."""
    return HEAD_64 + [0xE3053EA8, _mov(0xE3000000, 2, count & 0xFFFF), 0xE340306E, _mov(0xE3400000, 2, count >> 16),
                      0xE5D33000, 0xE3A01001, 0xE5D2C000, 0xE3A00047, 0xE2433001, 0xE0823003, 0xE08CC001,
                      0xE5C2C000, 0xE5D32008, 0xE0822001, 0xE5C32008, 0xEB001226, 0xEBFFFF80, 0xE3A00001,
                      0xE8BD8070]


def test_the_award_64_bit_head_xmen_pro_098():
    e = _elf(PAD + _test() + PAD + _award() + PAD, 0x00291BE8)
    assert PC.extra_ball_award_lines(e) == ["site  extra_ball_award   0x00291c2c 0xe92d4070 0xe1a06000"]


def test_the_award_32_bit_head_and_the_inline_player():
    beatles = PC.extra_ball_award_lines(_elf(PAD + _award(0x005B5578, HEAD_32) + PAD))
    assert beatles == ["site  extra_ball_award   0x00010010 0xe92d4010 0xe1a04000"]
    batman = PC.extra_ball_award_lines(_elf(PAD + _test(count=0x0076C170) + PAD + _award_inline_player() + PAD))
    assert batman == ["site  extra_ball_award   0x00010044 0xe92d4070 0xe1a06000"]


def test_two_awards_another_count_or_a_broken_one_write_nothing():
    assert PC.extra_ball_award_lines(_elf(PAD + _award() + PAD + _award(0x007CA5C8) + PAD)) == []
    assert PC.extra_ball_award_lines(_elf(PAD + _test(count=0x007CA5C8) + PAD + _award() + PAD)) == []   # not its byte
    broken = _award()
    broken[17 + 12] = 0xE5C32004                            # the player's own count at +4: not the award
    assert PC.extra_ball_award_lines(_elf(PAD + broken + PAD)) == []
    no_pop = _award()
    no_pop[-1] = 0xE12FFF1E
    assert PC.extra_ball_award_lines(_elf(PAD + no_pop + PAD)) == []


def test_find_writes_the_award_after_the_test_on_a_build_with_no_challenge_route():
    lines, notes = PC.find(_tiny_elf(PAD + _test() + PAD + _award() + PAD))
    assert [l.split()[1] for l in lines] == ["challenge_extra_ball", "extra_ball_award"] and notes


def _award_site(key):
    return [l for l in (PORTS / ("%s.port" % key)).read_text(encoding="utf-8").splitlines()
            if l.startswith("site  extra_ball_award ")]


def test_the_award_is_a_generated_line():
    """Read off each build's own program, as the extra-ball test is: never carried, never in a recipe's entries."""
    from pinball_decryptor.plugins.stern import portgen
    assert portgen.generated("site", "extra_ball_award   0x00291f2c 0xe92d4070 0xe1a06000")
    assert portgen.generated("site", "challenge_extra_ball 0x00291bf8 0xe3023660 0xe3403066")


def test_the_ports_carry_the_award():
    assert _award_site("uncanny_xmen_pro-0.98") == ["site  extra_ball_award   0x00291f2c 0xe92d4070 0xe1a06000"]
    assert _award_site("godzilla_le-1.16") == ["site  extra_ball_award   0x002b300c 0xe92d4070 0xe1a06000"]
    assert _award_site("beatles-1.29") == ["site  extra_ball_award   0x001992ec 0xe92d4010 0xe1a04000"]
    for p in sorted(PORTS.glob("*.port")):                  # once, right after the test it pairs with
        lines = p.read_text(encoding="utf-8").splitlines()
        at = [i for i, l in enumerate(lines) if l.startswith("site  extra_ball_award ")]
        assert len(at) == 1 and lines[at[0] - 1].startswith("site  challenge_extra_ball "), p.stem


@pytest.mark.parametrize("key", sorted(p.stem for p in PORTS.glob("*.port")))
def test_every_port_carries_the_extra_ball_lines_find_reads_off_the_game(key):
    elf = os.path.join(ELVES or "", key + ".0.elf")
    if not ELVES or not os.path.isfile(elf):
        pytest.skip("the game program is not on this machine")
    lines, _notes = PC.find(elf)
    assert [l for l in lines if l.split()[1] in ("challenge_extra_ball", "extra_ball_award")] \
        == _site(key) + _award_site(key)
