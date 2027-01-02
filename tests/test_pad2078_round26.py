"""PAD-2078 round 26: the countdown, the time-up sound, the flashing timer, the dark GI, the tiebreaker, one building for
a tournament's losers, names that stay in their boxes, and a battle whose music mode has no music."""
import io
import os
import re
import wave

import pytest

from pinball_decryptor.plugins.stern import battle_build as bb
from pinball_decryptor.plugins.stern import battle_end as BE
from pinball_decryptor.plugins.stern import split_battle as sb
from tests import test_spike2_mode_roster as R
from tests.test_pad2078_split_battle import _fn, _masks, _mode_src, _port, _runtime_src, _wav

PORT = "godzilla_le-1.17.port"


@pytest.fixture
def project(tmp_path, monkeypatch):
    port = _port(PORT)
    monkeypatch.setattr(bb, "game_and_port", lambda _p: ("godzilla_le", port))
    p = tmp_path / "proj"
    p.mkdir()
    sb.set_on(str(p), True)
    return str(p)


def _defaults():
    return sb.defaults("godzilla_le", _port(PORT))


def _lines(cfg, **kw):
    return sb.cfg_text(cfg, _masks(_port(PORT)), **kw).splitlines()


# ---- the settings ---------------------------------------------------------------------------------------------------
def test_what_is_on_from_the_start():
    d = _defaults()
    assert not d["tick"]["on"] and not d["timeup"]["on"] and not d["gi_dark"]          # each is picked by the owner
    assert d["timer"] == {"secs": 5, "color": "#ff2020"}
    assert d["tie"]["on"] and (d["tie"]["min"], d["tie"]["max"]) == (3, 10)
    assert d["tie"]["title"]["words"] == "WHO IS THE KING OF THE MONSTERS?"
    lines = _lines(d)
    assert "timer 5 ff2020" in lines and "tie 1 3000 10000 4000 7000 3000" in lines
    assert "tiesay attack ATTACK" in lines
    assert not [x for x in lines if x.startswith(("tick ", "timeup ", "gidark "))]


def test_another_titles_tiebreaker_does_not_name_godzilla():
    assert sb.clean_tie(None)["title"]["words"] == "WHO WILL BE THE CHAMPION?"


@pytest.mark.parametrize("given,kept", [(0, 1), (1, 1), (15, 15), (40, 15), ("x", 5), (None, 5)])
def test_countdown_seconds(given, kept):
    assert sb.clean_end_sound({"secs": given}, sb.TICK_SOUNDS, secs=True)["secs"] == kept


def test_the_secret_wait_takes_hundredths_and_stays_in_order():
    t = sb.clean_tie({"min": 7.27, "max": 2})
    assert (t["min"], t["max"]) == (7.27, 7.27)
    t = sb.clean_tie({"min": 0, "max": 999})
    assert (t["min"], t["max"]) == sb.TIE_WAIT
    d = _defaults()
    d["tie"].update(min=7.27, max=8.5)
    assert "tie 1 7270 8500 4000 7000 3000" in _lines(d)


def test_the_tiebreakers_words():
    d = _defaults()
    d["tie"]["title"]["words"] = d["tie"]["how"]["words"] = ""                          # empty: not shown
    d["tie"]["attack"]["words"] = "FIGHT"
    d["tie"] = sb.clean_tie(d["tie"])
    lines = _lines(d)
    assert "tie 1 3000 10000 0 0 3000" in lines and "tiesay attack FIGHT" in lines
    assert not [x for x in lines if x.startswith(("tiesay title", "tiesay how"))]
    t = sb.clean_tie({"ready": {"words": ""}, "attack": {"words": " "}})                # these two are never empty
    assert t["ready"]["words"] == "GET READY..." and t["attack"]["words"] == "ATTACK"
    d = _defaults()
    d["tie"]["attack"]["words"] = "FIGHT"
    assert "When you see FIGHT," in sb.tie_words(d, "how")


def test_off_leaves_no_line():
    d = _defaults()
    d["tie"]["on"] = False
    assert not [x for x in _lines(d) if x.startswith("tie")]


