"""PAD-2001: the game's own modes on a Spike 3 card - their numbers read from the 64-bit
program (:mod:`stock_scan64` under the readers), edited as AArch64 instructions
(``a64imm`` / ``a64movk``) and written by the Spike 3 Write.

The encoder is checked against capstone; the library titles (skipped when
``D:/Pinball/images/Stern/spike3`` is not here) prove every Spike 3 build reads, with each
word row the stock instruction of its program.
"""

import glob
import os
import random
import struct

import pytest

from pinball_decryptor.plugins.stern import stock_modes as M

LIB = "D:/Pinball/images/Stern/spike3"


# ---- the AArch64 kinds ------------------------------------------------------------------------
def _cs():
    capstone = pytest.importorskip("capstone")
    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    cs.detail = True
    return cs


@pytest.mark.parametrize("word,value", [
    (0x528003C0, 30),              # mov w0, #30
    (0x52A00040, 0x20000),         # mov w0, #0x20000 (movz, lsl 16)
    (0x12800000, 0xFFFFFFFF),      # mov w0, #-1 (movn)
    (0x3200F3E0, 0x55555555),      # mov w0, #0x55555555 (orr of a bitmask)
    (0x5281AA80, 3412),            # Pokemon LE 0.82: Team Rocket Multiball 1's title
])
def test_a_mov_reads_the_value_it_moves(word, value):
    assert M.decode("a64imm", (word,)) == value
    assert M.decode("a64imm", (0xD65F03C0,)) is None        # ret: not a mov


def test_a_value_is_written_in_the_shape_that_holds_it_and_capstone_agrees():
    cs = _cs()
    rnd = random.Random(2001)
    vals = [0, 1, 30, 0xFFFF, 0x10000, 0xFFFF0000, 0xFFFFFFFF, 0x0F0F0F0F, 0x7FFFFFFF]
    vals += [rnd.randrange(1 << 32) for _ in range(1500)]
    vals += [((1 << k) - 1) << j for k in range(1, 20) for j in range(12)]
    n = 0
    for sf in (0, 1):
        stock = (0x80000000 if sf else 0) | 0x52800000 | 7           # mov x7/w7, #0
        for v in vals:
            try:
                (w,) = M.encode("a64imm", (stock,), v)
            except M.StockModeError:
                continue
            n += 1
            ins = next(cs.disasm(struct.pack("<I", w), 0))
            assert ins.op_str.split(",")[0] == ("x7" if sf else "w7")
            assert ins.operands[-1].imm & ((1 << 64) - 1 if sf else 0xFFFFFFFF) == v
            assert M.decode("a64imm", (w,)) == v
            assert M.skeleton("a64imm", (w,)) == M.skeleton("a64imm", (stock,))
    assert n > 300


def test_a_value_no_single_mov_holds_is_refused_with_the_nearest():
    with pytest.raises(M.StockModeError) as e:
        M.encode("a64imm", (0x528003C0,), 74565)
    assert "doesn't fit this instruction" in str(e.value)
    assert "98,304" in str(e.value)
    with pytest.raises(M.StockModeError):
        M.encode("a64imm", (0x528003C0,), 1 << 32)               # a w register: 32 bits


def test_a_movz_movk_pair_holds_any_32_bit_value():
    cs = _cs()
    stock = (0x52800003, 0x72A00003)                              # mov w3, #lo; movk w3, #hi, lsl 16
    words = M.encode("a64movk", stock, 0x12345678)
    assert M.decode("a64movk", words) == 0x12345678
    a, b = (next(cs.disasm(struct.pack("<I", w), 0)) for w in words)
    assert (a.mnemonic, b.mnemonic) == ("mov", "movk")
    assert M.skeleton("a64movk", words) == M.skeleton("a64movk", stock)
    with pytest.raises(M.StockModeError):
        M.encode("a64movk", stock, 1 << 32)


