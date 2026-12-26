"""PAD-2531: Race your best on Stern Spike 3: the 64-bit readers, the row, race.cfg and the words."""
import os
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS, race_best as RB, score_feed as SF
from pinball_decryptor.plugins.stern import service_menu as SM, spike3_menu, spike3_modes

LIBRARY = r"D:\Pinball\images\Stern\spike3"
#: every title's newest build
CARDS = ("ac_dc_remastered-0_87", "fallout_le-0_83", "pokemon_le-0_88", "pokemon_pro-0_88", "star_wars_2025_le-0_98",
         "star_wars_2025_pro-0_98", "star_wars_elg-1_10", "transformers_mtmte_le-1_00", "walking_dead_remastered_le-0_95")
PLAYER, COUNT = 0x20201A, 0x203200
WIDE = b"\x7fELF\x02" + b"\0" * 64


def _byte(op, rt, rn, va):
    return op | ((va & 0xFFF) << 10) | (rn << 5) | rt


def _program(player=PLAYER, count=COUNT):
    """A 64-bit program with the framework's add-a-player and player-change functions."""
    ldrb, strb, nop, base = 0x39400000, 0x39000000, 0xD503201F, 0x100000

    def adrp(at, rd, to):
        imm = (to >> 12) - (at >> 12)
        return 0x90000000 | ((imm & 3) << 29) | ((imm >> 2 & 0x7FFFF) << 5) | rd

    def bl(at, to):
        return 0x94000000 | ((to - at) >> 2 & 0x3FFFFFF)
    w = [nop] * 64
    w[0], w[1] = bl(base, base + 0x40), bl(base + 4, base + 0x80)
    w[16:26] = [nop, adrp(base + 0x44, 19, count), nop, _byte(ldrb, 1, 19, count), 0x6B20003F, nop,     # cmp w1, w0
                _byte(ldrb, 0, 19, count), 0x11000400, _byte(strb, 0, 19, count), 0xD65F03C0]
    w[32:39] = [adrp(base + 0x80, 20, player), adrp(base + 0x84, 0, count), _byte(ldrb, 2, 20, player),
                _byte(ldrb, 1, 0, count), 0x11000440, 0x6B20003F, 0xD65F03C0]             # add w0, w2, #1; cmp w1, w0
    text = struct.pack("<64I", *w)
    ph = struct.pack("<IIQQQQQQ", 1, 5, 0x1000, base, base, len(text), len(text), 0x1000)
    b = b"\x7fELF\x02\x01\x01" + b"\0" * 9 + struct.pack("<HHIQQQIHHHHHH", 3, 183, 1, base, 0x40, 0, 0, 64, 56, 1, 64, 0, 0)
    return (b + ph).ljust(0x1000, b"\0") + text


def test_the_ball_in_play_is_found_in_a_64_bit_program():
    assert SF.players_line(_program(), PLAYER) == "players 0x%08x 0x%08x" % (PLAYER, COUNT)
    assert SF.players_line(_program(), PLAYER + 1) == ""        # not the byte the program moves on
    assert SF.players_line(_program()) == ""                    # a Spike 3 program needs its port's player


def test_the_live_feed_names_it_too():
    text = SF.cfg_text("http://10.0.0.7/", "x", _program(), only=True, live=True, player=PLAYER)
    assert "players 0x%08x 0x%08x" % (PLAYER, COUNT) in text.splitlines()


@pytest.mark.parametrize("card", CARDS)
def test_the_library_programs_have_all_the_race_reads(card):
    from pinball_decryptor.plugins.stern import mode_project as MP, title_reader as TR
    path = os.path.join(LIBRARY, card + "_0_spike3.Release.64G.sdcard-secure.raw")
    if not os.path.isfile(path):
        pytest.skip("no Spike 3 library card for %s" % card)
    raw = TR.game_program(path)[2]
    raw = bytes(raw) if isinstance(raw, (bytes, bytearray)) else open(raw, "rb").read()
    (prof,) = [p for p in MP.profiles().values() if getattr(p, "arch", "") == "a64"
               and os.path.basename(MP.port_path(p)) == ".".join(card.rsplit("_", 1)) + ".port"]
    title, lines = RB.facts(raw, prof)
    assert title == prof.game_dir and lines[0].startswith("players 0x%08x 0x" % SF.port_player(prof))
    assert any(li.startswith("type ") for li in lines) and lines[-1].startswith("start ")
    print(card, lines)