def test_files_outside_the_project_are_not_taken():
    for f in ("C:/x.wav", "battle/../x.wav", "battle/x.exe"):
        assert sb.clean_end_sound({"file": f}, sb.TICK_SOUNDS)["file"] == ""
        assert sb.clean_tie({"title": {"font": f}})["title"]["font"] == "impact"


# ---- the sounds and the pictures ------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", sorted({k for k, _l in sb.TICK_SOUNDS + sb.TIMEUP_SOUNDS}))
def test_each_built_in_sound_is_heard(key):
    import numpy as np
    with wave.open(io.BytesIO(BE.sound_wav(key))) as w:
        secs = w.getnframes() / w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), "<i2")
    assert 0.03 < secs <= 4 and 8000 < abs(pcm.astype(int)).max() < 32767


def test_a_countdown_sound_is_over_before_the_next(project, tmp_path):
    """The game skips a call that is still sounding: a longer one would drop every second tick."""
    _wav(tmp_path / "long.wav", 3)
    d = sb.load(project, "godzilla_le", _port(PORT))
    d["tick"].update(on=True, file=sb.store_file(project, str(tmp_path / "long.wav"), "tick"))
    for k, _l in sb.TICK_SOUNDS:
        for f in (d["tick"]["file"], ""):
            d["tick"].update(sound=k, file=f)
            with wave.open(io.BytesIO(BE.sound_bytes(project, d, "tick"))) as w:
                assert w.getnframes() / w.getframerate() < 1.0


def test_the_build_carries_what_was_picked(project):
    assert bb.refresh(project) is True
    out = bb.folder(project)
    src = open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    assert '"tie 1 3000 10000' in src and '"tick 5 tick' not in src
    had = {f for _d, _s, fs in os.walk(out) for f in fs}
    assert not {f for f in had if f.startswith("snd_ti")}
    d = sb.load(project, "godzilla_le", _port(PORT))
    d["tick"].update(on=True, secs=12)
    d["timeup"]["on"] = d["gi_dark"] = True
    sb.save(project, d)
    assert bb.refresh(project) is True and bb.refresh(project) is False
    src = open(os.path.join(out, bb.SLUG + ".c"), encoding="utf-8").read()
    assert '"tick 12 tick' in src and '"timeup timeup' in src and '"gidark 1' in src
    had = {f for _d, _s, fs in os.walk(out) for f in fs}
    assert {"snd_tick.wav", "snd_timeup.wav"} <= had


def test_the_tiebreakers_pictures(project):
    d = sb.load(project, "godzilla_le", _port(PORT))
    pics = dict(BE.tie_pictures(project, d))
    assert set(pics) == {"tiebg", "tie_title", "tie_how", "tie_ready", "tie_attack"}
    assert all(max(p.size) <= 2048 for p in pics.values())
    assert pics["tie_attack"].height % 4 == 0                                          # four frames of fire
    d["tie"]["on"] = False
    assert not BE.tie_pictures(project, d)


