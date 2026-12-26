"""PAD-2461: Race your best. The comparing and the saving (the runtime's own C), the row, race.cfg and its font."""
import ctypes
import inspect
import os
import re
import shutil
import subprocess

import pytest

from pinball_decryptor.plugins.stern import engine as E
from pinball_decryptor.plugins.stern import gfx_set, menu_settings as MS
from pinball_decryptor.plugins.stern import mode_write as MW
from pinball_decryptor.plugins.stern import race_best as RB
from pinball_decryptor.plugins.stern import service_menu as SM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RT = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

HARNESS = r"""
static struct race_run g, best;
void t_clear(int which) { race_clear(which ? &best : &g); }
void t_note(int which, unsigned ball, unsigned ms, uint64_t s) { race_note(which ? &best : &g, ball, ms, s); }
uint64_t t_at(unsigned ball, unsigned ms) { return race_best_at(&best, ball, ms); }
uint64_t t_end(unsigned ball) { return race_best_end(&best, ball); }
uint64_t t_final(void) { return best.final; }
unsigned t_balls(void) { return best.balls; }
unsigned t_room(void) { return RACE_FILE_MAX; }
unsigned t_pack(unsigned char *out) { return race_pack(&best, out); }
int t_unpack(const unsigned char *in, unsigned n) { return race_unpack(in, n, &best); }
int t_restarted(unsigned was, unsigned p, unsigned ball, uint64_t had, uint64_t has)
{ return race_restarted(was, p, ball, had, has); }
unsigned t_idle(unsigned p, unsigned mask, unsigned busy) { return race_idle(p, mask, busy); }
unsigned t_top(const uint64_t *s, unsigned n, unsigned skip) { return race_top(s, n, skip); }
"""


def _rt():
    with open(RT, encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc or os.name == "nt":
        pytest.skip("needs a C compiler")
    src = _rt()
    a = src.index("/* race: the pure part")
    d = tmp_path_factory.mktemp("race")
    (d / "t.c").write_text("#include <stdint.h>\n" + src[a:src.index("/* race: end */", a)] + HARNESS, encoding="utf-8")
    subprocess.run([cc, "-O1", "-Wall", "-Werror", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-shared",
                    "-fPIC", "-o", str(d / "t.so"), str(d / "t.c")], check=True)
    so = ctypes.CDLL(str(d / "t.so"))
    for n in ("t_at", "t_end", "t_final"):
        getattr(so, n).restype = ctypes.c_uint64
    so.t_note.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint64]
    so.t_restarted.argtypes = [ctypes.c_uint] * 3 + [ctypes.c_uint64] * 2
    so.t_clear(0), so.t_clear(1)
    return so


def _best(lib):
    """Ball 1: 100 after 5 s, 300 after 12 s, over at 14 s with 400. Ball 2: 1000 at once, over at 3 s."""
    lib.t_clear(1)
    for ball, ms, s in ((1, 0, 10), (1, 5000, 100), (1, 12000, 300), (1, 14000, 400), (2, 0, 1000), (2, 3000, 1000)):
        lib.t_note(1, ball, ms, s)


def test_the_best_game_is_read_at_the_same_ball_and_time(lib):
    _best(lib)
    assert [lib.t_at(1, ms) for ms in (0, 4999, 5000, 9000, 12000, 13999)] == [10, 10, 100, 100, 300, 300]
    assert lib.t_at(1, 14000) == lib.t_at(1, 60000) == 400          # the best's ball was over by then: its total
    assert lib.t_at(2, 0) == 1000 and lib.t_at(3, 0) == lib.t_at(9, 5) == 1000      # past its last ball: its final
    assert [lib.t_end(b) for b in (0, 1, 2, 3)] == [0, 400, 1000, 1000]
    assert lib.t_at(0, 0) == 0


def test_a_ball_with_no_points_and_a_very_long_one(lib):
    lib.t_clear(1)
    lib.t_note(1, 1, 0, 500)
    lib.t_note(1, 3, 0, 700)                                        # ball 2 went by unseen
    assert (lib.t_end(1), lib.t_end(2), lib.t_end(3)) == (500, 500, 700)
    for ms in range(0, 30 * 60000, 1000):
        lib.t_note(1, 4, ms, 1000 + ms)
    assert lib.t_final() == 1000 + 30 * 60000 - 1000
    assert lib.t_at(4, 25 * 60000) == lib.t_at(4, 20 * 60000 - 1)   # past the samples the last one holds
    lib.t_note(1, 11, 0, 5), lib.t_note(1, 0, 0, 5)                 # no such ball: nothing
    assert lib.t_balls() == 4


