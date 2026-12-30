"""PAD-2743: the Ball save block with its light, grace, limit, restart and stop, on each maker's runtime (stand-in games)."""
import json
import os
import re
import shutil
import subprocess
import types

import pytest

from pinball_decryptor.core import ball_save as BS
from tests.test_pad2039_spooky_blocks import MODES, RM, _Game, _Item, _load, _Mode  # noqa: F401
from tests.test_pad2039_spooky_blocks import mk, proof  # noqa: F401  (fixtures)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FULL = dict(op="ball_save", seconds=10, flash_ms=3000, grace_ms=2000, launch="auto", again="restart", max_saves=0, insert="")


def full(**more):
    return dict(FULL, **more)


# ------------------------------------------------------------------------------------------------ the shared part
@pytest.mark.parametrize("names, light", [
    (["x", "SHOOT_AGAIN", "BALL_SAVE_LEFT"], ["SHOOT_AGAIN"]), (["BLEED_AGAIN", "BALL_SAVE_LEFT"], ["BLEED_AGAIN"]),
    (["shoot_again", "shoot_again_lower", "left_outlane_ballsave"], ["shoot_again", "shoot_again_lower"]),
    (["InsertSaveLight"], ["InsertSaveLight"]), (["BALL_SAVE", "KICKBACK"], ["BALL_SAVE"]), (["lp_shoot_again"], ["lp_shoot_again"]),
    (["shootAgainSegment0a", "shootAgainRGBLeft"], ["shootAgainRGBLeft"]), (["MAGNET SAVE ARROW", "SAVE_NEWT_MB"], [])])
def test_the_games_own_ball_save_light_is_found_by_name(names, light):
    assert BS.inserts(names) == light


def test_a_plain_block_is_the_plain_save_and_a_full_one_says_it_all(mk):
    P = mk.spk().pb()
    port = {"lamp_ids": {"a": 1, "shoot_again": 7}, "addr": {}, "title": "x"}
    prog = P.jb().normalize({"scripts": []})
    cfg = P._Cfg(prog, port, [])
    assert cfg.stmt({"op": "ball_save", "seconds": 15}) == "save 15"
    assert cfg.stmt(full()) == "saver 10 3000 2000 0 0 0 1 7"
    assert cfg.stmt(full(launch="manual", again="keep", max_saves=2, insert="a")) == "saver 10 3000 2000 1 1 2 1 1"
    assert cfg.stmt(full(insert="none")) == "saver 10 3000 2000 0 0 0 0"
    assert cfg.stmt({"op": "ball_save_stop"}) == "saveoff" and cfg.cond({"k": "ball_save_on"}) == "saveon"
    assert cfg.hat({"kind": "ball_saved", "when": "any"}) == "saved 2"


def _to_c(brand, *blocks):
    if brand == "stern":
        from pinball_decryptor.plugins.stern import block_modes as BM
    else:
        from pinball_decryptor.plugins.jjp import block_modes as BM
    prog = BM.normalize({"name": "X", "seconds": 30, "scripts": [{"hat": {"kind": "mode_start"}, "do": list(blocks)}]})
    return (BM.to_c if brand == "stern" else BM.to_cpp)(prog, "x")


@pytest.mark.parametrize("brand, old, new, stop", [
    ("stern", "pm_ball_save(15u)", "pm_ball_saver(", "pm_ball_saver_stop()"),
    ("jjp", "jm_ball_save(15)", "jm_ball_saver(", "jm_ball_saver_stop()")])
def test_the_c_of_a_plain_block_is_what_it_was_and_a_full_one_is_the_new_save(brand, old, new, stop):
    plain = _to_c(brand, {"op": "ball_save", "seconds": 15})
    assert old in plain and "ball_saver" not in plain
    c = _to_c(brand, full(insert="none", launch="manual", max_saves=2), {"op": "ball_save_stop"})
    assert new in c and stop in c and '"none"' in c and "ball_save(" not in c


