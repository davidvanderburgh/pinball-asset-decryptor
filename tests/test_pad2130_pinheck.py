"""PAD-2130: the pinHeck games' modes take title.cfg's handicap and difficulty, as the other Spooky runtimes do.

The build (tools/spooky_emu/modes/pinheck/pinheck.py pack_levels) works out each mode's seconds, shots to finish,
starts and ball saves for players 1..4 and packs them after struct pad_data ("PHL1"); the runtime (padheck.c) takes
the player up's row.  The runtime runs on Unicorn against the stand-in Jetsons of test_spooky_modes_pinheck.
"""
import importlib.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODES = os.path.join(ROOT, "tools", "spooky_emu", "modes")
PH_DIR = os.path.join(MODES, "pinheck")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ph():
    return _load("t2130_pinheck_build", os.path.join(PH_DIR, "pinheck.py"))


@pytest.fixture(scope="module")
def mk():
    return _load("t2130_mkspkmodes_ph", os.path.join(MODES, "mkspkmodes.py"))


@pytest.fixture(scope="module")
def port(mk):
    return mk.load_port("jetsons-V004")


RUSH = dict(file="1_rush.mode", name="Rush", title="ASTRO RUSH", start="switch_20", start_count="2",
            shots="switch_0 switch_10", points="250000", seconds="30", complete="3", ball_save="10",
            complete_points="2000000")
TITLE = {"handicap": "2", "difficulty": "easy"}


def test_the_rows_are_the_shared_sums(ph):
    rows = ph.level_rows(dict(RUSH, multiball="2 15"), TITLE)
    # player 1: handicap +2 (120 %) at Easy (110 %); counts the other way round (80 % x 90 %)
    assert rows[0] == dict(seconds=40, complete=2, start_count=1, ball_save=13, mb_save=20)
    # players 2-4: handicap 0 at Easy
    assert rows[1] == rows[3] == dict(seconds=33, complete=3, start_count=2, ball_save=11, mb_save=17)
    J = ph._mj()
    assert rows[0]["seconds"] == J.level_scale(30, 2, 1) and rows[0]["complete"] == J.level_scale(3, 2, 1, True)
    # use_handicap = no: the file's values for everyone (difficulty too, as on P-ROC)
    assert ph.level_rows(dict(RUSH, use_handicap="no"), TITLE)[0] == ph.bases(RUSH)
    # 0 stays 0, a start count of 1 stays 1, ball saves at most 120 s
    r = ph.level_rows(dict(RUSH, seconds="0", start_count="1", ball_save="110"), {"difficulty": "very_easy"})[0]
    assert r["seconds"] == 0 and r["start_count"] == 1 and r["ball_save"] == 120


def test_the_table_is_packed_only_when_a_level_is_on(ph, port):
    assert ph.pack_levels([RUSH], {}) == b"" and ph.pack_levels([RUSH], {"handicap": "off", "difficulty": "off"}) == b""
    t = ph.pack_levels([RUSH, dict(RUSH, file="2_x.mode", use_handicap="no")], TITLE)
    assert len(t) == ph.LEVELS_SIZE == 804
    assert t[:4] == b"PHL1" and t[4:8] == bytes([2, 0, 0, 0]) and t[8] == 1        # +2 0 0 0, Easy
    assert t[12:14] == b"\x01\x00"                                                  # mode 2 not scaled
    import struct
    assert struct.unpack_from("<HHHBB", t, 36) == (40, 2, 1, 13, 13)                 # mode 1, player 1
    assert struct.unpack_from("<HHHBB", t, 36 + 32) == (30, 3, 2, 10, 10)            # mode 2, player 1
    # handicap with no difficulty: Medium; negative levels pack signed
    t = ph.pack_levels([RUSH], {"handicap": "-3 1"})
    assert t[4:9] == bytes([0xFD, 1, 0, 0, 2])


