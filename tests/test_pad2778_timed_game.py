"""PAD-2778: TIMED GAME on the start menu - every player gets the same minutes of play.

The clock (tools/spike2_emu/modes/sdk/timed_game.h, between "timed: the pure part" and "timed: end") is compiled and
walked through whole turns here; the card side (the row, timedgame.cfg, the start menu map, the Write) and who leaves a
timed game out (League night, the mode leaderboards) are Python's. The game itself: scripts/proof_pad2778_rig.py."""
import glob
import json
import os
import re

import pytest

from pinball_decryptor.plugins.stern import menu_settings as MS
from pinball_decryptor.plugins.stern import practice_menu as PMn
from pinball_decryptor.plugins.stern import service_menu as SM
from pinball_decryptor.plugins.stern import timed_game as TG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
HEADER = os.path.join(SDK, "timed_game.h")
PORTS = os.path.join(SDK, "ports")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _project(tmp_path, minutes=None, version="1.17.0", card="godzilla_pro-1_17_0_spike2.Release.8G.sdcard.raw"):
    p = tmp_path / "Extract"
    p.mkdir(exist_ok=True)
    (p / ".extract_source.json").write_text(json.dumps({"input_path": str(tmp_path / card), "input_name": card,
                                                        "card_version": version}), encoding="utf-8")
    if minutes:
        SM.save(str(p), {"on": [TG.KEY], "values": {TG.KEY: TG.row_default(minutes)}})
    return str(p)


CLOCK = r"""
#include <stdio.h>
#define pm_snprintf snprintf
@PURE@
static struct tmg_clock c;
static struct tmg_now g = {1, 0, 1, 0, 0};
static unsigned long now = 1000;
static int ups;
static void go(unsigned long ms) { unsigned long e = now + ms; while (now < e) { now += 50; ups += tmg_clock_step(&c, &g, now); } }
static void show(const char *what) { char w[24]; tmg_words(w, sizeof w, c.left[g.player]);
    printf("%s|%d|%lu|%s|%d|%u\n", what, c.st, c.left[g.player] / 1000, w, ups, tmg_save_wanted(&c, 0, now)); }
int main(void)
{
    tmg_clock_begin(&c, tmg_minutes_of(2), &g, now);
    go(30000); show("in the lane");                 /* a ball left in the lane costs nothing */
    g.lane = 0; g.balls = 1; go(20000); show("played 20 s");
    g.saves++; g.lane = 0; go(50); g.lane = 1; g.balls = 0; go(15000); show("given back");
    g.lane = 0; g.balls = 1; go(10000); show("played 10 more");
    g.balls = 3; g.saves++; go(5000); show("one of three balls saved");        /* a multiball: the clock runs on */
    g.balls = 1; go(1000);
    g.balls = 0; go(4000); show("no ball in play");
    g.balls = 1; printf("tilt %d\n", tmg_ball_over(&c, now)); go(900);
    g.turns++; g.lane = 1; g.balls = 0; go(6000); show("shoots again");
    g.lane = 0; g.balls = 1; go(200000); show("past the end");
    printf("drain %d\n", tmg_ball_over(&c, now));
    g.player = 2; g.turns++; g.lane = 1; g.balls = 0; go(9000); show("player 2");
    now += 60000; g.lane = 0; g.balls = 1; go(50); now += 9000; go(50); show("a stall eats no time");
    printf("minutes %u %u %u %u %u\n", tmg_minutes_of(0), tmg_minutes_of(1), tmg_minutes_of(2), tmg_minutes_of(15), tmg_minutes_of(16));
    c.left[2] = 30000; printf("save %u %u %u\n", tmg_save_wanted(&c, 0, now), tmg_save_wanted(&c, now + 20000, now), tmg_save_wanted(&c, now + 3000, now));
    return 0;
}
"""


