"""PAD-2154: the Adjustments menu reveal and the start volume on Spike 3.

The synthetic half drives :class:`MenuVisibility64`'s range getter, per-row
filter and page-category rule on hand-made AArch64 words.  The library half
(skipped without the image library) pins what every Spike 3 title offers and
that the patches land and read back, as rig-proven on Pokemon LE 0.88.
"""

from tests import stern_cards
import os
import struct

import numpy as np
import pytest

from pinball_decryptor.plugins.stern import factory_volume, menu_visibility as MV
from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable


# --- synthetic: a fake program for MenuVisibility64 -----------------------

TLO = 0x100000
TABLE_VA = 0x200000


def _movz_w(rd, imm):
    return 0x52800000 | (imm << 5) | rd


def _movk_w16(rd, imm):
    return 0x72A00000 | (imm << 5) | rd


def _getter(lo, hi):
    return [0xAA0003E1, _movz_w(2, lo), _movk_w16(2, hi), 0x52800020, 0xB9000022]


def _filter(base, mask, n):
    """ldrh w2,[x0] ; mov/movk x1, mask ; sub w2,w2,#base ; lsr x0,x1,x2 ; cmp w2,#n"""
    ws = [0x79400002]
    for k in range(4):
        part = (mask >> (16 * k)) & 0xFFFF
        ws.append((0xD2800000 if k == 0 else 0xF2800000) | (k << 21) | (part << 5) | 1)
    ws.append(0x51000000 | (base << 10) | (2 << 5) | 2)
    ws.append(0x9AC02400 | (2 << 16) | (1 << 5) | 0)
    ws.append(0x7100001F | (n << 10) | (2 << 5))
    return ws


class _Prog(object):
    def __init__(self, words):
        self.tw = np.array(words, dtype=np.uint32)
        self.tlo = TLO

    def va2off(self, va):
        return va - TLO


class _Table(object):
    def __init__(self, data, count):
        self.data, self.count, self.table_va = data, count, TABLE_VA


def _vis(words, count=40, cats=None):
    """A MenuVisibility64 over *words* at TLO, with a 64-byte-row table whose
    row i has category ``cats.get(i, 5)``."""
    words = [0xD503201F] * 16 + list(words) + [0xD503201F] * 8
    code = struct.pack("<%dI" % len(words), *words)
    data = bytearray(code + b"\0" * (TABLE_VA - TLO - len(code)) + b"\0" * (64 * count))
    for i in range(count):
        struct.pack_into("<H", data, TABLE_VA - TLO + 64 * i + 0x3A, (cats or {}).get(i, 5))
    v = MV.MenuVisibility64.__new__(MV.MenuVisibility64)
    v.t, v.data, v.p = _Table(bytes(data), count), bytes(data), _Prog(words)
    v.p.tw = np.frombuffer(bytes(data)[:len(code)], dtype=np.uint32)
    return v


def test_range_getter_picks_the_widest_range():
    v = _vis([0xD503201F] * 4 + _getter(10, 20) + [0xD503201F] * 3 + _getter(10, 30))
    lo, hi, va, off = v.range_getter()
    assert (lo, hi) == (10, 30) and off == va + 8 - TLO
    assert v.range_page()[3] == MV._Arg(30, off, "movk64")


def test_two_getters_reaching_equally_far_are_refused():
    assert _vis(_getter(10, 30) + _getter(12, 30)).range_getter() is None


def test_a_getter_beyond_the_table_is_not_the_menu():
    assert _vis(_getter(10, 90), count=40).range_getter() is None


def test_filter_bits_name_the_hidden_rows():
    v = _vis(_getter(10, 30) + _filter(20, 0b1011, 4))
    assert v.hidden_rows() == {20, 21, 23}


def test_no_filter_hides_nothing():
    assert _vis(_getter(10, 30)).hidden_rows() == set()


def test_rows_only_count_when_their_category_has_a_page():
    # in range: rows 10..30 in category 5, plus one lone row in category 7
    cats = {15: 7, 31: 5, 32: 7, 33: 0x17, 34: 0, 35: 9}
    v = _vis(_getter(10, 30) + _filter(31, 0, 1), cats=cats)
    shows = v.offerable(10, 30)
    assert shows(31)                 # a page already full of stock rows
    assert not shows(32)             # its page has only one stock row
    assert not shows(33)             # the topper / debug category
    assert not shows(34)             # category 0: no page at all
    assert not shows(35)             # a category with no stock row in range


def test_movk64_encoder_rewrites_only_the_immediate():
    w = _movk_w16(2, 278)
    assert MV._ENCODERS["movk64"](w, 286) == _movk_w16(2, 286)


# --- the Spike 3 library ---------------------------------------------------