def test_it_is_offered_on_spike_2_and_spike_3():
    assert all(RB.offered(SimpleNamespace(key="stern", _era=e)) for e in ("spike2", "spike3"))
    assert not RB.offered(SimpleNamespace(key="stern", _era="spike1")) and not RB.offered(SimpleNamespace(key="jjp"))


def _only_race(monkeypatch):
    monkeypatch.setattr(SM, "on_keys", lambda p: {SM.RACE_KEY})
    monkeypatch.setattr(spike3_menu, "video_row_asked", lambda p: False)
    monkeypatch.setattr(spike3_menu, "coop_more_rows", lambda p: [])
    monkeypatch.setattr(spike3_menu, "comp_rows", lambda p: [])
    monkeypatch.setattr(SF, "project_title", lambda p, probe=False: None)


def test_the_row_goes_on_only_where_the_race_can_run(monkeypatch):
    _only_race(monkeypatch)
    ((key, values, _names, opts),) = spike3_menu.more_rows("x")
    assert key == MS.RACE_BEST and values == 2 and opts["default"] == RB.MENU_DEFAULT and opts["onoff"]
    assert spike3_menu.more_rows("x", WIDE) == []               # the app does not know this title
    grown, told = [], []
    monkeypatch.setattr(spike3_menu, "grow", lambda raw, wanted: grown.append(wanted))
    monkeypatch.setattr(spike3_modes, "game_program", lambda *a: 1)
    monkeypatch.setattr(spike3_modes, "card_state", lambda r: ("stock", "game"))
    got = spike3_menu.plan("x", SimpleNamespace(read_file_bytes=lambda n: WIDE), "scratch",
                           lambda text, level="info": told.append((level, text)))
    assert got is None and not grown
    assert [lv for lv, t in told if "RACE YOUR BEST could not be added" in t] == ["warning"]
    monkeypatch.setattr(RB, "facts", lambda elf, prof: ("t", []))
    assert len(spike3_menu.more_rows("x", WIDE)) == 1


def test_the_card_gets_race_cfg_and_its_letters(tmp_path):
    lines = ["players 0x1 0x2", "type 18 challenge", "start 81"]
    path = RB.write(tmp_path / "race", 0x1234, "star_wars_elg", lines, only=True)
    got = open(path, encoding="utf-8").read().splitlines()
    assert got[1:] == ["row 0x00001234", "gfx race.padgfx", "title star_wars_elg", *lines, "only"]
    assert os.path.getsize(tmp_path / "race" / RB.FONT_NAME) > 0
    path = RB.write(tmp_path / "race", 0x1234, "star_wars_elg", lines)
    assert "only" not in open(path, encoding="utf-8").read().splitlines()


def test_the_row_alone_is_enough_to_write(monkeypatch):
    from pinball_decryptor.plugins.stern import clip_variants
    monkeypatch.setattr(clip_variants, "project_title", lambda p, probe=False: "title")
    assert spike3_modes._menu_prof("x", 0) is None and spike3_modes._menu_prof("x", 0, race_setting=1) == "title"


def test_the_runtime_reads_a_spike3_switch_with_its_polarity():
    """Spike 3's switch table keeps the wire's level (a button at rest is 1): the first game on the emulator read Start as
    held from end to end, so it was "left with the Start button" and never kept."""
    src = (Path(__file__).parent.parent / "tools/spike2_emu/modes/sdk/pad_mode_runtime.c").read_text(encoding="utf-8")
    body = src.split("static int sw_level(long id)\n", 1)[1].split("\n}\n", 1)[0]
    a64 = body.split("#if PM_A64", 1)[1].split("#else", 1)[0]
    assert "switch_polarity_at" in a64 and "& 4u" in a64
    held = src.split("static int prc_sw(unsigned id)\n", 1)[1].split("\n}\n", 1)[0]
    assert "edge64_held(id)" in held.split("#endif", 1)[0]