def test_the_clock_through_two_turns(tmp_path):
    from tests import test_spike2_mode_roster as R
    R._cc()
    src = _read(HEADER)
    pure = src[src.index("#define TMG_MIN "):src.index("/* timed: end */")]
    out = R._host_run(tmp_path, CLOCK.replace("@PURE@", pure)).splitlines()
    got = {ln.split("|")[0]: ln.split("|")[1:] for ln in out if "|" in ln}
    turn, serve, play = "1", "2", "3"
    assert got["in the lane"] == [turn, "120", "TIME 2:00", "0", "0"]
    st, left, words, ups, save = got["played 20 s"]
    assert st == play and 99 <= int(left) <= 101 and ups == "0" and int(save) in (100, 101)
    assert got["given back"][0] == serve and abs(int(got["given back"][1]) - int(left)) <= 1     # the clock waited
    assert got["given back"][4] == "0"                                         # no save is asked for while it waits
    assert abs(int(got["played 10 more"][1]) - 90) <= 1
    assert got["one of three balls saved"][0] == play and abs(int(got["one of three balls saved"][1]) - 85) <= 1
    assert abs(int(got["no ball in play"][1]) - 84) <= 1
    assert "tilt 1" in out                                                     # time left: the same player again
    assert got["shoots again"][0] == turn and abs(int(got["shoots again"][1]) - 84) <= 1
    assert got["past the end"] == [play, "0", "LAST BALL", "1", "0"]           # once up, and no save any more
    assert "drain 0" in out                                                    # ... so this drain ends the turn
    assert got["player 2"][:3] == [turn, "120", "TIME 2:00"]
    assert int(got["a stall eats no time"][1]) >= 118
    assert "minutes 5 5 2 15 5" in out
    assert "save 30 0 30" in out                                               # never past the player's own time


def test_the_runtime_and_the_app_agree():
    src = _read(HEADER)
    num = {k: int(v) for k, v in re.findall(r"#define (TMG_MIN|TMG_MAX|TMG_START) (\d+)u", src)}
    assert num == {"TMG_MIN": TG.MIN_MINUTES, "TMG_MAX": TG.MAX_MINUTES, "TMG_START": TG.START_MINUTES} == {
        "TMG_MIN": 2, "TMG_MAX": 15, "TMG_START": 5}
    for word in ("row ", "minutes ", "left ", "right ", "action ", "caption ", "table ", "ball "):
        assert '"%s"' % word in src or '"%s' % word in src, word


def test_the_row_and_its_file(tmp_path):
    assert len(TG.MENU_HELP) <= 63 and TG.MENU_VALUES == 14
    assert TG.KEY in MS.SETTINGS and TG.KEY in SM.TICK_KEYS
    assert [TG.row_default(m) for m in (2, 5, 15, 99)] == [1, 4, 14, 4]
    p = _project(tmp_path)
    assert not TG.wanted(p) and TG.load_minutes(p) == 5 and not TG.on_card(p)
    p = _project(tmp_path, 7)
    assert TG.wanted(p) and TG.load_minutes(p) == 7 and TG.on_card(p)
    row = next(r for r in SM.wanted(p) if r[0] == TG.KEY)
    assert row[1] == 14 and row[3]["default"] == TG.row_default(7) == 6
    text = TG.cfg_text(0x1234, 7, [11, 12, None], 88, (0x6b07b4, 1255))
    assert text.splitlines()[1:] == ["row 0x00001234", "minutes 7", "left 11", "right 12", "caption 88",
                                     "table 0x006b07b4", "ball 1255"]
    assert TG.cfg_text(0, 99).splitlines()[1:] == ["row 0x00000000", "minutes 5"]


def test_a_timed_game_alone_is_something_to_write(tmp_path):
    """The emulator proof's first Write was refused: nothing but the timed game had been asked for."""
    from pinball_decryptor.plugins.stern import engine as E
    assert not E._start_menu_due(_project(tmp_path))
    assert E._start_menu_due(_project(tmp_path, 5))


def _kinds(tree):
    return [n["kind"] for _p, n in PMn._walk(tree)]


def test_the_start_menu_map(tmp_path):
    p = _project(tmp_path)
    assert "timed" not in _kinds(PMn.load(p))                                  # off: not on the menu
    p = _project(tmp_path, 5)
    node = PMn.timed_node()
    PMn.save(p, [{"name": "PLAY TYPES", "kind": "folder", "items": [node]}], [], from_map=True)
    tree = PMn.load(p)
    assert _kinds(tree).count("timed") == 1
    assert "timed" in _kinds(PMn.without_timed(tree) + [node]) and _kinds(PMn.without_timed(tree)) == []    # nor an empty folder