LIBRARY = r"D:\Pinball\images\Stern\spike3"
CARDS = {
    "ac_dc": "ac_dc_remastered-0_87_0_spike3",
    "fallout_le": "fallout_le-0_82_0_spike3",
    "pokemon_le": "pokemon_le-0_88_0_spike3",
    "pokemon_pro": "pokemon_pro-0_88_0_spike3",
    "star_wars_2025_le": "star_wars_2025_le-0_96_0",
    "star_wars_2025_pro": "star_wars_2025_pro-0_84_0",
    "star_wars_elg": "star_wars_elg-1_10_0_spike3",
    "transformers": "transformers_mtmte_le-0_96_0_spike3",
    "walking_dead": "walking_dead_remastered_le-0_92_0",
}
POKEMON_REVEAL = ["AD_LIGHT_MINI_WIZARD_MODE", "AD_LIGHT_POKEMON_ARENA",
                  "AD_MAGIKARP_MULTIBALL_DEBUG_AWARD_LETTERS",
                  "AD_START_PIKACHU_VS_MAGIKARP"]
#: what each title's Adjustments menu can be opened up to (None: nothing that would show)
REVEAL = {"pokemon_le": POKEMON_REVEAL, "pokemon_pro": POKEMON_REVEAL}
_CACHE = {}


def program(key):
    if key not in _CACHE:
        path = stern_cards.in_library(LIBRARY, CARDS[key] + ".Release.64G.sdcard-secure.raw")
        if not os.path.isfile(path):
            pytest.skip("no Spike 3 library card %s" % path)
        from pinball_decryptor.plugins.stern import title_reader as TR
        _CACHE[key] = TR.game_program(path)[2]
    return _CACHE[key]


@pytest.mark.parametrize("key", sorted(CARDS))
def test_each_title_offers_exactly_the_rows_that_would_show(key):
    t = AdjustmentTable(program(key), wide_ok=True)
    plan = MV.widen_plan(t)
    want = REVEAL.get(key)
    assert (plan and [c["name"] for c in plan["candidates"]]) == (want or None)
    if plan:
        assert plan["form"] == "movk64"


@pytest.mark.parametrize("key", ["pokemon_le", "pokemon_pro"])
def test_widening_rewrites_one_instruction_and_reads_back(key):
    elf = program(key)
    t = AdjustmentTable(elf, wide_ok=True)
    plan = MV.widen_plan(t)
    last = plan["candidates"][-1]["id"]
    out = MV.widened_bytes(t, elf, last, plan=plan)
    diff = [i for i in range(len(elf)) if elf[i] != out[i]] if len(out) == len(elf) else None
    assert diff and all(plan["off"] <= i < plan["off"] + 4 for i in diff)
    with pytest.raises(ValueError):
        MV.widened_bytes(t, elf, plan["last"], plan=plan)


def test_pokemon_le_statuses_leave_the_filtered_rows_hidden():
    t = AdjustmentTable(program("pokemon_le"), wide_ok=True)
    st = MV.statuses(t)
    assert st[t.by_name["AD_LIGHT_POKEMON_ARENA"]] != MV.VISIBLE        # above the range
    for i in (222, 261):                                                  # the game's filter
        assert st[i] != MV.VISIBLE


@pytest.mark.parametrize("key", sorted(CARDS))
def test_every_title_has_one_start_volume_byte(key):
    t = AdjustmentTable(program(key), wide_ok=True)
    spot = factory_volume.find(t)
    assert spot is not None and spot["value"] in (10, 30)
    assert (spot["value"] == 10) == (key == "fallout_le")


def test_patch_extras_moves_the_start_volume_and_opens_the_menu():
    from pinball_decryptor.plugins.stern import spike3_settings as S3
    elf = program("pokemon_le")
    t = AdjustmentTable(elf, wide_ok=True)
    notes = []
    out, shown = S3.patch_extras(elf, elf, {"AD_SOUND_MASTER_VOLUME_SETTING": 40},
                                 expose="AD_START_PIKACHU_VS_MAGIKARP",
                                 log=lambda m, *a: notes.append(m))
    assert shown == 4 and len(out) == len(elf)
    spot = factory_volume.find(t)
    assert out[spot["offset"]] == 40
    t2 = AdjustmentTable(out, wide_ok=True)
    assert MV.MenuVisibility64(t2).range_getter()[:2] == (159, t.by_name["AD_START_PIKACHU_VS_MAGIKARP"])
    # a name that would not show leaves the menu alone, with a sentence
    out2, shown2 = S3.patch_extras(elf, elf, {}, expose="AD_PHOTO_SHOOT",
                                   log=lambda m, *a: notes.append(m))
    assert shown2 == 0 and out2 == elf and "left as it ships" in notes[-1]