def _elf64(words_at):
    """A 64-bit ELF with one PT_LOAD at VA 0x400000 holding *words_at* ({VA: word})."""
    ph = 0x40
    body_off = 0x1000
    size = 0x1000
    hdr = bytearray(body_off + size)
    hdr[:4] = b"\x7fELF"
    hdr[4], hdr[5] = 2, 1
    struct.pack_into("<Q", hdr, 0x20, ph)
    struct.pack_into("<HH", hdr, 0x36, 56, 1)
    struct.pack_into("<IIQQQQQQ", hdr, ph, 1, 5, body_off, 0x400000, 0x400000, size, size, 0x1000)
    for va, w in words_at.items():
        struct.pack_into("<I", hdr, body_off + va - 0x400000, w)
    return bytes(hdr)


def test_a_64_bit_programs_words_are_found_by_address():
    img = M.ElfImage(_elf64({0x400010: 0x528003C0}))
    assert img.wide
    assert img.va_to_off(0x400010) == 0x1010
    assert img.words([0x400010]) == (0x528003C0,)
    assert img.va_to_off(0x402000) is None


def _table(word=0x528003C0, value=30):
    return M.parse(
        "build t 1.0 sha1 %s\n"
        "mode 9 cmode_heist name Heist\n"
        "number 9 timer.seconds %d a64imm 0x400010 %08x word  # v[64] returns it\n"
        % ("0" * 40, value, word))[0]


@pytest.mark.parametrize("kind,args,words,said", [
    ("a64imm", "0x400100", "528003c0", "game program, an instruction at 0x400100"),
    ("a64movk", "0x400100 0x400104", "52800000,72a00020", "game program, two instructions at 0x400100"),
])
def test_the_modes_tab_says_where_a_64_bit_word_lives(kind, args, words, said):
    # PAD-2001: the tab's row text had no words for these kinds, so the whole list of the
    # game's own numbers failed to build and every Spike 3 mode said it had nothing to change
    value = M.decode(kind, [int(w, 16) for w in words.split(",")])
    build = M.parse("build fallout_le 0.82.0 sha1 -\nmode 9 cmode_x obj 0x1 vtable 0x2 name X\n"
                    "number 9 timer.seconds %d %s %s %s word\n" % (value, kind, args, words))[0]
    num = build.numbers[0]
    assert num.where_text() == said
    assert num.editable and num.why_read_only() == ""


def test_a_card_this_app_wrote_is_still_the_build_and_its_value_reads_back():
    b = _table()
    n = b.numbers[0]
    assert n.editable
    assert M.check_value(n, 45) == 45
    (w,) = M.encode("a64imm", n.words, 45)
    img = M.ElfImage(_elf64({0x400010: w}))
    assert M.site_state(img, n) == ("ours", (w,))
    found, how, _why = M.identify(img, [b], "t", "1.0")
    assert found is b and how == "words"
    (w2,) = M.encode("a64imm", n.words, 0xFFFFFFFF)                # movz -> movn, same register
    assert M.site_state(M.ElfImage(_elf64({0x400010: w2})), n)[0] == "ours"
    other = 0x528003C1                                             # mov w1: another instruction
    assert M.site_state(M.ElfImage(_elf64({0x400010: other})), n)[0] == "differs"


def test_the_write_plans_the_staged_word_and_leaves_settings_to_the_settings_bake(tmp_path,
                                                                                   monkeypatch):
    b = _table()
    proj = str(tmp_path)
    M.stage(proj, b, b.numbers[0], 45)
    monkeypatch.setattr(M, "_plan_setting_defaults",
                        lambda *a, **k: pytest.fail("a Spike 3 program's settings are baked"))
    overlay, n, build = M.plan_overlay(_elf64({0x400010: 0x528003C0}), proj, None, builds=[b])
    assert build is b and n == 1
    assert overlay == {0x1010: struct.pack("<I", M.encode("a64imm", (0x528003C0,), 45)[0])}