# ---- the engine -----------------------------------------------------------------------------------------------------
def test_who_wins_the_tiebreaker(tmp_path):
    src = _mode_src()
    code = r"""
#include <stdio.h>
#include <string.h>
enum { PM_BTN_LEFT, PM_BTN_RIGHT };
struct pm_input { struct { int pressed; } b[2]; unsigned long press_ms[2]; };
static struct { int tie_stage, draining, home, tie_again, tie_early, tie_win, tie_done;
                unsigned long tie_t0, tie_ms, tie_wait; } b;
static struct { unsigned tie_title, tie_how, tie_ready, tie_min, tie_max; char tie_cue[2][16]; } cfg = { 4000, 7000, 3000, 3000, 10000 };
static unsigned long clk;
static int over;
static unsigned long now_ms(void) { return clk; }
static unsigned long now_set(void) { return clk; }
static unsigned rnd(unsigned n) { return 1234 % n; }
static void pm_input_reset(void) {}
#define pm_log(...) ((void)0)
#define pa_call(a, cue) ((void)0)
#define M_TIE 13
static int songs;
static void music(int slot);
static void tie_over(const char *why) { (void)why; over = 1; }
""" + src[src.index("enum { TI_UP,"):src.index("static void tie_to(")] + R._lift(src, "static void tie_to(int stage)") + "\n" + \
        R._lift(src, "static void step_tie(const struct pm_input *in)") + r"""
static void music(int slot) { songs += slot == M_TIE && b.tie_stage == TI_UP; }
/* player 1 presses at *l* ms, player 2 at *r* ms after GET READY has gone (-1: never) */
static void run(const char *name, long l, long r)
{
    struct pm_input in;
    unsigned long t0 = 0, n = 0;
    memset(&b, 0, sizeof b);
    b.tie_early = b.tie_win = -1; b.home = 1; over = songs = 0; clk = 1000;
    tie_to(TI_UP);
    while (!over && n++ < 400000) {
        int was = b.tie_stage;
        long at;
        clk += 10;
        memset(&in, 0, sizeof in);
        if (b.tie_stage < TI_COUNT) in.b[0].pressed = in.b[1].pressed = 1;     /* mashing before the wait counts for nothing */
        else if (t0) {
            at = (long)(clk - t0);
            in.b[0].pressed = l >= 0 && at == l / 10 * 10; in.b[1].pressed = r >= 0 && at == r / 10 * 10;
            in.press_ms[0] = t0 + (unsigned long)l; in.press_ms[1] = t0 + (unsigned long)r;
        }
        step_tie(&in);
        if (was != TI_COUNT && b.tie_stage == TI_COUNT && !t0) t0 = clk;
        if (was == TI_READY && b.tie_stage == TI_COUNT && t0 != clk) { l = 5000 + (long)(clk - t0); r = -1; }  /* the replay */
    }
    printf("%s:%d,%d,%d\n", songs == 1 ? name : "music", b.tie_done ? b.tie_win + 1 : 0, b.tie_early + 1, b.tie_done);
}
int main(void)
{
    run("p1", 4300, 4400); run("p2", 4400, 4300); run("early1", 500, 4300); run("early2", 4300, 4200);
    run("same", 4300, 4300); run("sameearly", 700, 700); run("nobody", -1, -1);
    run("step1", 4303, 4307); run("step2", 4307, 4306);       /* PAD-2844: one step, apart by milliseconds */
    return 0;
}
"""
    got = dict(x.split(":") for x in R._host_run(tmp_path, code).split())
    assert got == {"p1": "1,0,1", "p2": "2,0,1", "early1": "2,1,1", "early2": "1,2,1", "same": "1,0,1", "sameearly": "1,0,1",
                   "nobody": "0,0,0", "step1": "1,0,1", "step2": "2,0,1"}                       # nobody: the old rule decides


def test_only_a_level_battle_goes_to_the_tiebreaker(tmp_path):
    code = r"""
#include <stdio.h>
static struct { int tie_on; } cfg;
static struct { int tourney, wins[2], health[2]; } b;
""" + R._lift(_mode_src(), "static int tied(void)") + r"""
static int t(int on, int tour, int w0, int w1, int h0, int h1)
{
    cfg.tie_on = on; b.tourney = tour; b.wins[0] = w0; b.wins[1] = w1; b.health[0] = h0; b.health[1] = h1;
    return tied();
}
int main(void)
{
    printf("%d%d%d%d%d%d\n", t(1, 1, 1, 1, 50, 90), t(1, 1, 2, 1, 50, 50), t(1, 0, 0, 0, 50, 50), t(1, 0, 0, 0, 50, 49),
           t(0, 1, 1, 1, 50, 50), t(0, 0, 0, 0, 50, 50));
    return 0;
}
"""
    assert R._host_run(tmp_path, code).strip() == "101000"


def test_the_tiebreakers_answer_stands():
    src = _mode_src()
    end = _fn(src, "decide")
    assert end.rindex("b.winner = b.tot_health" if "b.winner = b.tot_health" in end else "b.winner = b.wins") < \
        end.index("if (b.tie_done) b.winner = b.tie_win;")
    over = _fn(src, "end_game")      # no ball kept from the next game: the runtime ends it there, or the drain is given back
    assert "pm_trough_kept() && pm_trough_end_known()" in over and "else if (b.trough || b.guard) pm_trough_hold(0);" in over


