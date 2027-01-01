"""PAD-1971: a JJP mode's choreography kept clean (Kiss the Ring on Godfather 02.03).

* its music plays from its start to its very end (its own multiball, the end its code asks for and
  the total screen ``jm_linger`` keeps up do not hand it back);
* ``game_sounds`` / ``jm_game_sounds``: which of the game's own sounds are heard while it runs;
* ``hold_ball`` / ``jm_hold_ball``: no ball moves while its opening plays, ``multiball_on = code``
  serves the balls when its code says, ``start_at`` waits for the ball to reach a switch.
"""
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_jjp_mode_sdk import PORT, _folder, _load, RIG

PORT_GF = dict(PORT, switches=PORT["switches"] + ["switch_scoop", "dswitch_action_button"])


def _src(name):
    return open(os.path.join(RIG, name), encoding="utf-8").read()


def _func(src, head):
    """The C function starting with *head*, to its matching closing brace."""
    i = src.index(head)
    j, depth = src.index("{", i), 0
    for k in range(j, len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if not depth:
            return src[i:k + 1] + "\n"


# ------------------------------------------------------------------------------------ the checker
def test_check_takes_the_new_keys(tmp_path):
    mm = _load("mkjjpmodes")
    d = _folder(tmp_path, {
        "title.cfg": "game = GunsNRoses\n",
        "1_ktr.mode": "start = switch_target_jam\nmultiball = 4 30\nmultiball_on = code\nhold_ball = yes\n"
                      "game_sounds = none\nstart_at = switch_scoop\ncode = ktr\n",
        "2_fx.mode": "start = switch_target_jam\ngame_sounds = fx speech\n",
    })
    open(os.path.join(d, "ktr.cpp"), "w").write('#include "jjp_mode.h"\nJM_REGISTER({ .api = JM_API });\n')
    modes, problems = mm.check_modes(d, PORT_GF)
    assert [p for p in problems if ("1_ktr" in p or "2_fx" in p) and "not built yet" not in p] == [], problems
    assert modes[0]["game_sounds"] == "none" and modes[0]["multiball_on"] == "code"


def test_check_names_what_is_wrong_with_them(tmp_path):
    mm = _load("mkjjpmodes")
    d = _folder(tmp_path, {
        "title.cfg": "game = GunsNRoses\n",
        "1.mode": "start = switch_target_jam\nmultiball = 3\nmultiball_on = code\nhold_ball = yes\n"
                  "game_sounds = music\nstart_at = switch_nope\n",
    })
    _, problems = mm.check_modes(d, PORT_GF)
    text = "\n".join(problems)
    assert "1.mode: multiball_on = code, but it has no code to call jm_multiball" in text
    assert "hold_ball" in text and "no code" in text
    assert "1.mode:5: game_sounds must be all, none, or the channels heard: fx, speech, fanfare (not music)" in text
    assert "1.mode:6: start_at not in Guns N' Roses: switch_nope" in text


def test_the_form_shows_every_new_key_once():
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    shown = [k for _, ks in CM.FORM_GROUPS for k in ks]
    for k in ("game_sounds", "hold_ball", "start_at", "multiball_on"):
        assert shown.count(k) == 1, k
        assert k in CM.LABELS
    assert CM.DEFAULTS["game_sounds"] == "all" and CM.DEFAULTS["hold_ball"] == "no"
    js = open(os.path.join(os.path.dirname(RIG), "..", "pinball_decryptor", "webui", "static", "js", "tabs",
                           "modes_jjp.js"), encoding="utf-8").read()
    assert '"multiball_on", "game_sounds"' in js             # drawn by their own widgets (PAD-1985 added music_duck after)


# ------------------------------------------------------------------------------------ the runtime
def test_api_6_has_the_two_calls_in_header_and_runtime():
    h = _src(os.path.join("modes", "sdk", "jjp_mode.h"))
    api = re.search(r"#define JM_API (\d+)\b", h)
    assert api and int(api.group(1)) >= 6                  # later versions (PAD-1973, 1982, 1987) only add calls
    assert "void jm_game_sounds(const char *which);" in h and "int jm_hold_ball(int on);" in h
    rt = _src("jjpmodes.c")
    assert re.search(r"JMAPI void jm_game_sounds\(const char \*\w+\)", rt)
    assert re.search(r"JMAPI int jm_hold_ball\(int \w+\)", rt)


def test_music_is_handed_back_only_once_it_is_not_wanted():
    rt = _src("jjpmodes.c")
    want = _func(rt, "static int music_wanted(")
    assert "game_busy_except(m)" in want and "game_busy()" not in want     # its own multiball keeps it
    assert "running_seen" in want and "music_lingers(m)" in want           # the end, the total screen
    for head in ("static void pad_end(", "static void proc_run("):
        body = _func(rt, head)
        assert "music_wanted(m)" in body, head


def test_sound_gate_lets_the_modes_own_sounds_through():
    rt = _src("jjpmodes.c")
    for sym in ("al_attach_sample_instance_to_mixer", "al_attach_audio_stream_to_mixer", "al_play_sample_instance",
                "al_set_sample_instance_playing", "al_set_audio_stream_playing"):
        assert re.search(r"\b%s\(" % sym, rt), sym
    play = _func(rt, "static void play(")
    assert "sg_ours++" in play and "sg_ours--" in play
    start = _func(rt, "static void start_mode(")
    assert 'sg_apply("its start")' in start and "hold_ball(m,1" in start.replace(" ", "")


def test_the_hold_keeps_every_kick_and_the_launch_button():
    vm = _src("jjp_vmode.c")
    gate = _func(vm, "static long vm_kick_gate(void *self, int n)\n")
    assert "if (hb.on && hb_keep(self, n)) { dw_kept(self); return 1; }" in gate
    assert "hb.act_si" in _func(vm, "static int vm_swallow(")
    rel = _func(vm, "static void hold_ball(")
    assert "vm_kick_now" in rel
    tick = _func(vm, "static void hb_tick(")
    assert "HOLD_MAX_S" in tick


def test_hold_limit_is_the_documented_one():
    mm = _load("mkjjpmodes")
    lim = re.search(r"#define HOLD_MAX_S (\d+)", _src("jjpmodes.c")).group(1)
    assert int(lim) == mm.HOLD_MAX_S == 60
    assert "after 60 s anyway" in _src("MODES.md")


HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#define POLICY_IGNORE 3
typedef struct { int music, running_seen, paused, game_modes, run, busy_other; long linger_until; } pm_t;
static long NOW;
static long now_ms(void) { return NOW; }
static int running(const pm_t *m) { return m->run; }
static int game_busy_except(const pm_t *m) { return m->busy_other; }
static void lg(const char *f, ...) { (void)f; }
#define SG_FANFARE (1u<<2)
#define SG_SPEECH (1u<<3|1u<<4)
#define SG_FX (1u<<5|1u<<6)
#define SG_ALL (SG_FANFARE|SG_SPEECH|SG_FX)
%s
%s
%s
int main(void) {
    pm_t m = {1, 1, 0, 0, 1, 0, 0};
    NOW = 1000;
    printf("%%d", music_wanted(&m));          /* running, its own multiball: wanted */
    m.busy_other = 1; printf("%%d", music_wanted(&m));        /* another game mode: not */
    m.busy_other = 0; m.paused = 1; printf("%%d", music_wanted(&m));
    m.paused = 0; m.run = 0; m.running_seen = 0; m.linger_until = 5000;
    printf("%%d", music_wanted(&m));          /* over, its total screen still up: wanted */
    NOW = 6000; printf("%%d", music_wanted(&m));             /* the total screen is over: not */
    m.running_seen = 1; printf("%%d ", music_wanted(&m));    /* asked to end, not yet torn down */
    printf("%%x %%x %%x %%x", sg_parse("f", "all"), sg_parse("f", "none"), sg_parse("f", "fx"),
           sg_parse("f", "speech fanfare"));
    return 0;
}
"""


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs Linux and gcc")
def test_music_wanted_and_game_sounds_parse_run(tmp_path):
    rt = _src("jjpmodes.c")
    src = HARNESS % (_func(rt, "static int music_lingers("), _func(rt, "static int music_wanted("),
                     _func(rt, "static unsigned sg_parse("))
    c, exe = tmp_path / "h.c", tmp_path / "h"
    c.write_text(src)
    subprocess.run(["gcc", "-O1", "-std=gnu11", "-o", str(exe), str(c)], check=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
    assert out == "100101 0 7c 1c 60", out


def test_code_gets_the_cabinet_buttons_it_names_and_every_voice_is_watched():
    """On Godfather a flipper button never reached Kiss the Ring's code (only switch_ names were
    wrapped), and the game makes more voices at boot than the sound gate's table held."""
    rt = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    names = _func(rt, "static void code_names(")
    assert "code_name_kind(buf + i" in names and '!strncmp(s, "dswitch_", 8)' in _func(rt, "static int code_name_kind(")
    assert re.search(r"#define SG_BITS (\d+)", rt) and int(re.search(r"#define SG_BITS (\d+)", rt).group(1)) >= 16
    assert ">> (64 - SG_BITS)" in _func(rt, "static sg_voice_t *sg_slot(")


def test_a_channel_is_found_through_its_object_too():
    """Godfather's channel table points at each channel's object, the mixer a field inside it
    (+0x48 on the rig): a voice on such a mixer is still on its channel, so it can be muted."""
    rt = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    ch = _func(rt, "static int sg_channel(")
    assert "if (sg_table[t] == mixer) return t;" in ch
    assert "for (int off = 0; off < 0x60; off += 8)" in ch and "sg_moff = off;" in ch
    assert "if (mute && !ours) sg_starts[" in _func(rt, "static int sg_start(")