# ---- the Spike 3 Write ------------------------------------------------------------------------
def test_stock_words_patches_the_titles_program_and_its_modes_card_copy(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_settings as SS
    b = _table()
    proj = str(tmp_path)
    M.stage(proj, b, b.numbers[0], 45)
    monkeypatch.setattr(M, "tables", lambda: [b])
    elf = _elf64({0x400010: 0x528003C0})
    got = {}

    def fake(card, patch, log=None, key_source=None):
        got["title"] = patch(elf, "pokemon_le/game", True)
        got["pad"] = patch(elf, "pad/padmode/game.pad", False)
        return {}

    monkeypatch.setattr(SS, "_patch_in_place", fake)
    logged = []
    assert SS.stock_words("card.raw", proj, log=lambda m, *a: logged.append(m)) == 1
    want = struct.pack("<I", M.encode("a64imm", (0x528003C0,), 45)[0])
    assert got["title"][0x1010:0x1014] == want == got["pad"][0x1010:0x1014]
    assert len(got["title"]) == len(elf)
    assert any("30 -> 45" in m for m in logged)


def test_stock_words_does_nothing_for_a_project_that_stages_none(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_settings as SS
    monkeypatch.setattr(SS, "_patch_in_place", lambda *a, **k: pytest.fail("opened the card"))
    assert SS.stock_words("card.raw", str(tmp_path)) == 0


def test_the_spike3_write_hands_the_finished_card_to_stock_words(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import engine, spike3_settings as SS, spike3_write as W
    calls = []
    monkeypatch.setattr(engine, "_stock_mode_managed", lambda d: True)
    monkeypatch.setattr(SS, "stock_words", lambda card, d, log=None, key_source=None, **_k:
                        calls.append((card, d, key_source)) or 3)
    assert W._stock_words("out.raw", "orig.raw", "proj", None, "KEY") == 3
    assert calls == [("out.raw", "proj", "KEY")]
    monkeypatch.setattr(engine, "_stock_mode_managed", lambda d: False)
    assert W._stock_words("out.raw", "orig.raw", "proj", None, "KEY") == 0
    assert len(calls) == 1


def test_bake_still_writes_settings_through_the_shared_in_place_patch(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_settings as SS
    seen = []

    def fake(card, patch, log=None, key_source=None):
        seen.append(patch(b"raw", "game", True))
        patch(b"raw", "pad/padmode/game.pad", False)
        return {}

    monkeypatch.setattr(SS, "_patch_in_place", fake)
    monkeypatch.setattr(SS, "patch_program", lambda raw, v, r=None, n=None: (raw, 4, 1))
    assert SS.bake("card.raw", {"AD_X": 1}) == 5
    assert seen == [b"raw"]


# ---- the library's Spike 3 titles ---------------------------------------------------------------
def _card(prefix):
    got = sorted(glob.glob(os.path.join(LIB, prefix + "*.raw")))
    if not got:
        pytest.skip("no %s card in the library" % prefix)
    return got[-1]


@pytest.mark.parametrize("prefix,modes,words", [
    ("ac_dc_remastered-0_87", 30, 0),
    ("fallout_le-0_81", 30, 0),
    ("fallout_le-0_82", 30, 25),
    ("pokemon_le-0_82", 25, 25),
    ("pokemon_pro-0_87", 25, 25),
    ("pokemon_le-0_88", 25, 25),      # PAD-2016
    ("pokemon_pro-0_88", 25, 25),
    ("star_wars_2025_le-0_96", 55, 50),
    ("star_wars_2025_pro-0_84", 40, 35),
    ("star_wars_elg-1_10", 8, 0),
    ("transformers_mtmte_le-0_96", 33, 30),
    ("walking_dead_remastered_le-0_92", 25, 0),
])
def test_a_spike3_titles_own_modes_read_and_every_word_is_its_programs(prefix, modes, words):
    from pinball_decryptor.plugins.stern import stock_reader as R, title_reader as TR
    try:
        game, version, elf = TR.game_program(_card(prefix))
    except Exception as e:                                  # noqa: BLE001 - no key here
        pytest.skip("the card could not be opened: %s" % e)
    import hashlib
    assert R.KNOWN_STOCK[hashlib.sha1(elf).hexdigest()].split()[0] == game
    text, _info = R.generate(elf, game, version)
    build = M.parse(text)[0]
    assert len(build.modes) >= modes
    img = M.ElfImage(elf)
    word_rows = [n for n in build.numbers if n.is_word]
    assert all(M.site_state(img, n)[0] == "stock" for n in word_rows)
    assert sum(1 for n in word_rows if n.editable) >= words
    assert build.adjustment_numbers() or game == "star_wars_elg"
    assert M.identify(img, [build])[1] == "sha1"
    for n in build.numbers:                         # the Modes tab's words for every row
        assert n.where_text() and n.where() and isinstance(n.why_read_only(), str)