def test_the_saved_game_comes_back_and_a_damaged_one_does_not(lib):
    _best(lib)
    lib.t_note(1, 2, 9000, 2 ** 40)
    out = (ctypes.c_ubyte * lib.t_room())()
    n = lib.t_pack(out)
    raw = bytes(out[:n])
    lib.t_clear(1)
    assert lib.t_unpack(raw, n) == 1
    assert (lib.t_final(), lib.t_balls(), lib.t_at(1, 5000)) == (2 ** 40, 2, 100)
    for i in (0, 9, 20, 30, n - 1):
        bad = raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1:]
        assert lib.t_unpack(bad, n) == 0 and lib.t_final() == 0
    for cut in (0, 1, 27, 28, n - 1):
        assert lib.t_unpack(raw[:cut], cut) == 0


def test_the_largest_game_fits_the_file(lib):
    lib.t_clear(1)
    for ball in range(1, 11):
        for ms in range(0, 21 * 60000, 5000):
            lib.t_note(1, ball, ms, ball * 10 ** 9 + ms)
    out = (ctypes.c_ubyte * lib.t_room())()
    n = lib.t_pack(out)
    assert n == lib.t_room() and lib.t_unpack(bytes(out), n) == 1


def test_a_new_game_is_told_from_the_next_ball(lib):
    assert not lib.t_restarted(1, 1, 2, 500, 500)                   # the next ball
    assert not lib.t_restarted(2, 1, 2, 500, 500)                   # an extra ball
    assert not lib.t_restarted(1, 2, 1, 0, 0)                       # player 2's first ball
    assert not lib.t_restarted(1, 1, 1, 500, 500)                   # ball 1 again: an extra ball
    assert lib.t_restarted(1, 1, 1, 500, 0) and lib.t_restarted(3, 1, 1, 0, 0)


def test_whose_score_may_become_the_best(lib):
    s = (ctypes.c_uint64 * 4)(100, 900, 300, 5000)
    assert lib.t_top(s, 3, 0) == 2                                  # player 4 is not in this game
    assert lib.t_top(s, 3, 1 << 2) == 3                             # player 2 has a handicap
    assert lib.t_top((ctypes.c_uint64 * 4)(), 4, 0) == 0


def test_the_row():
    assert RB.KEY == MS.RACE_BEST == SM.RACE_KEY == E._RaceBestMenu.KEY and RB.KEY in SM.TICK_KEYS
    assert MS.SETTINGS[RB.KEY][1:3] == ("RACE YOUR BEST", "Race Your Best") and RB.KEY in MS.NOT_START_MENU
    assert len(RB.MENU_HELP) <= 63 and RB.MENU_NAMES[RB.MENU_DEFAULT - 1] == "Off"
    _k, count, _n, opts = E._RaceBestMenu(lambda *a: None).wanted()
    assert count == 2 and opts["onoff"] and opts["default"] == 1


def test_race_cfg_is_what_the_runtime_reads():
    text = RB.cfg_text(0x1234, "godzilla_le", ["players 0x00001000 0x00001004", "type 7 challenge", "start 3"])
    src = _rt()
    arm = src[src.index("static void race_arm(void)\n"):]
    arm = arm[:arm.index("\n}\n")]
    words = {ln.split()[0] for ln in text.splitlines() if not ln.startswith("#")}
    assert words == {"row", "gfx", "title", "players", "type", "start"}
    assert all('str_starts(l, "%s ")' % w in arm for w in words) and 'str_eq(l, "only")' in arm
    assert "row 0x00001234\n" in text and "gfx race.padgfx\n" in text and text.endswith("\n")