def test_a_knockout_has_no_time_up_sound():
    src = _mode_src()
    step = _fn(src, "step_round")
    guard = step.index("if (b.health[0] > 0 && b.health[1] > 0) {\n        unsigned sec")
    assert guard < step.index("cfg.tick_cue)") < step.index("cfg.timeup_cue)") < step.index("round_end(); return; }", guard)


def test_names_are_fitted_to_their_boxes():
    src = _mode_src()
    for fn in ("draw_lineup", "draw_lineup_grid", "draw_hud"):
        said = [x for x in _fn(src, fn).splitlines() if "notext(f->name" in x]
        assert said and all("nfit(f->name" in x for x in said), fn


def test_a_mode_with_no_music_plays_the_battles_first():
    """DoomWalrus666: "If a music mode does not have music, please use Music Mode 1". The battle's song sits on one of the
    game's own; a music mode's file for that song may not take its place while the battle plays."""
    rt = _runtime_src()
    seen = rt.index("if (!e || swap_has_sid(id)) return d;")
    assert rt.index("static int swap_has_sid(unsigned id)") < seen
    a64 = rt.index("if (swaps_live && r[1] && swap_lookup(r)) return;")
    assert a64 < rt.index("msw_lookup(", a64)


def test_a_battle_only_music_mode_gets_its_row(tmp_path):
    from pinball_decryptor.plugins.stern import sound_modes as SM
    p = tmp_path / "p"
    p.mkdir()
    sb.set_on(str(p), True)
    _wav(tmp_path / "a.wav")
    d = sb.load(str(p), "godzilla_le", _port(PORT))
    d["music"]["round1@5"] = sb.store_file(str(p), str(tmp_path / "a.wav"), "music_round1_m5")
    sb.save(str(p), d)
    assert SM.battle_top(str(p)) == 5


def test_the_ball_between_two_rounds_never_ends_the_battle():
    """The rig lost the ball at the first round's end with the game's ball save on ("the ball drained for good"): the
    trough holds that drain between any two rounds, and the ball is served to the shooter lane again."""
    src = _mode_src()
    end, tick, over = _fn(src, "round_end"), _fn(src, "drain_tick"), _fn(src, "end_game")
    assert "if (!over || tie || pm_trough_end_known()) b.trough = pm_trough_hold(1);" in end
    assert "pm_ball_save(30);" in end.split("} else {")[1]             # Spike 3 has no hold: the save, as before
    assert "pm_ball_save(" not in tick                                 # PAD-2844: no ball before the round's timer runs
    assert "pm_trough_hold(0)" in over and "pm_trough_hold(0)" in _fn(src, "round_begin")


def test_a_shot_reaches_the_battle_where_one_function_has_both_names():
    """Foo Fighters 1.05: rule_dispatch and shot_dispatch are one function. Refused as a rule's, a shot never reached our
    modes, so nobody could score in a battle: only shot_dispatch's veto, which hands the shot on, may sit there."""
    import re
    from pathlib import Path
    sdk = Path(__file__).resolve().parent.parent / "tools/spike2_emu/modes/sdk"
    both = []
    for port in (sdk / "ports").glob("*.port"):
        at = dict(re.findall(r"(?m)^site (shot_dispatch|rule_dispatch)\s+(\S+)", port.read_text(encoding="utf-8")))
        if len(at) == 2 and len(set(at.values())) == 1:
            both.append(port.stem)
    assert {"foo_fighters_le-1.05", "foo_fighters_pro-1.05"} <= set(both)
    src = (sdk / "pad_mode_runtime.c").read_text(encoding="utf-8")
    arm = src[src.index("static int og_arm(void)\n{"):]
    arm = arm[:arm.index("\n}\n")]
    guard = "if (i == OG_RULE && a == fn(og_sites[OG_SHOT].site)) continue;"
    assert guard in arm and arm.index(guard) < arm.index("if (i == OG_SPAWN)")
    assert "if (n == OG_SHOT) on_shot(r);" in src