def test_who_can_have_one():
    """Every Spike 2 port but D&D LE 1.00 (superseded by 1.11): it has no site for the change of player."""
    from pinball_decryptor.plugins.stern import mode_project as MP
    spike2, refused = 0, []
    for path in sorted(glob.glob(os.path.join(PORTS, "*.port"))):
        text = _read(path)
        if re.search(r"^arch\s+a64", text, re.M):
            continue
        spike2 += 1
        if not TG.port_ready(MP.read_port(path)):
            refused.append(os.path.basename(path)[:-5])
    assert spike2 >= 81 and refused in ([], ["dungeons_and_dragons_le-1.00"]), refused

    class _M:
        key, _era = "stern", "spike2"
    assert TG.offered(_M)
    _M._era = "spike3"
    assert not TG.offered(_M)


def test_league_night_and_the_leaderboards_leave_it_out():
    from pinball_decryptor.core import league
    from pinball_decryptor.plugins.stern import score_feed as SF
    assert "timed" in league.OTHER_GAMES
    assert '"timed games do not count"' in _read(os.path.join(ROOT, "pinball_decryptor", "mode_board_server.py"))
    for fields in (SF.contract("http://10.0.0.7:9000/s")["fields"], [{"name": n} for n, _t, _w in SF.LIVE_FIELDS]):
        names = [f["name"] for f in fields]
        assert "minutes" in names and "game_type" in names


def test_every_way_onto_a_card_carries_the_file():
    for path in (("tools", "spike2_emu", "modes", "cardmodes.sh"), ("tools", "spike2_emu", "modes", "tryit.sh"),
                 ("tools", "spike2_emu", "mode_install.py"), ("pinball_decryptor", "plugins", "stern", "mode_write.py")):
        assert TG.CFG_NAME in _read(os.path.join(ROOT, *path)) or "timed_game" in _read(os.path.join(ROOT, *path)), path
    for name in ("build_linux.sh", "build_macos.sh"):
        assert "plugins.stern.timed_game" in _read(os.path.join(ROOT, "installer", name))


def test_opening_play_options_shows_the_timed_game_card():
    """Play options refreshes its cards by name when it opens: the timed game's is one of them."""
    import inspect

    from pinball_decryptor.webui.tabs import playopts
    assert '"_publish_timed"' in inspect.getsource(playopts)


def test_arming_does_not_ask_for_players():
    """At power-up no game is on, so the player count is 0: D&D, King Kong, X-Men and Bond 60th, which end a turn by the
    change of player, were switched off for it. Arming asks only what the build names."""
    import pathlib
    src = (pathlib.Path(__file__).parents[1] / "tools/spike2_emu/modes/sdk/timed_game.h").read_text(encoding="utf-8")
    arm = src[src.index("static void tmg_arm(void)"):]
    assert "chg_change_hook()" in arm and "chg_change_ready" not in arm and "pm_players" not in arm


def test_the_hold_and_the_words_on_the_machine():
    """D&D's flippers choose a character while the first ball waits: they step only the practice modes, and both held a
    second pick TIMED GAME. On a start menu PAD letters, its heading is its own, not PRACTICE."""
    src = _read(os.path.join("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c"))
    tick = src[src.index("static void msel_ball_tick(void)\n{"):]
    tick = tick[:tick.index("\n}\n")]
    assert "msel_step(mpk.at, w, msel_pick_modes())" in tick and "tmg_on_line() && msel_both_held(" in tick
    assert 'stock == FRAME_TIMED_STOCK ? "TIMED GAME"' in src
    # its character select covers the BALL line: the title there says the pick, and gets its own words back
    say = src[src.index("static void msel_pick_say(void)\n{"):src.index("static int msel_both_held(")]
    assert "tmg_sign(mpk.at > msel_pick_modes() ? w : 0)" in say and "tmg_sign(0)" in say
    # the launch took the pick: the ball is out already, so the clock does not wait for another launch
    assert "tmg_begin(how, mpk.lane_was > 0);" in src
    assert "if (out) tmg.c.lane_was = 1;" in _read(HEADER)
