"""PAD-2415: quiet hours on Stern Spike 3 - the game's clock, volume and knocker found in a 64-bit program, the card's
quiet.cfg, the operator-menu row, and the settings tab. No game bytes here: the programs are made up."""
import inspect
import os
import shutil
import struct
import subprocess
from types import SimpleNamespace

import pytest

from pinball_decryptor.core import quiet_hours as Q
from pinball_decryptor.plugins.stern import adjustments
from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import quiet_hours as QH
from pinball_decryptor.plugins.stern import service_menu as SvM
from pinball_decryptor.plugins.stern import spike3_menu, spike3_modes, spike3_write

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
NOP, RET = 0xd503201f, 0xd65f03c0
BASE = 0x400000
KNOCKER, Q24, SHAKER = 80, 92, 300
CLOCK, AMP, TABLE, GETTER = 0x1000, 0x2000, 0x9000, 0x3000
FIRE, PAGE = 0x4000, 0x5000


def _bl(at, to):
    return 0x94000000 | (to - at) // 4 & 0x3ffffff


def _asks(words, at, setting, getter=GETTER):
    """``mov w0, #setting; nop; bl getter`` at *at*; the address the call returns to."""
    words[at // 4] = 0x52800000 | setting << 5
    words[at // 4 + 2] = _bl(at + 8, getter)
    return BASE + at + 12


def _program(clocks=(CLOCK,), amps=(AMP,), fires=(FIRE,), shaker=True, page=True):
    words = [NOP] * (0x8000 // 4)
    for at in clocks:
        words[at // 4 + 2] = QH._CLOCK64_THIRD
        for k, (w, _m) in enumerate(QH._CLOCK64):
            words[(at + QH._CLOCK64_IN) // 4 + k] = w
    for at in amps:
        for k, (w, _m) in enumerate(QH._AMP64):
            words[at // 4 + k] = w
        pages = (TABLE >> 12) - (at + 32 >> 12)                     # adrp x1, TABLE
        words[at // 4 + 8] = 0x90000001 | (pages & 3) << 29 | (pages >> 2 & 0x7ffff) << 5
        words[at // 4 + 9] = 0x91000021 | 0x120 << 10               # add x1, x1, #0x120
        words[at // 4 + 11] = 0xbd000020 | 4 << 10                  # str s0, [x1, #16]
    readers = []
    for at in fires:
        readers += [(KNOCKER, _asks(words, at, KNOCKER)), (Q24, _asks(words, at + 0x80, Q24))]
        if shaker:
            readers.append((SHAKER, _asks(words, at + 0x800, SHAKER)))
    if page:                                                        # the KNOCKER settings page: the same read, alone
        _asks(words, PAGE, KNOCKER)
    data = bytearray(0x1000)
    data[:5] = b"\x7fELF\x02"
    struct.pack_into("<Q", data, 32, 64)
    struct.pack_into("<2H", data, 54, 56, 1)
    struct.pack_into("<2I6Q", data, 64, 1, 5, 0x1000, BASE, BASE, 0x8000, 0x8000, 0x1000)
    return bytes(data) + struct.pack("<%dI" % len(words), *words), readers


@pytest.fixture
def settings(monkeypatch):
    """The made-up game's settings table; ``settings(shaker=False)`` for a game without a shaker."""
    def use(shaker=True):
        ids = {"AD_KNOCKER_VOLUME": KNOCKER, "AD_Q24_OPTION": Q24}
        if shaker:
            ids["AD_SHAKER_MOTOR"] = SHAKER
        table = SimpleNamespace(by_name=ids, entry=lambda i: {"min": 0})
        monkeypatch.setattr(adjustments, "AdjustmentTable", lambda raw, **k: table)
    use()
    return use


def test_the_clock_volume_and_knocker_are_found(settings):
    raw, readers = _program()
    got = QH.facts_wide(raw)
    assert (got.clock, got.amp, got.levels) == (BASE + CLOCK, BASE + AMP, BASE + TABLE + 0x130)
    assert got.off == [(KNOCKER, None), (Q24, 2), (SHAKER, None)]
    assert sorted(got.readers) == sorted(readers)
    assert BASE + PAGE + 12 not in [a for _i, a in got.readers]      # the settings page goes on showing the truth


def test_a_game_without_a_shaker_gets_the_volume_and_the_knocker(settings):
    settings(shaker=False)
    raw, readers = _program(shaker=False)
    got = QH.facts_wide(raw)
    assert [i for i, _v in got.off] == [KNOCKER, Q24] and sorted(got.readers) == sorted(readers)


@pytest.mark.parametrize("made, says", [
    (dict(clocks=()), "clock"), (dict(clocks=(CLOCK, 0x6000)), "clock"),
    (dict(amps=()), "volume"), (dict(amps=(AMP, 0x6000)), "volume"),
    (dict(fires=()), "knocker"), (dict(shaker=False), "knocker"),
])
def test_what_is_not_there_exactly_once_is_refused(settings, made, says):
    raw, _r = _program(**made)
    with pytest.raises(ValueError, match=says):
        QH.facts_wide(raw)
    assert says in spike3_menu.quiet_refusal(raw)


def test_a_32_bit_program_is_refused():
    with pytest.raises(ValueError):
        QH.facts_wide(b"\x7fELF\x01" + bytes(100))


def test_spike_2_finds_the_knockers_firing_read_too():
    """Spike 2's KNOCKER settings page has the same read: only the one just before Q24 OPTION's is answered."""
    words = [0xe1a01001] * 0x1000

    def ask(at, setting):
        words[at // 4] = 0xe3a00000 | setting
        words[at // 4 + 2] = 0xeb000000 | (0x100 - at - 16) // 4 & 0xffffff
        return 0x10000 + at + 12
    fire = ask(0x1000, KNOCKER)
    ask(0x1000 + 0x2e4, Q24)
    ask(0x2000, KNOCKER)
    head = bytearray(0x1000)
    head[:5] = b"\x7fELF\x01"
    struct.pack_into("<I", head, 28, 52)
    struct.pack_into("<2H", head, 42, 32, 1)
    struct.pack_into("<8I", head, 52, 1, 0x1000, 0x10000, 0x10000, 0x4000, 0x4000, 5, 0)
    raw = bytes(head) + struct.pack("<%dI" % len(words), *words)
    table = SimpleNamespace(by_name={"AD_KNOCKER_VOLUME": KNOCKER, "AD_Q24_OPTION": Q24})
    assert QH.knocker_readers(raw, table) == [(KNOCKER, fire)]


def test_the_card_file():
    wide = QH.Wide(0x1000, 0x2000, 0x3010, [(80, None), (92, 2)], [(80, 0x400c), (92, 0x408c)])
    text = QH.cfg_text_wide(0x32e1ec8, Q.clean(None), wide)
    assert text == ("row\t0x32e1ec8\nstart 1320\nend 480\nlevel 10\nclock 0x1000\namp 0x2000\nlevels 0x3010\n"
                    "off 80\noff 92 2\nreader 80 0x400c\nreader 92 0x408c\n")
    big = 0xffffffff
    longest = QH.cfg_text_wide(big, {"start": "23:59", "end": "23:58", "volume": 63}, QH.Wide(
        big, big, big, [(9999, 2)] * QH.OFF_MAX, [(9999, big)] * QH.READERS_MAX)) + "only\n"
    assert len(longest) <= 1023                                      # the runtime's buffer


@pytest.mark.skipif(not (shutil.which("gcc") and os.name == "posix"), reason="needs a C compiler (WSL or Linux)")
def test_the_night_volume_is_a_ceiling(tmp_path):
    src = open(RUNTIME, encoding="utf-8").read()
    fn = src[src.index("static float quiet_db("):]
    fn = fn[:fn.index("\n}") + 3]
    cases = [(-20.0, 10, -41.875), (-60.0, 10, -60.0), (-20.0, 0, -103.5), (1.1875, 63, 1.1875), (-49.0, 1, -49.1875)]
    main = "".join("printf(\"%%f\\n\", quiet_db(%ff, %d));\n" % (db, level) for db, level, _w in cases)
    (tmp_path / "d.c").write_text("#include <stdio.h>\n%s\nint main(void) {\n%s return 0; }\n" % (fn, main))
    subprocess.run(["gcc", "-o", str(tmp_path / "d"), str(tmp_path / "d.c")], check=True)
    got = subprocess.run([str(tmp_path / "d")], check=True, capture_output=True, text=True).stdout
    assert [float(x) for x in got.split()] == [w for _d, _l, w in cases]


def _only_quiet(monkeypatch):
    monkeypatch.setattr(SvM, "on_keys", lambda p: {SvM.QUIET_KEY})
    monkeypatch.setattr(spike3_menu, "video_row_asked", lambda p: False)
    monkeypatch.setattr(spike3_menu, "coop_more_rows", lambda p: [])
    monkeypatch.setattr(spike3_menu, "comp_rows", lambda p: [])


def test_the_row_rides_when_ticked_and_can_run(monkeypatch, settings):
    _only_quiet(monkeypatch)
    (row,) = spike3_menu.more_rows("x")
    assert row == (MS.QUIET_HOURS, QH.MENU_VALUES, (),
                   {"default": QH.MENU_DEFAULT, "help_text": QH.MENU_HELP, "onoff": True})
    assert QH.MENU_NAMES[QH.MENU_DEFAULT - 1] == "Off"
    assert spike3_menu.more_rows("x", _program()[0]) == [row]
    assert spike3_menu.more_rows("x", _program(clocks=())[0]) == []


def test_a_game_it_cannot_run_on_is_told_and_left_without_the_row(monkeypatch, settings):
    _only_quiet(monkeypatch)
    grown = []
    monkeypatch.setattr(spike3_menu, "grow", lambda raw, wanted: grown.append(wanted))
    told = []
    raw = _program(clocks=())[0]
    reader = SimpleNamespace(read_file_bytes=lambda n: raw)
    monkeypatch.setattr(spike3_modes, "game_program", lambda *a: 1)
    monkeypatch.setattr(spike3_modes, "card_state", lambda r: ("stock", "game"))
    got = spike3_menu.plan("x", reader, "scratch", log=lambda text, *a: told.append(text))
    assert got is None and not grown
    assert any(t.startswith("Quiet hours: ") and "clock was not found" in t for t in told)


def test_the_row_starts_off_the_way_the_runtime_reads_it(monkeypatch):
    """The runtime acts on a stored 1 only, so Off has to be stored as 0."""
    _only_quiet(monkeypatch)
    [(key, values, _names, opts)] = spike3_menu.quiet_rows("x")
    assert (key, values) == (MS.QUIET_HOURS, 2) and opts["onoff"]
    assert opts["default"] - 1 + MS.low_of(opts, values) == 0


def test_a_version_with_no_port_is_told_and_left_without_the_row(monkeypatch, settings):
    _only_quiet(monkeypatch)
    from pinball_decryptor.plugins.stern import clip_variants
    monkeypatch.setattr(clip_variants, "project_title", lambda *a, **k: None)
    grown, told = [], []
    monkeypatch.setattr(spike3_menu, "grow", lambda raw, wanted: grown.append(wanted))
    raw = _program()[0]
    monkeypatch.setattr(spike3_modes, "game_program", lambda *a: 1)
    monkeypatch.setattr(spike3_modes, "card_state", lambda r: ("stock", "game"))
    got = spike3_menu.plan("x", SimpleNamespace(read_file_bytes=lambda n: raw), "scratch",
                           log=lambda text, *a: told.append(text))
    assert got is None and not grown
    assert any(t.startswith("Quiet hours: ") and "does not know this game version" in t for t in told)


def test_the_words_for_the_row():
    left, does = spike3_menu._LEFT[MS.QUIET_HOURS], spike3_menu._DOES[MS.QUIET_HOURS]
    assert left.startswith("Quiet hours: ") and "no room" in left % "no room"
    assert does.startswith("Off by default")


def test_the_card_gets_the_file_from_the_program_it_runs(tmp_path, settings):
    raw, readers = _program()
    Q.save(str(tmp_path), "21:30", "07:00", 5)
    for only in (True, False):
        path = spike3_modes._quiet_cfg(str(tmp_path / "w"), 0x1234, str(tmp_path), raw, only)
        data = open(path, "rb").read()
        assert os.path.basename(path) == "quiet.cfg" and b"\r" not in data
        lines = data.decode().splitlines()
        assert lines[:4] == ["row\t0x1234", "start 1290", "end 420", "level 5"]
        assert ("only" in lines) is only and len([l for l in lines if l.startswith("reader ")]) == len(readers)


def test_quiet_hours_alone_is_enough_to_write():
    """Each place the plan stops because nothing is asked for counts QUIET HOURS, as it does GAME HISTORY."""
    src = inspect.getsource(spike3_modes.plan)
    assert src.count("not history_setting") == src.count("not quiet_setting") >= 4
    assert "quiet_setting" in inspect.signature(spike3_write._plan_modes).parameters
    assert "quiet_setting = menu.live(MS.QUIET_HOURS)" in inspect.getsource(spike3_write)


def test_the_plan_names_a_title_for_quiet_hours_alone(monkeypatch):
    from pinball_decryptor.plugins.stern import spike3_modes as S
    assert S._menu_prof("x", 0) is None
    from pinball_decryptor.plugins.stern import clip_variants
    monkeypatch.setattr(clip_variants, "project_title", lambda p, probe=False: "title")
    assert S._menu_prof("x", 0) is None and S._menu_prof("x", 0, quiet_setting=1) == "title"


def test_the_tab_offers_it_on_spike_3():
    from pinball_decryptor.webui.tabs import svcmenu
    src = inspect.getsource(svcmenu)
    said = src.split('note="Spike 2 cards only."')                   # PAD-2531: RACE YOUR BEST was the last old row to
    assert len(said) == 2 and "(SM.DUEL_KEY, SM.TIMED_KEY) and spike3" in said[0][-120:]     # PAD-2600, PAD-2778: Duel and timed games say so now
    js = open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "svcmenu.js"),
              encoding="utf-8").read()
    assert js.count("<${QuietTimes}") == 2                           # the map's tile, and the list a Spike 3 game shows
