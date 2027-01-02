"""PAD-2844 (DoomWalrus666, Split Flipper Battle): the round winner's screen, balls kept in the trough until a round's
timer runs, louder end sounds, GET READY / ATTACK sounds, a fighter in front, and the finer tiebreaker."""
import io
import os
import wave

import pytest

from pinball_decryptor.plugins.stern import battle_end as be
from pinball_decryptor.plugins.stern import code_modes as cm
from pinball_decryptor.plugins.stern import split_battle as sb

from tests.test_pad2078_split_battle import _fn, _mode_src, gz_project      # noqa: F401 - the Godzilla project fixture
from tests.test_pad1329_spike3_spare_io import _host_run
from tests.test_pad2078_round26 import PORT, _masks, _port

SDK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu", "modes", "sdk")


def _cfg(project):
    return sb.load(project, "godzilla_le", _port(PORT))


def _lines(cfg, **kw):
    return sb.cfg_text(cfg, _masks(_port(PORT)), **kw).splitlines()


def _mode_src_runtime():
    with open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8") as f:
        return f.read()


def _np(raw):
    import numpy as np
    with wave.open(io.BytesIO(raw)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768


def test_defaults_change_nothing_but_the_round_winner(gz_project):
    cfg = _cfg(gz_project)
    assert cfg["round_win"] == 3 and not cfg["tieready"]["on"] and not cfg["tieattack"]["on"]
    assert all(cfg[k]["boost"] == 0 for k, _c, _m in be.SOUNDS)
    assert not any(f["sprite"]["front"] for side in cfg["fighters"] for f in side)
    lines = _lines(dict(cfg, tournament=True))
    assert "roundwin 3" in lines and not [x for x in lines if x.startswith("tiesound")]
    assert all(len(x.split()) == 5 for x in lines if x.startswith("special "))
    assert not [x for x in _lines(dict(cfg, tournament=False)) if x.startswith("roundwin")]


def test_the_new_settings_reach_the_battle(gz_project):
    cfg = _cfg(gz_project)
    for path, v in (("tournament", True), ("round_win", 7), ("fighters.1.0.sprite.front", True), ("tieready.on", True),
                    ("tieattack.on", True), ("tick.on", True), ("tick.boost", 99)):
        cfg = sb.set_path(cfg, path, v)
    assert cfg["tick"]["boost"] == 12
    cues = [c for _k, c in be.sound_plan(cfg)]
    assert cues == ["tick", "tieready", "tieattack"]
    lines = _lines(cfg, end_sounds=cues)
    assert "roundwin 7" in lines and "tiesound ready tieready" in lines and "tiesound attack tieattack" in lines
    assert "special 2 1 2000 1 1" in lines
    off = sb.set_path(cfg, "tour.fighters.1.0.sprite.front", False)          # the tournament's own, off
    assert "tour special 2 1 2000 1 0" in _lines(off)
    assert be.sound_plan(sb.set_path(cfg, "tie.on", False)) == [("tick", "tick")]


def test_a_louder_sound_is_louder_and_never_clips():
    raw = be.sound_wav("beep")
    import numpy as np
    rms = lambda y: 20 * np.log10(np.sqrt((y ** 2).mean()))
    loud = _np(be.louder(raw, 6))
    assert rms(loud) - rms(_np(raw)) > 1 and np.abs(loud).max() < 0.98
    assert be.louder(raw, 0) == raw and be.louder(b"not a wav", 6) == b"not a wav"


def test_the_boost_rides_to_the_card_build(tmp_path):
    spec = cm.CodeAssets(name="BATTLE", calls={"tick": {"wav": "a.wav", "duck": False, "boost": 6}, "pick": "b.wav"})
    got = {w["key"]: w.get("boost") for w in cm.sound_wants(str(tmp_path), [("battle", spec)])}
    assert got == {"call:tick": 6.0, "call:pick": None}
    eng = open(os.path.join(os.path.dirname(cm.__file__), "engine.py"), encoding="utf-8").read()
    at = eng.index('slot_gains[int(_u["idx"])] = _slot_gain_db(_u["boost"])')
    assert eng.index("mode_own_used = _mode_own_sounds_grow(") < at < eng.index("gains=_sm_gains(slot_gains", at)


def test_no_ball_reaches_the_lane_before_the_timer():
    src = _mode_src()
    end, nxt, tie, over = (_fn(src, n) for n in ("round_end", "round_next", "step_tie", "tie_over"))
    assert "pm_trough_hold(1)" in end and "pm_trough_hold(0)" in _fn(src, "round_begin")
    for body in (nxt, tie, _fn(src, "step_rwin"), _fn(src, "ready_first")):
        assert "pm_trough_hold(0)" not in body and "pm_challenge_serve" not in body and "pm_ball_save(" not in body
    assert "b.trough && !pm_trough_end_known()" in over            # a ball is served only where the game ends no other way
    rt = open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    stop = rt[rt.index("static void chg_end_ball_now(const char *from)\n{"):]
    assert "if (kept && pm_trough_end_known()) { trh_end_ball(); return; }" in stop[:stop.index("\n}\n")]


def test_the_tiebreaker_counts_in_thousandths():
    step = _fn(_mode_src(), "step_tie")
    assert "press_ms" in step and "%lu.%03lu SECONDS" in _mode_src()
    rt = open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    assert "btn_press_at[id] = pm_ms();" in rt and "btn_press_at[id] & ~1ul" not in rt


def test_every_round_says_which_it_is_and_who_won():
    src = _mode_src()
    assert "FLIPPER BUTTONS TO CHANGE SELECTION" in src and "ROUND %d OF %u" in src.replace("%u OF %u", "%d OF %u")
    assert "WINS!" in _fn(src, "draw_rwin") and "act(w, A_SPECIAL)" in _fn(src, "step_rwin")


@pytest.mark.parametrize("key", [k for k, _c, _m in be.SOUNDS])
def test_every_sound_has_a_built_in(gz_project, key):
    assert _np(be.sound_bytes(gz_project, _cfg(gz_project), key)).any()


def test_a_logged_in_player_2_joins_on_the_games_own_thread():
    """Item 1: the battle's own challenge is for two; the add is the game's own, never made from the tick (PAD-1052)."""
    rt = io.open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    mode = io.open(os.path.join(SDK, "battle_mode.c"), encoding="utf-8").read()
    assert "pm_challenge_seats((unsigned)slot_claimed, 2)" in mode
    assert rt.count("seats_bus()") == 1
    at = rt.index("seats_bus()")
    assert "syscall(SYS_GETTID) == chg_game_tid" in rt[rt.rindex("\n", 0, at):at]
    body = rt[rt.index("static void seats_bus(void)"):]
    body = body[:body.index("\n}\n")]
    for word in ("chg_end_owed", "n >= seats.upto", "who_login(n + 1", "lock_holds_add()", "seats.busy"):
        assert word in body


def test_a_save_that_ran_out_serves_no_ball_while_the_trough_holds():
    """Items 2 and 5: the game gives a drained ball back before it looks at the save's time, so a ball that came home
    as the round ended was served into the lane."""
    rt = io.open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    at = rt.index("if (trh_on && !r[0] && !r[1]) {")
    assert "return 0;" in rt[at:at + 200] and at < rt.index("bsv_saves++;", at - 50)
    mode = io.open(os.path.join(SDK, "battle_mode.c"), encoding="utf-8").read()
    early = mode[mode.index("if (b.guard && !b.last_save && b.round_ms > SERVE_STOP_MS"):]
    assert "pm_ball_save_end();" in early[:early.index("\n    }\n")]


def test_the_kept_balls_end_runs_in_a_game_process():
    """The game's drain handling waits through the whole end of ball: called inside a bus call it stopped the game."""
    rt = io.open(os.path.join(SDK, "pad_mode_runtime.c"), encoding="utf-8").read()
    body = rt[rt.index("static void trh_end_ball(void)\n{"):]
    body = body[:body.index("\n}\n")]
    assert 'fn("proc_create")' in body and "trh_drain_fn()" not in body
    assert "return trh_proc() && trh_drain_fn() != 0;" in rt
    import re
    ids = re.findall(r"#define \w+_PROC (\d+)u", rt)
    assert len(ids) == len(set(ids)), "two game processes with one number"


JUMP_MAIN = r"""
#include <stdio.h>
@FN@
#define N 64
static unsigned w[N];
static void base(unsigned at, unsigned reg) {          /* the panel's update, as Godzilla Pro 1.17 has it at 0x1ab76c */
    w[at] = 0xe5d03018u | reg << 16; w[at + 1] = 0xe3530000u; w[at + 2] = 0x1a000004u;
    w[at + 7] = 0xea000000u | ((unsigned)(3 - 7 - 2) & 0xffffffu);       /* the Match's jump, behind the if */
    w[at + 8] = 0xe5900020u | reg << 16;
}
static void show(const char *t) { unsigned to = 0, at = match_icon_jump(w, N, &to); printf("%s %u %u\n", t, at, to); }
int main(void) {
    show("none"); base(10, 4); show("found"); base(40, 5); show("two");
    w[48] = 0; show("no re-read"); w[17] = 0xea000000u | ((unsigned)(0 - 7 - 2) & 0xffffffu); show("already at the if");
    return 0;
}
"""


def test_the_match_rereads_the_icons_places(tmp_path):
    src = _mode_src_runtime()
    i = src.index("static unsigned match_icon_jump(")
    out = _host_run(tmp_path, JUMP_MAIN.replace("@FN@", src[i:src.index("\n}\n", i) + 3])).splitlines()
    assert out == ["none 0 0", "found 17 10", "two 0 10", "no re-read 17 10", "already at the if 0 0"]


def test_the_match_icons_are_armed_by_a_battle_and_by_co_op():
    src = _mode_src_runtime()
    for head in ("int pm_challenge_seats(unsigned slot, unsigned n)\n{", "static void coop_users_arm(void)\n{"):
        i = src.index(head)
        assert "match_icons_arm();" in src[i:src.index("\n}\n", i)]


# ---- the battle on every title's start menu (King Kong, Jaws, John Wick, Metallica, X-Men, Venom, D&D, Bond 60th) -------

PLAIN = ("godzilla_pro-1.15", "jaws_le-1.02", "jaws_pro-1.02", "john_wick_le-1.02", "john_wick_pro-1.02",
         "king_kong_le-1.01", "king_kong_pro-1.01", "metallica_spike-1.04", "metallica_spike-1.05",
         "uncanny_xmen_le-0.98", "uncanny_xmen_pro-0.98")
OWN = {"venom_le-1.07": (4, 16, 0), "venom_pro-1.07": (4, 16, 0),            # stride, cap, Standard's index
       "dungeons_and_dragons_le-1.11": (8, 19, 1), "dungeons_and_dragons_pro-1.11": (8, 19, 1)}
BOND = "james_bond_60th_le-1.11"
#: no card of these is kept here, so the emulator never ran them
NOT_RUN = ("godzilla_pro-1.15", "metallica_spike-1.04")


def _lift(src, name):
    """The definition of a function of the runtime's (not its forward declaration)."""
    import re
    i = re.search(r"^static [^;{}()]*\b%s\([^;{}]*\)\n\{" % name, src, re.M).start()
    return src[i:src.index("\n}", i) + 2]


def _ported(key):
    from pinball_decryptor.plugins.stern import mode_project as MP
    return MP.read_port(os.path.join(SDK, "ports", key + ".port"))


@pytest.mark.parametrize("key", PLAIN)
def test_the_menus_of_indices_take_an_entry_from_their_own_competition_lines(key):
    from pinball_decryptor.plugins.stern import portchallenge as PC
    port = _ported(key)
    bare = {"site": {k: v for k, v in port["site"].items() if not k.startswith("challenge_menu")},
            "value": {k: v for k, v in port["value"].items() if not k.startswith("challenge_menu")}}
    lines = PC.frame_entry_lines(bare)
    assert lines and not PC.frame_entry_lines(port)                              # once only
    for line in lines:
        kind, name, *rest = line.split("#")[0].split()
        got = port[kind][name]
        assert (list(got) if kind == "site" else got) == ([int(x, 0) for x in rest] if kind == "site" else int(rest[0])), name
    assert port["site"]["challenge_menu_frame"] == port["site"]["comp_menu_frame"]


@pytest.mark.parametrize("key", sorted(OWN))
def test_venom_and_dungeons_and_dragons_name_their_own_menus(key):
    v, (stride, cap, entry) = _ported(key)["value"], OWN[key]
    assert (v.get("challenge_menu_frame_stride", 4), v["challenge_menu_frame_cap"], v["challenge_menu_frame_entry"]) \
        == (stride, cap, entry)
    assert v["challenge_menu_frame_name_msg"] == v["challenge_menu_frame_caption_msg"] + 1


def _menu_words(venom):
    """The start menu's frame as each of the two programs has it, in a program of filler."""
    w = [0xE1A00000] * 260
    if venom:
        w[40:46] = [0xE1A00004, 0xE3A01003, 0xEB000010, 0xE3560000, 0x1A000002, 0xE3180004]
        w[46:49] = [0x0A000004, 0xE59D3034, 0xE2436001]
        w[70:75] = [0xE28D3FB2, 0xE1A00000, 0xE2833008, 0xE0833106, 0xE5134030]
    else:
        w[40:44] = [0xE1A05187, 0xE28D3E3D, 0xE0833005, 0xE5133148]
        w[54] = 0xE3180004
        w[59] = 0x059D3034
    return w


@pytest.mark.parametrize("venom,want", ((True, dict(cursor=6, count_at=0x34, cap=16, entry=0, stride=4)),
                                        (False, dict(cursor=7, count_at=0x34, cap=19, entry=1, stride=8))))
def test_the_finder_reads_the_two_odd_menus_off_the_program(venom, want):
    import types
    from pinball_decryptor.plugins.stern import portchallenge as PC
    e = types.SimpleNamespace(words=_menu_words(venom), text_va=0x10000)
    got = PC.own_comp_menu_points(e)
    assert len(got) == 1 and got[0]["site"] == 0x10000 + 4 * 40 and got[0]["buttons"] == 8
    assert {k: got[0][k] for k in want} == want
    assert got[0]["list_at"] == (0x2C8 + 8 - 0x30 if venom else 0x3D0 - 0x148)
    assert not PC.own_comp_menu_points(types.SimpleNamespace(words=[0xE1A00000] * 260, text_va=0))


@pytest.mark.parametrize("key", PLAIN + tuple(sorted(OWN)) + (BOND,))
def test_each_start_menu_takes_the_battle_for_one_ball_and_nothing_else(key):
    from pinball_decryptor.plugins.stern import mode_project as MP, mode_select as MSel
    port = _ported(key)
    assert MP._challenge_ready(port)
    assert MP._object_menu(port) == (key == BOND) and bool(MP._plain_index_menu(port)) == (key != BOND)
    assert {"challenge_balls", "challenge_end_ball"} <= set(port["site"]) and port["value"]["challenge_on_flag"] == 18
    with open(os.path.join(SDK, "ports", key + ".port"), encoding="utf-8") as f:
        assert not MSel.menu_fits(f.read())                    # Practice Mode and the Start Menu tab: not proven there
    prof = MP.profile_from_port(os.path.join(SDK, "ports", key + ".port"))
    if key in NOT_RUN:
        assert key not in MP.CHALLENGE_MENU_FRAME_PROVEN and not prof.challenge_menu
    else:
        assert "PAD-2844" in MP.CHALLENGE_MENU_FRAME_PROVEN[key]
        assert prof.can("challenge") and prof.challenge_menu == MP.CHALLENGE_FRAME_ROOM


def test_the_runtime_keeps_practice_off_those_menus_and_writes_the_wide_list_back():
    src = _mode_src_runtime()
    arm = _lift(src, "msel_arm")
    assert '!site("challenge_menu_frame") || pm_port_value("challenge_menu_own_only", 0)' in arm
    hook = _lift(src, "challenge_menu_frame_hook")
    assert hook.index("challenge_menu_frame(r);") < hook.index("frame_wide_store();")
    assert 'hook_full(fn("challenge_menu_frame"), challenge_menu_frame_hook)' in src


def test_the_wide_list_goes_out_and_back_with_each_entrys_own_second_word(tmp_path):
    """Dungeons & Dragons' entries are {index, offered}: ours, Standard's index again, is offered as Standard is."""
    src = _mode_src_runtime()
    body = "\n".join([src[src.index("#define FRAME_WIDE_MAX"):src.index("static unsigned frame_wide_clast(")],
                      _lift(src, "frame_wide_clast"), _lift(src, "frame_wide_load"),
                      _lift(src, "frame_wide_store")])
    main = """
#include <stdio.h>
static long pm_port_value(const char *n, long d) { (void)n; return d; }
%s
int main(void) {
    unsigned g[20] = {1, 1, 3, 1, 5, 0, 77, 77}, n = 3, i;
    frame_wide_load(g, &n);
    frame_wide[n++] = 1;
    frame_wide_store();
    for (i = 0; i < 10; i++) printf("%%u ", g[i]);
    n = 33; frame_wide_load(g, &n); printf("%%d", frame_wide_at != 0);
    return 0;
}
""" % body
    assert _host_run(tmp_path, main).split() == ["1", "1", "3", "1", "5", "0", "1", "1", "0", "0", "0"]