def test_the_letters_cover_every_word_the_runtime_says(tmp_path):
    src = _rt()
    part = src[src.index("PAD-2461: RACE YOUR BEST ---"):src.index("static void race_arm(void)\n{")]
    part = re.sub(r'\bsay\((?:"[^"]*"|[^;"])*\);', "", part)                    # the log may use any letter
    shown = re.findall(r'(?:race\.(?:top|big|low)\W[^;]*?|race_whose[^;]*?|race_diff[^;]*?)((?:"[^"]*"[^;"]*)+);', part)
    said = "".join(re.sub(r"%\w+", "", w) for s in shown for w in re.findall(r'"([^"]*)"', s))
    assert "NEW BEST GAME" in said and not set(said) - set(RB.CHARS)
    path = tmp_path / RB.FONT_NAME
    RB.write_font(str(path))
    assert path.stat().st_size < 2 << 20 and path.read_bytes()[:4] == gfx_set.MAGIC[:4]


def test_a_game_that_cannot_be_followed_is_said(monkeypatch):
    with pytest.raises(ValueError, match="does not know this title"):
        RB.facts(b"", None)
    said = []
    monkeypatch.setattr(E, "_game_program_path", lambda r, c: ("", None))
    assert E._race_best_job(None, "", lambda: False, lambda m, *a: said.append(m)) is None
    assert "RACE YOUR BEST could not be added to the operator menu (the game's program was not found" in said[0]


def test_the_card_gets_the_settings_and_the_letters(tmp_path, monkeypatch):
    class Setting:
        live, where = 0x2000, "GAME ADJUSTMENTS"

    menu = E._RaceBestMenu(lambda *a: None, ("jaws", ["players 0x1 0x2"]))
    menu.setting = Setting
    cfg = E._race_best_cfg(menu, str(tmp_path), lambda *a: None)
    assert sorted(os.listdir(tmp_path)) == [RB.CFG_NAME, RB.FONT_NAME] and "title jaws\n" in open(cfg).read()
    assert "race_file" in MW.ModePlan.__dataclass_fields__
    monkeypatch.setattr(RB, "write_font", lambda p: (_ for _ in ()).throw(RuntimeError("no face")))
    said = []
    assert E._race_best_cfg(menu, str(tmp_path), lambda m, *a: said.append(m)) == "" and "no face" in said[0]


def test_every_copier_knows_the_files():
    for rel in ("modes/cardmodes.sh", "modes/tryit.sh"):
        with open(os.path.join(ROOT, "tools", "spike2_emu", rel), encoding="utf-8") as f:
            text = f.read()
        assert "race.cfg" in text and text.count("race.cfg") >= text.count('"$DUMP"/quiet.cfg')
    with open(os.path.join(ROOT, "tools", "spike2_emu", "mode_install.py"), encoding="utf-8") as f:
        text = f.read()
    assert text.count('"race.cfg"') == 2 and '"race.padgfx"' in text


def test_the_emulator_runs_a_card_with_nothing_but_the_row():
    """cardmodes.sh counted race.cfg but its last check did not ask: such a card booted without its runtime."""
    sh = open(os.path.join(ROOT, "tools", "spike2_emu", "modes", "cardmodes.sh"), encoding="utf-8").read()
    gate = next(ln for ln in sh.splitlines() if ln.startswith('if [ ! -f "$S/game.port" ]'))
    missing = [v for v in re.findall(r"^([A-Z]+)=0$", sh, re.M) if '"$%s" = 0' % v not in gate]
    assert "RACEROW" in gate and not missing


def test_the_best_is_kept_across_a_game_update():
    from pinball_decryptor.plugins.stern import race_best
    assert "return prof.game_dir, " in inspect.getsource(race_best.facts)      # not the key, which has the version


def test_a_game_is_over_when_the_title_leaves_its_player_standing(lib):
    """Elvira 3 keeps player 1, ball 3 through attract: only bit 0x10 of its mode mask says the game is over."""
    assert lib.t_idle(1, 0, 0x210) == 0
    assert lib.t_idle(1, 0x200, 0x210) == 0            # tilted: still a game
    assert lib.t_idle(1, 0x204, 0x210) == 0
    assert 0 < lib.t_idle(1, 0x10, 0x210) < 1000       # over, before anyone can press Start again
    assert lib.t_idle(1, 0x98, 0x210) == lib.t_idle(0, 0x10, 0x210) == lib.t_idle(1, 0x10, 0x210)
    assert lib.t_idle(0, 0, 0x210) == 3000             # nobody up, and nothing else said
    assert lib.t_idle(1, 0x10, 0) == 0                 # a port that does not know the bits