def test_the_runtime_reads_the_table_before_the_blocks():
    src = open(os.path.join(PH_DIR, "padheck.c"), encoding="utf-8").read()
    assert "#define LV_MAGIC 0x314C4850u" in src and "pad_levels_is_804" in src
    assert "log_levels(i);" in src and "m_seconds(i) ? now + 1000u * m_seconds(i)" in src
    assert "R.m[i].mb_until = now + 1000u * m_mb_save(i)" in src and "m_complete(i) && R.m[i].made >= m_complete(i)" in src
    assert "u32 at = blk_section(), k;" in open(os.path.join(PH_DIR, "padblocks.c"), encoding="utf-8").read()
    ph_src = open(os.path.join(PH_DIR, "pinheck.py"), encoding="utf-8").read()
    order = [ph_src.index(s) for s in ("pack_data(modes, port, off) + pack_levels(modes, title) + pack_cards(modes, title) + snd",    # PAD-2134: the sounds
                                       "data += pack_code(modes,", "data += pack_blocks(modes, port)")]    # PAD-2495: the code
    assert order == sorted(order)


def _game(ph, port, modes, title):
    pt = _load("t2130_pinheck_rt", os.path.join(ROOT, "tests", "test_spooky_modes_pinheck.py"))
    from unicorn import UC_HOOK_MEM_WRITE
    rt, head = ph.runtime("JET_V004")
    data = ph.pack_data(modes, port) + ph.pack_levels(modes, title) + ph.pack_blocks(modes, port)
    tail = rt + b"\xFF" * (head["data"] - ph.H.HOOKS["JET_V004"]["free_flash"] - len(rt)) + data
    g = pt.Game(ph, tail)
    g._uart = bytearray()

    def uart(uc, access, addr, size, value, ud):
        if addr & 0xFFF == 0x020:
            g._uart.append(value & 0xFF)
    g.mu.hook_add(UC_HOOK_MEM_WRITE, uart, begin=0xBF806000, end=0xBF806FFF)
    g.mu.hook_add(UC_HOOK_MEM_WRITE, uart, begin=0x1F806000, end=0x1F806FFF)
    return g


def test_the_runtime_runs_the_player_ups_row(ph, port):
    pytest.importorskip("unicorn")
    g = _game(ph, port, [RUSH], TITLE)
    g.new_ball()                                            # player 1
    g.switch(20)                                            # one start of 2 at handicap +2
    assert ('[pad] "1_rush": player 1 handicap +2, difficulty Easy: 40 s (30), shots to finish 2 (3), '
            'starts 1 (2), ball save 13 s (10), multiball save 13 s (10)\r\n') in g.log
    assert "1_rush: STARTED, seconds 40" in g.log and "1_rush: ball save s 13" in g.log
    g.switch(0)
    g.switch(10)                                            # two shots finish it
    assert "1_rush: COMPLETED, bonus 2000000" in g.log
    g.set8(g.t["player"], 2)                                # player 2: handicap 0, Easy
    g.switch(20)
    assert "STARTED" not in g.log.split("COMPLETED")[-1]    # needs its 2 starts
    g.switch(20)
    assert ('"1_rush": player 2 handicap +0, difficulty Easy: 33 s (30), shots to finish 3 (3), starts 2 (2), '
            'ball save 11 s (10), multiball save 11 s (10)') in g.log
    assert "1_rush: STARTED, seconds 33" in g.log


def test_the_runtime_without_levels_runs_the_file(ph, port):
    pytest.importorskip("unicorn")
    g = _game(ph, port, [RUSH], {})
    g.new_ball()
    g.switch(20)
    g.switch(20)
    assert "1_rush: STARTED, seconds 30" in g.log and "handicap" not in g.log


def test_the_check_passes_the_title_cfg_to_the_build(mk, port, tmp_path):
    (tmp_path / "title.cfg").write_text("handicap = 2\ndifficulty = easy\n", encoding="utf-8")
    (tmp_path / "1_rush.mode").write_text("title = ASTRO RUSH\nstart = switch_20\nshots = switch_0\nseconds = 30\n"
                                          "use_handicap = no\n", encoding="utf-8")
    modes, problems = mk.check_modes(str(tmp_path), port)
    assert not problems, problems
    assert "pinheck" in mk.LEVEL_ENGINES and modes[0]["_title"] == {"handicap": "2", "difficulty": "easy"}
