"""PAD-2826: what starts a Spike 2 game's own modes (the C++ rule titles, 32-bit ARM).

Their Modes tab said the app did not find what starts most modes, on King Kong, Jurassic Park, Rush and Star Wars every
one. The tables the app ships are checked here, and read again from the programs where PAD_S2_PROGRAMS names a folder
holding ``<game>-<version with _>.elf`` files.
"""
import glob
import os
import re
import struct

import pytest

from pinball_decryptor.plugins.stern import shipped_reads, spike2_starts as X, stock_modes as M
from pinball_decryptor.webui import modes_how as MH

#: game -> (modes, modes the table names a start for)
WANT = {"avengers_infinity_le": (24, 19), "avengers_infinity_pro": (24, 24), "deadpool_le": (26, 12),
        "deadpool_pro": (26, 10), "dungeons_and_dragons_le": (40, 15), "dungeons_and_dragons_pro": (39, 12),
        "foo_fighters_le": (21, 10), "foo_fighters_pro": (21, 10), "godzilla_pro": (26, 23),
        "iron_maiden_le": (15, 9), "iron_maiden_pro": (15, 9), "jaws_le": (37, 22), "jaws_pro": (37, 22),
        "john_wick_le": (26, 21), "john_wick_pro": (27, 26), "jurassic_park_le": (24, 18),
        "jurassic_park_pro": (24, 18), "king_kong_le": (32, 19), "king_kong_pro": (32, 22), "led_zeppelin_le": (26, 14),
        "led_zeppelin_pro": (23, 11), "mando_le": (28, 14), "mando_pro": (28, 16), "munsters_le": (16, 13),
        "munsters_pro": (16, 13), "rush_le": (17, 6), "rush_pro": (17, 6), "star_wars_le": (37, 9),
        "star_wars_pro": (37, 10), "sword_of_rage_le": (18, 13), "sword_of_rage_pro": (17, 10), "turtles_le": (31, 29),
        "turtles_pro": (31, 28), "venom_le": (61, 24), "venom_pro": (61, 23)}
TABLES = {e["game"]: e["table"] for e in shipped_reads.builds().values() if e.get("game") in WANT}


def _check(game, text):
    modes = set(re.findall(r"^mode (\d+) ", text, re.M))
    started = set(re.findall(r"^start (\d+) start:", text, re.M))
    assert (len(modes), len(started)) == WANT[game] and started <= modes


@pytest.mark.parametrize("game", sorted(WANT))
def test_the_shipped_table_names_what_starts_its_modes(game):
    _check(game, TABLES[game])


@pytest.mark.parametrize("game", sorted(WANT))
def test_both_readings_of_a_start_agree(game):
    """A start the older reading names too (``getter(number)``, then the call) is the same mode's in both."""
    text = TABLES[game]
    new = {}
    for mid, vas in re.findall(r"^start (\d+) start: v\[\d+\] of this mode called at (\S+),", text, re.M):
        for va in vas.split(","):
            new.setdefault(int(va, 16), set()).add(mid)
    for mid, vas in re.findall(r"^start (\d+) start: the mode getter\(\d+\) at (\S+) then", text, re.M):
        for va in vas.split(","):
            # the call is a few instructions past the getter's
            for at in range(int(va, 16) + 4, int(va, 16) + 24, 4):
                assert mid in new.get(at, {mid})


def test_the_page_says_it_in_words():
    b = M.parse(TABLES["king_kong_le"])
    b = b[0] if isinstance(b, list) else b
    got = [w for m in b.modes.values() for w in MH.start_words(b, m)]
    assert got and all(w.startswith(("Started by ", "Picked by ", "It starts itself")) for w in got)


PROGS = sorted(glob.glob(os.path.join(os.environ.get("PAD_S2_PROGRAMS") or "-", "*.elf")))


@pytest.mark.parametrize("path", PROGS)
def test_the_program_reads_the_same(path):
    from pinball_decryptor.plugins.stern import stock_reader
    game, ver = os.path.basename(path)[:-4].rsplit("-", 1)
    if game not in WANT:
        pytest.skip("not a C++ Spike 2 title")
    with open(path, "rb") as f:
        assert stock_reader.generate(f.read(), game, ver.replace("_", "."))[0].split("\n", 1)[1] \
            == TABLES[game].split("\n", 1)[1]


# ---- the instructions ------------------------------------------------------------------------
class Prog:
    """A few instructions at 0x10000, and words of constant data."""

    def __init__(self, ws, data=None):
        self.ws, self.data = ws, data or {}

    def word(self, va):
        k = (va - 0x10000) // 4
        return self.ws[k] if 0 <= k < len(self.ws) else self.data.get(va)

    def writable_file(self, va):
        return False

    def is_address(self, va):
        return va in self.data

    def in_text(self, va):
        return 0x10000 <= va < 0x10000 + 4 * len(self.ws)

    def va2off(self, va):
        return va if va in self.data else None

    @property
    def b(self):
        out = bytearray(0x30000)
        for va, w in self.data.items():
            struct.pack_into("<I", out, va, w)
        return bytes(out)


def _flow(*ws, data=None):
    return X.Flow32(Prog(ws, data), 0x10000, 0x10000 + 4 * len(ws))


RET = 0xE12FFF1E                                                  # bx lr


def test_a_pair_of_opposite_conditions_leaves_two_values():
    # cmp r1, #0; moveq r0, #5; movne r0, #9; bx lr
    assert _flow(0xE3510000, 0x03A00005, 0x13A00009, RET).ret == {("c", 5), ("c", 9)}


def test_a_value_set_on_one_condition_keeps_the_old_one_too():
    # mov r0, #1; cmp r1, #0; moveq r0, #5; bx lr
    assert _flow(0xE3A00001, 0xE3510000, 0x03A00005, RET).ret == {("c", 1), ("c", 5)}


def test_a_value_kept_on_the_stack_over_a_call_comes_back():
    # push {r4, lr}; mov r4, r1; bl 0x20000; mov r0, r4; pop {r4, pc}
    assert _flow(0xE92D4010, 0xE1A04001, 0xEB003FFC, 0xE1A00004, 0xE8BD8010).ret == {("arg", 1)}


def test_a_call_leaves_r0_to_r3_unknown():
    # push {r4, lr}; bl 0x20000; mov r0, r1; pop {r4, pc}
    assert _flow(0xE92D4010, 0xEB003FFD, 0xE1A00001, 0xE8BD8010).ret == {("?",)}


def test_a_list_of_modes_is_read_at_its_index():
    # movw r3, #0; movt r3, #2; ldr r0, [r3, r1, lsl #2]; bx lr
    got = _flow(0xE3003000, 0xE3403002, 0xE7930101, RET, data={0x20000: 7}).ret
    assert got == {("ld", ("ix", ("c", 0x20000), 2, ("arg", 1)))}


def test_what_a_function_is_handed_goes_into_the_calls_inside_it():
    v = ("ret", 0x10, (frozenset([("arg", 0)]), frozenset([("c", 2)])), 0x20)
    assert X._deep(v, (frozenset([("c", 9)]),)) == ("ret", 0x10, (frozenset([("c", 9)]), frozenset([("c", 2)])), 0x20)