def test_the_page_says_a_ball_save_in_the_same_words(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    src = open(os.path.join(REPO, "pinball_decryptor", "webui", "static", "js", "tabs", "modes_views.js"), encoding="utf-8").read()
    fn = re.search(r"^export (function ballSaveWords\(b\) \{.*?^\})", src, re.M | re.S).group(1)
    blocks = [{"op": "ball_save", "seconds": 15}, full(), full(insert="none", max_saves=1), full(flash_ms=0, grace_ms=0),
              full(insert="LEFT SAVE", launch="manual", again="keep", max_saves=3, flash_ms=2500)]
    js = tmp_path / "w.js"
    js.write_text(fn + "\nconsole.log(JSON.stringify(%s.map(ballSaveWords)));" % json.dumps(blocks), encoding="utf-8")
    said = json.loads(subprocess.run([node, str(js)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert said == [BS.words(b) for b in blocks]


def test_pb_a_game_with_no_launch_button_gives_its_flippers():
    import sys
    sys.path.insert(0, os.path.join(REPO, "tools", "pb_modes"))
    import mkpbmodes as M
    port = {"coil_ids": {"AUTO_LAUNCH": 4}, "switch_ids": {"shooter_lane": 9, "left_button": 1, "right_button": 2}}
    assert "launch 4 9 -1 1 2" in M.ball_lines(port)
    port["switch_ids"]["launch_button"] = 5
    assert "launch 4 9 5" in M.ball_lines(port)


# ------------------------------------------------------------------------------------------------ P-ROC
@pytest.fixture
def proc(mk, tmp_path, monkeypatch):
    """play(blocks at the mode's start, more scripts) -> an object to run the runtime on a stand-in game with."""
    port = mk.load_port(RM)
    spk = mk.spk()
    pm = _load("pad_padmodes_proc_t2743", os.path.join(MODES, "proc", "padmodes_proc.py"))
    pbk = pm.PBK
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    log = []

    def play(do, more=(), own=0):
        prog = spk.jb().normalize({"scripts": [{"hat": {"kind": "mode_start"}, "do": do}] + list(more)})
        text = "\n".join(spk.blk_lines(prog, port, []))
        game = _Game(port)
        save = types.SimpleNamespace(left=own * 1.0, sets=[])
        host = pbk.Host(types.SimpleNamespace(game=game), {
            "log": log.append, "award": lambda *a: log.append("score"), "item": pm._item, "priority": 1, "balls": lambda g: 1, "player": lambda g: 1,
            "running": lambda *a: [], "side": lambda g: 1, "save_left": lambda g: int(save.left + 0.99),
            "save_set": lambda g, s: (save.sets.append(s), setattr(save, "left", s * 1.0))})
        host.in_game = lambda: 1
        host.balls = lambda: 1
        m = {"name": "M", "file": "m", "blocks": pbk.Program(text), "running": True, "clock": 0, "seconds": 0}
        b = pbk.Player(host, [m])

        def wait(secs):
            seen = []
            end = clock[0] + secs - 1e-6
            while clock[0] < end:
                clock[0] += 0.05
                save.left = max(0.0, save.left - 0.05)
                b.tick()
                seen.append(game.LEDs.on.get("shootAgainRGBLeft"))
            return seen
        b.hat(m, "start")
        return types.SimpleNamespace(b=b, m=m, game=game, save=save, wait=wait, log=log)
    return play


def test_proc_natural_end_lit_blinking_dark_then_given_back(proc):
    p = proc([full()])
    assert set(p.wait(6.9)) == {"ffffff"}
    assert p.b.saver.lit() and p.save.left > 4
    assert set(p.wait(3.0)) == {"ffffff", "000000"}                 # it blinks
    p.wait(0.2)
    assert not p.b.saver.lit() and set(p.wait(1.5)) == {"000000"} and p.save.left > 0      # the grace: dark, and it saves
    p.wait(0.5)
    assert p.game.LEDs.on == {} and p.save.left == 0 and not p.b.saver.on
    assert "ball save of M over (its time is up): 0 saved" in p.log


def test_proc_counts_the_saves_and_stops_at_its_limit(proc):
    p = proc([full(max_saves=2)], [{"hat": {"kind": "ball_saved", "when": "any"}, "do": [
        {"op": "score", "points": {"k": "num", "v": 5}}]}])
    p.wait(1)
    p.save.left = 0                                                 # procgame's own save ends with the one ball it saved
    p.b.ball_saved()
    assert p.save.left > 10 and p.b.saver.on
    p.b.ball_saved()
    assert not p.b.saver.on and p.save.left == 0 and p.game.LEDs.on == {}
    assert p.log.count("score") == 2 and "ball save of M over (its limit is reached): 2 saved" in p.log


def test_proc_stop_flashes_it_out_and_keeps_the_grace(proc):
    p = proc([full(seconds=60)])
    p.wait(5)
    p.b.saver.stop(p.m)
    assert set(p.wait(2.9)) == {"ffffff", "000000"} and p.b.saver.lit()
    p.wait(1.5)
    assert not p.b.saver.lit() and p.b.saver.on and p.save.left > 0
    p.wait(1)
    assert not p.b.saver.on and p.save.left == 0


@pytest.mark.parametrize("again, left", [("restart", 5), ("keep", 28)])
def test_proc_a_second_one_starts_over_or_lets_it_run(proc, again, left):
    p = proc([full(seconds=30)])
    p.wait(2)
    p.b.stmt(p.m, p.m["blocks"].scripts[0][1][0][:1] + (5, 3000, 2000, 0, int(again == "keep"), 0, []))
    assert abs(p.b.saver.end - 1000 - 2 - left) < 0.2


def test_proc_never_cuts_short_the_games_own_save(proc):
    p = proc([full(seconds=3, flash_ms=0, grace_ms=0)], own=20)
    assert p.save.sets == []                                        # its own runs longer: left alone
    p.wait(3.2)
    assert not p.b.saver.on and 16 < p.save.left <= 17


def test_proc_the_balls_end_forgets_it(proc):
    p = proc([full()])
    p.b.ball_end()
    assert not p.b.saver.on and p.game.LEDs.on == {}


# ------------------------------------------------------------------------------------------------ Godot and Unity
from tests.test_pad2039_spooky_blocks import GODOT_DIR, godot, standin  # noqa: E402,F401

STORY = ("A save? wait:3 lose wait:3 lose wait:2 save? "      # a switch takes 2.5 s; saved in the light, in the grace; its end
         "B lose save? "                                       # at most one, the player's launch
         "C D save? wait:1 save? wait:2 save? "                # keep, then the stop: it flashes, then its grace
         "saver:30 A wait:9 save? "                            # a longer save of the game's own goes on
         "saver:0 A saver:0 lose").split()


def _story(mk, tmp_path, label):
    PV = _load("pad_proof_pad2743_t", os.path.join(MODES, "proc", "proof_pad2743.py"))
    PS = _load("pad_proof_spkblocks_t2743", os.path.join(MODES, "proc", "proof_spkblocks.py"))
    port = mk.load_port(label)
    assert PV.main(label, str(tmp_path / label)) == 0
    sp = PS.spots(port)
    return PV, port, tmp_path / label / "pad" / "modes", [sp.get(w, w) for w in STORY]


def _told(PV, out):
    lines = [ln.strip() for ln in out.splitlines()]
    assert not [e for e in PV.EXPECT if not any(e in ln for ln in lines)], out
    seen = [ln for ln in lines if ln.startswith("SAVER ")]
    left = [float(ln.split()[1]) for ln in seen]
    held = [bool(ln.split("lamps")[1].strip()) for ln in seen]
    assert 7.4 <= left[0] <= 7.6 and held[0]              # 2.5 s into 8 + 2 of grace
    assert left[1] == 0 and not held[1], out              # over, the lamp given back
    assert left[2] == 0 and "the ball is the player's to launch" in lines and not held[2]
    assert 2.4 <= left[3] <= 2.6 and held[3]              # 2.5 s after the stop: 3 s of light and 2 of grace
    assert 1.4 <= left[4] <= 1.6 and held[4]              # the grace: ours still, held dark
    assert left[5] == 0 and not held[5]
    assert 18 < left[6] < 19 and not held[6], out         # the game's own 30 s was never cut short
    assert lines.count("SAV says: a ball was saved") >= 3 and "SAV says: its light is on" in lines
    assert "SAV says: its light is out" in lines
    assert [ln for ln in lines if ln.startswith("GAME lost")] == ["GAME lost the ball"]
    return [ln for ln in lines if ln.startswith(("SAV:", "SAV says", "ball save", "GAME saved", "GAME lost", "the ball"))]


def test_godot_and_unity_play_the_same_saver(mk, tmp_path, godot, standin):  # noqa: F811
    PV, port, modes, story = _story(mk, tmp_path, _label(mk, "godot"))
    (run, path), proj = godot
    got = run(["--headless", "--path", path(str(proj)), "--script", path(os.path.join(GODOT_DIR, "BlocksStandIn.gd")), "--",
               path(os.path.join(GODOT_DIR, "pad_blocks.gd")), path(str(modes)), "none"] + story)
    assert "SCRIPT ERROR" not in got.stdout + got.stderr and "Parse Error" not in got.stdout + got.stderr, got.stdout + got.stderr
    a = _told(PV, got.stdout)
    PV, port, modes, story = _story(mk, tmp_path, _label(mk, "unity"))
    run, path, exe = standin
    got = run("mono '%s' '%s' none %s" % (path(str(exe)), path(str(modes)), " ".join("'%s'" % w for w in story)))
    b = _told(PV, got.stdout)
    strip = lambda ls: [re.sub(r"light [^,]*(, [A-Za-z][\w ]*)*, (at most|no limit)", r"\2", ln) for ln in ls]   # noqa: E731
    assert strip(a) == strip(b)


def _label(mk, engine):
    import glob
    for f in sorted(glob.glob(os.path.join(MODES, "ports", "*.json"))):
        label = os.path.basename(f)[:-5]
        if (mk.load_port(label).get("engine") or "proc") == engine:
            return label
    pytest.skip("no %s port" % engine)


def test_a_procgame_save_counted_in_tenths_is_set_and_read_in_seconds():
    """Rick and Morty's timer counts tenths; written as seconds it reached 100 s, which its display cannot draw: the
    game ended (rig, 2026-12-30)."""
    pm = _load("pad_padmodes_proc_t2743b", os.path.join(MODES, "proc", "padmodes_proc.py"))

    class Tenths:
        timer, mode_begin, on = 150, 0, True
        is_active = lambda self: self.on      # noqa: E731

        def timer_countdown(self):
            self.delay(delay=0.1)

        def start(self, n, secs, now, more):
            self.timer = secs * 10

    class Whole(Tenths):
        def timer_countdown(self):
            self.delay(delay=1)

    game = types.SimpleNamespace(trough=None, ball_save=Tenths())
    assert pm.own_save_left(game) == 15
    pm.own_save_set(game, 22)
    assert game.ball_save.timer == 220 and pm.own_save_left(game) == 22
    pm.own_save_set(game, 120)
    assert game.ball_save.timer == 900
    game.ball_save.timer = 0
    pm.own_save_set(game, 120)
    assert game.ball_save.timer == 900
    game.ball_save = Whole()
    pm.own_save_set(game, 120)
    assert game.ball_save.timer == 120 and pm.own_save_left(game) == 120


def test_the_stern_saves_bookkeeping(tmp_path):
    """The countdown runs into the grace; a raise is another save's; a countdown left standing goes on by the clock, but
    not while the ball is held or being served; the light is lit, blinks, then goes out."""
    from tests import test_spike2_mode_roster as R
    src = R.RUNTIME.read_text(encoding="utf-8")
    lifted = "\n".join(R._lift(src, s) for s in (
        "static void bsv_run(struct bsv_span *s, unsigned d)",
        "static void bsv_follow(struct bsv_span *ours, struct bsv_span *rest, struct bsv_span *last, unsigned c, unsigned g)",
        "static unsigned bsv_clock(unsigned long now, unsigned long *moved, int went, int waits)",
        "static int bsv_light(unsigned left, unsigned flash, unsigned long ms)"))
    out = R._host_run(tmp_path, "#include <stdio.h>\n#define BSV_TPS 62u\n#define BSV_STOOD_MS 500ul\n#define BSV_BLINK_MS 125ul\n"
                      "struct bsv_span { unsigned c, g; };\n" + lifted + r"""
int main(void)
{
    struct bsv_span o = {100, 50}, r = {0, 0}, l = {100, 50};
    bsv_follow(&o, &r, &l, 90, 50); printf("%u %u|", o.c, o.g);          /* 10 ticks went by */
    bsv_follow(&o, &r, &l, 0, 40); printf("%u %u|", o.c, o.g);           /* into the grace */
    o.c = 100; o.g = 50; l.c = 100; l.g = 50;
    bsv_follow(&o, &r, &l, 300, 50); printf("%u %u %u|", o.c, r.c, r.g); /* the game raised it: its own */
    bsv_follow(&o, &r, &l, 290, 50); printf("%u %u|", o.c, r.c);
    bsv_follow(&o, &r, &l, 0, 0); printf("%u %u|", o.c, r.c);            /* the game took it away */
    unsigned long m = 1000;
    printf("%u ", bsv_clock(1400, &m, 0, 0));
    printf("%u ", bsv_clock(2000, &m, 0, 0));                            /* a second of standing */
    printf("%u ", bsv_clock(9000, &m, 0, 1));                            /* held */
    printf("%u %lu ", bsv_clock(9100, &m, 0, 0), m);
    printf("%u|", bsv_clock(9900, &m, 1, 0));                            /* the game counts */
    printf("%d %d %d %d", bsv_light(300, 186, 0), bsv_light(100, 186, 0) != bsv_light(100, 186, 125),
           bsv_light(0, 186, 0), bsv_light(0, 186, 125));
    return 0;
}
""")
    assert out == "90 50|0 40|100 300 50|90 290|0 0|0 62 0 0 9000 0|1 1 -1 -1", out          # -1: the game has it back


def test_a_stern_save_begun_as_the_ball_starts_waits_for_it(tmp_path):
    """The game would fire the new ball and count it as saved: fresh until it is in the lane, or for 8 s at most."""
    from tests import test_spike2_mode_roster as R
    src = R.RUNTIME.read_text(encoding="utf-8")
    out = R._host_run(tmp_path, r"""#include <stdio.h>
#define BSV_ASK_MS 8000ul
static int in = 1, held; static unsigned player = 1, starts, stock_ball_ends; static unsigned long now;
static int pm_event(const char *n) { (void)n; return 5; }
static unsigned event_count(int id) { (void)id; return starts; }
static int pm_in_game(void) { return in; }
static unsigned pm_player(void) { return player; }
static int pm_ball_held(void) { return held; }
static unsigned long pm_ms(void) { return now; }
""" + R._lift(src, "static int bsv_fresh(void)") + r"""
int main(void)
{
    in = 0; printf("%d", bsv_fresh());                                   /* no game */
    in = 1; starts = 1; printf("%d", bsv_fresh());                       /* the ball starts */
    now = 900; held = 1; printf("%d", bsv_fresh());                      /* in the lane */
    now = 3000; held = 0; printf("%d|", bsv_fresh());                    /* launched */
    now = 9000; starts = 2; printf("%d", bsv_fresh());                   /* the same player's next ball */
    now = 16900; printf("%d", bsv_fresh());
    now = 17000; printf("%d|", bsv_fresh());                             /* never seen in the lane */
    player = 2; printf("%d", bsv_fresh());
    return 0;
}
""")
    assert out == "0100|110|1", out