def test_ports_of_one_dispatch_read_the_shot_from_the_same_register():
    """Foo Fighters LE 1.05 did not say its shots come in r0:r1, so they were read from leftover registers: one press
    scored for both players. Ports whose dispatch begins with the same two instructions take their shots the same way."""
    import re
    from pathlib import Path
    ports = Path(__file__).resolve().parent.parent / "tools/spike2_emu/modes/sdk/ports"
    seen = {}
    for port in ports.glob("*.port"):
        text = port.read_text(encoding="utf-8")
        site = re.search(r"(?m)^site shot_dispatch\s+\S+ (\S+ \S+)", text)
        at = re.search(r"(?m)^value shot_mask_at\s+(\d+)", text)
        if site:
            seen.setdefault(site.group(1), {}).setdefault(at.group(1) if at else "2", []).append(port.stem)
    assert not {k: v for k, v in seen.items() if len(v) > 1}
    assert "foo_fighters_le-1.05" in seen["0xe92d4070 0xe1a05001"]["0"]


# ---- round 27: music of the tiebreaker's own ------------------------------------------------------------------------
def test_the_tiebreaker_has_its_own_music(project):
    d = sb.load(project, "godzilla_le", _port(PORT))
    assert sb.music_slots_of(d)[-2:] == ("tie", "ending") and sb.MUSIC_LABELS["tie"] == "Tiebreaker"
    os.makedirs(os.path.join(project, "battle"), exist_ok=True)
    for n in ("a", "b"):
        _wav(os.path.join(project, "battle", n + ".wav"), 0.3)
    d["music"] = {"tie": "battle/a.wav", "tie@5": "battle/b.wav"}
    d = sb.clean(d)
    assert [(k, bed) for k, bed, _s in bb.music_plan(project, d)] == [("tie", "music"), ("tie@5", "tie_m5")]
    lines = _lines(d, music={"tie": "music", "tie@5": "tie_m5"})
    assert "music tie music" in lines and "music tie@5 tie_m5" in lines
    d["tie"]["on"] = False                                   # no tiebreaker: no music part, nothing on the card
    assert "tie" not in sb.music_slots_of(d) and bb.music_plan(project, d) == []


def test_every_music_part_is_one_the_engine_knows():
    src = _mode_src()
    slots = src[src.index("SLOTS[NSLOT] = {"):]
    said = re.findall(r'"(\w+)"', slots[:slots.index("};")])
    assert sorted(said) == sorted(sb.MUSIC_SLOTS)
    assert said[int(re.search(r"#define M_TIE (\d+)", src).group(1))] == "tie"


def test_the_first_part_with_music_starts_it(tmp_path):
    """Music for the tiebreaker alone was the mode's first bed, so it would have played from the fighter select on."""
    h = open(os.path.join(os.path.dirname(bb.source_file()), "pad_mode_assets.h"), encoding="utf-8").read()
    code = r"""
#include <stdio.h>
struct pa_assets { int loaded; unsigned music; const char *folder; };
static struct { unsigned request; const char *owner; } pa_music;
static void pa_music_begin(struct pa_assets *a) { pa_music.request = a->music; pa_music.owner = a->folder; printf("begin "); }
static int pa_music_bed(struct pa_assets *a, const char *n) { (void)a; printf("%s ", n); return 1; }
static""" + " " + R._lift(h, "void pa_music_first(struct pa_assets *a, const char *name)") + r"""
int main(void)
{
    struct pa_assets a = { 1, 94, "x" }, none = { 1, 0, "x" };
    pa_music_first(&a, "music"); pa_music_first(&a, "tie_m5"); pa_music_first(&none, "z");
    return 0;
}
"""
    assert R._host_run(tmp_path, code).split() == ["begin", "music", "tie_m5", "z"]
    assert "if (!a->music_waits) pa_music_begin(a);" in h
    start = _mode_src()
    assert start.index("own.music_waits = 1;") < start.index("pa_start(&own);")
