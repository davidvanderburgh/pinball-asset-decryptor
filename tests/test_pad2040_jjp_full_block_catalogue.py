"""PAD-2040: the JJP Blocks editor offers the Spike 2 catalogue a JJP game can do - timers, menus, combos, any
switch, the ball's end and drains, a lit mode, the flippers, every ball held, the screen's words, HUD lines,
counters and awards, light shows along a row of lamps, its own sounds, music and clips, the game's sounds and
the music dip - built on mode API 14 (always(), ball(), button(), jm_flippers, jm_buttons, jm_music, jm_now,
jm_can_start).

The rig run (JJP emulator, hidden and muted) is its proof in a game.  These tests hold the parts together:
the compiler's output and checks, the editor's palette, the app's names and the runtime's hooks."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(HERE, "tools", "jjp_emu")
SDK = os.path.join(RIG, "modes", "sdk")
sys.path.insert(0, HERE)

from pinball_decryptor.plugins.jjp import block_modes as BM  # noqa: E402
from pinball_decryptor.plugins.jjp import custom_modes as CM  # noqa: E402


def _read(*p):
    with open(os.path.join(HERE, *p), encoding="utf-8") as f:
        return f.read()


def N(v):
    return {"k": "num", "v": v}


NAMES = {"switches": ["sw_a", "sw_b", "sw_c"], "lamps": ["lp_x"], "files": ["boom.wav", "boss.wav", "intro.webm"]}

ALL = {
    "vars": [{"name": "bonus", "reset": "mode"}, {"name": "kept one", "reset": "kept"}],
    "timers": [{"name": "hurry"}, {"name": "gap"}],
    "menus": [{"name": "pick", "title": "PICK A REWARD", "items": ["BIG POINTS", "MORE TIME", "MULTIBALL"],
               "default": 2, "seconds": 8, "hold": "lane"}],
    "scripts": [
        {"hat": {"kind": "mode_start"}, "do": [
            {"op": "timer_start", "timer": "hurry", "ms": N(3000)},
            {"op": "menu_open", "menu": "pick"},
            {"op": "words", "text": "HELLO", "value": {"k": "player"}},
            {"op": "hud_text", "which": "line", "text": "SHOOT THE RAMP"},
            {"op": "hud_counter", "counter": 2, "label": "JACKPOT", "value": {"k": "var", "name": "bonus"}},
            {"op": "light_show", "strip": 1, "lamps": "lp_l_rail_%02d", "first": 1, "last": 20, "fx": "chase",
             "color": "#ff0000", "ms": 800, "size": 4},
            {"op": "flippers", "to": "on"}, {"op": "panel", "show": "on"}, {"op": "game_sounds", "which": "none"},
            {"op": "music_duck", "keep": 40}, {"op": "clip", "clip": "intro.webm", "where": "full"},
            {"op": "sound", "sound": "boom.wav"}, {"op": "music", "bed": "boss.wav"},
            {"op": "set_hits", "shot": "sw_a", "value": N(2)},
            {"op": "jjp_lamp_fade", "lamp": "lp_x", "color": "#00ff00", "ms": 400}]},
        {"hat": {"kind": "menu_pick", "menu": "pick"}, "do": [
            {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "menu_pick", "menu": "pick"}, "b": N(1)},
             "then": [{"op": "score_weapon", "points": N(1000000)}], "else": [{"op": "add_time", "seconds": N(10)}]}]},
        {"hat": {"kind": "timer_done", "timer": "hurry"}, "do": [
            {"op": "hud_award", "text": "HURRY", "value": {"k": "timer_left", "timer": "gap"}, "sub": "OVER", "seconds": 2}]},
        {"hat": {"kind": "combo", "name": "loop", "shots": ["sw_a", ["sw_b", "sw_c"]], "seconds": 4, "when": "any"}, "do": [
            {"op": "score", "points": {"k": "op", "op": "*", "a": {"k": "combo_chain"}, "b": {"k": "combo_steps", "combo": "loop"}}}]},
        {"hat": {"kind": "switch", "when": "idle"}, "do": [
            {"op": "if", "cond": {"k": "and", "a": {"k": "can_start"}, "b": {"k": "not", "a": {"k": "lit"}}},
             "then": [{"op": "light_mode", "shot": "sw_a", "lamp": "lp_x", "color": "#ffd000"}]}]},
        {"hat": {"kind": "shot", "shot": "sw_b", "when": "any"}, "do": [{"op": "log", "text": "b"}]},
        {"hat": {"kind": "drain"}, "do": [{"op": "if", "cond": {"k": "stock"}, "then": [{"op": "log", "text": "stock on"}]}]},
        {"hat": {"kind": "ball_end"}, "do": [{"op": "unlight_mode"}, {"op": "timer_stop", "timer": "gap"}]},
        {"hat": {"kind": "video_done"}, "do": [{"op": "set", "var": "kept one", "value": {"k": "video_result", "what": "paid"}}]},
        {"hat": {"kind": "every", "seconds": 2}, "do": [{"op": "change", "var": "bonus", "by": {
            "k": "op", "op": "/", "a": {"k": "weapon_mult"}, "b": {"k": "setting", "key": "level"}}}]},
        {"hat": {"kind": "mode_end"}, "do": [{"op": "lights_off"}, {"op": "hold_ball", "to": "off"},
            {"op": "if", "cond": {"k": "or", "a": {"k": "played", "mode": "Kitchen"}, "b": {"k": "lamp_fitted", "lamp": "lp_x"}},
             "then": [{"op": "light_show_off", "strip": 1}]},
            {"op": "if", "cond": {"k": "video_playing"}, "then": [{"op": "words", "text": ""}]}]},
    ]}

OLD = {"vars": [{"name": "n", "reset": "mode"}], "scripts": [
    {"hat": {"kind": "shot", "shot": "sw_a", "when": "idle"}, "do": [{"op": "start_mode"}]},
    {"hat": {"kind": "shot", "shot": "sw_a"}, "do": [{"op": "score", "points": N(1000)}, {"op": "change", "var": "n", "by": N(1)}]},
    {"hat": {"kind": "every", "seconds": 5}, "do": [{"op": "jjp_title", "text": "GO", "value": {"k": "var", "name": "n"}}]}]}


# ------------------------------------------------------------------ the compiler
def test_every_new_block_checks_clean_and_writes_its_calls():
    assert BM.problems(ALL, NAMES) == []
    cpp = BM.to_cpp(ALL, "All blocks", "allblocks")
    for call in ('jm_strip(1, "lp_l_rail_%02d", 1, 20)', "jm_strip_fx(1, 2, 0xff0000", "jm_strip_off(1)",
                 "jm_flippers(1)", "jm_hold_ball(0)", "jm_panel(1)", 'jm_game_sounds("none")', "jm_music_duck(40)",
                 'jm_layer(11, "intro.webm", JM_ONCE)', 'jm_sound("boom.wav")', 'jm_music("boss.wav")',
                 "jm_score_weapon(", 'jm_lamp_fade("lp_x", 0x00ff00, 400)', "jm_can_start()", "jm_weapon_mult()",
                 'jm_setting("level")', 'jm_played("Kitchen")', 'jm_lamp_fitted("lp_x")', "jm_video_playing()",
                 "jm_video_paid()", "jm_player()", "jm_now()", "jm_buttons(1)"):
        assert call in cpp, call
    reg = re.search(r"JM_REGISTER\(\{(.*)\}\);", cpp).group(1)
    fields = re.findall(r"\.(\w+) =", reg)
    order = ["api", "start", "shot", "scored", "tick", "end", "idle", "game_mode", "settings", "always", "ball", "button"]
    assert fields == [f for f in order if f in fields]          # designated initializers in the struct's order
    assert {"always", "ball", "button", "idle"} <= set(fields)


def test_old_programs_keep_their_old_code():
    cpp = BM.to_cpp(OLD, "Old", "old")
    assert BM.problems(OLD, {"switches": ["sw_a"]}) == []
    for new in (".always", ".ball", ".button", "jb_menu", "jm_now(", "jm_buttons", "<string.h>"):
        assert new not in cpp, new


def test_the_checks_catch_the_new_mistakes():
    bad = {"timers": [{"name": "t"}], "menus": [{"name": "m", "title": "X", "items": ["A", "B"]}], "scripts": [
        {"hat": {"kind": "timer_done", "timer": "nope"}, "do": [{"op": "timer_start", "timer": "gone", "ms": N(5)}]},
        {"hat": {"kind": "menu_pick", "menu": "nope"}, "do": [{"op": "menu_open", "menu": "gone"}]},
        {"hat": {"kind": "combo", "shots": ["sw_a"], "seconds": 3}, "do": []},
        {"hat": {"kind": "switch", "when": "running"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "mode_start"}, "do": [{"op": "sound", "sound": "missing.wav"},
                                               {"op": "light_show", "lamps": "lp_%02d", "first": 9, "last": 2}]}]}
    out = " | ".join(BM.problems(bad, {"switches": ["sw_a"], "lamps": [], "files": []}))
    for word in ("nope", "gone", "2 to 6", "missing.wav"):
        assert word in out, (word, out)
    assert len(BM.problems(bad, {"switches": ["sw_a"], "lamps": [], "files": []})) >= 6


def test_media_used_lists_its_own_sounds_and_music():
    assert BM.media_used(ALL) == (["boom.wav"], ["boss.wav"])
    assert BM.media_used(OLD) == ([], [])


@pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("g++") and shutil.which("nm")),
                    reason="needs g++ (Linux)")
def test_all_blocks_build_with_build_code(tmp_path):
    (tmp_path / "allblocks.cpp").write_text(BM.to_cpp(ALL, "All blocks", "allblocks"))
    r = subprocess.run(["bash", os.path.join(SDK, "build_code.sh"), str(tmp_path / "allblocks.cpp")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    und = subprocess.run(["nm", "-D", "--undefined-only", str(tmp_path / "allblocks.so")], capture_output=True, text=True).stdout
    assert all(re.match(r"(jm_|snprintf|strlen|strcmp|__cxa_finalize|_ITM_|__gmon)", ln.split()[-1])
               for ln in und.splitlines() if ln.strip())


# ------------------------------------------------------------------ the app
def test_lamp_strips_groups_numbered_lamps():
    got = CM.lamp_strips(["lp_l_rail_01", "lp_l_rail_02", "lp_l_rail_03", "lp_x", "gi_1", "gi_2"])
    assert got == [{"lamps": "lp_l_rail_%02d", "first": 1, "last": 3, "label": "lp_l_rail_ (1-3)"}]


def test_editor_offers_the_catalogue_on_a_jjp_card():
    js = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    jjp = js[js.index("function jjpHats("):js.index("export function hatTemplates(")]
    for kind in ("switch", "ball_end", "drain", "timer_done", "menu_pick", "combo", "video_done"):
        assert '"%s"' % kind in jjp, kind
    for op in ("light_mode", "unlight_mode", "lights_off", "jjp_lamp_fade", "light_show", "light_show_off", "flippers",
               "hold_ball", "set_hits", "score_weapon", "timer_start", "timer_stop", "menu_open", "menu_close", "words",
               "hud_text", "hud_counter", "hud_award", "panel", "game_sounds", "music_duck", "clip", "sound", "music"):
        assert 'op: "%s"' % op in jjp, op
        assert op in BM.OPS, op
    body = js[js.index("function jjpStmtBody("):js.index("export function Script(")]
    for op in ("light_mode", "light_show", "hold_ball", "words", "hud_counter", "clip", "music", "score_weapon"):
        assert 'case "%s"' % op in body, op
    assert '["any", "at any time"]' in js
    assert "export function Menus(" in js and "export function Timers(" in js
    page = _read("pinball_decryptor", "webui", "static", "js", "tabs", "modes_jjp.js")
    assert "<${Timers} prog=${pg.prog} ed=${ed} />" in page and "<${Menus} prog=${pg.prog} ed=${ed} />" in page


# ------------------------------------------------------------------ the runtime and the checker
def test_runtime_has_api_14_hooks():
    h = _read("tools", "jjp_emu", "modes", "sdk", "jjp_mode.h")
    api = re.search(r"#define JM_API (\d+)\b", h)
    assert api and int(api.group(1)) >= 14     # 14 brought these hooks; a later API (15, PAD-2042) keeps them
    for proto in ("long jm_now(void);", "int jm_can_start(void);", "int jm_flippers(int on);",
                  "int jm_buttons(int take);", "int jm_music(const char *file);"):
        assert proto in h, proto
    c = _read("tools", "jjp_emu", "jjpmodes.c")
    assert 'CODE_CALL(m, ball, "game")' in c and "m->game_due14 = 1;" in c   # at the game's start, not each ball
    for fn in ("jm_now", "jm_can_start", "jm_flippers", "jm_buttons", "jm_music"):
        assert re.search(r"\b%s\b" % fn, c), fn



def test_any_switch_script_hears_every_switch():
    """The GNR proof found it: the runtime wraps only the switches a mode names, so
    "when any switch is hit" never heard a sling.  Such code now carries a marker the
    runtime reads, and every switch of the game's switch_table is wrapped for it."""
    hat = {"vars": [], "scripts": [{"hat": {"kind": "switch", "when": "idle"}, "do": [{"op": "log", "text": "x"}]}]}
    assert "JM_HEARS_EVERY_SWITCH;" in BM.to_cpp(hat, "N", "c")
    plain = {"vars": [], "scripts": [{"hat": {"kind": "shot", "shot": "switch_a"}, "do": [{"op": "log", "text": "x"}]}]}
    assert "JM_HEARS_EVERY_SWITCH" not in BM.to_cpp(plain, "N", "c")
    h = _read("tools", "jjp_emu", "modes", "sdk", "jjp_mode.h")
    assert '"\\0jm:every_switch"' in h          # starts after a NUL, as the name reader needs
    c = _read("tools", "jjp_emu", "jjpmodes.c")
    assert '!strcmp(buf + i, "jm:every_switch")' in c and "every_switch_add()" in c
    assert re.search(r"#define MAX_SW\s+384\b", c) and "W8(47)" in c and "R8(47)" in c


def _mk():
    path = os.path.join(RIG, "mkjjpmodes.py")
    sys.path.insert(0, RIG)
    try:
        spec = importlib.util.spec_from_file_location("mkjjpmodes_pad2040", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(RIG)


def test_checker_knows_music_files_and_self_starting_code(tmp_path):
    mk = _mk()
    assert "music_files" in mk.KEYS
    (tmp_path / "a.cpp").write_text("static void b(const char *w) { jm_start(); }\nJM_REGISTER({ .api = JM_API, .ball = b });\n")
    (tmp_path / "b.cpp").write_text("static void b(const char *w) { }\nJM_REGISTER({ .api = JM_API, .ball = b });\n")
    assert mk.code_starts_itself(str(tmp_path), "a")
    assert not mk.code_starts_itself(str(tmp_path), "b")
