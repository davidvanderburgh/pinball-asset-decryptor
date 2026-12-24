"""PAD-1991: Kiss the Ring on Godfather, the narrator lines and the game underneath.

Two things the film showed came from the game, not the mode:

* The narrator lines were cut short.  The game's sound_force_speech
  (family_select_award_func at the scoop, and proc_loop) calls
  JJPSoundChannel::kill_all_sounds, which stopped the mode's line on the
  speech channel the mode had taken.  The runtime now refuses a stop by the
  game of a sound of ours on a channel the mode owns, and counts how many of
  the mode's own sounds ran to their end.
* The game ran its own awards under the wizard mode.  David: "make sure the
  wizard mode doesn't stack with any other modes of any kind."  The start gate
  refused the Mode (Market Day), but family_select_award_func had already put
  up its newspaper headline.  While a mode of ours holds the game off, the
  game's *_award_func functions are shut and give back their bytes after.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")


def _src(name="jjpmodes.c"):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


def _body(c, head):
    i = c.index(head)
    return c[i:c.index("\n}\n", i)]


# ---- the mode's sounds: the game may not cut them --------------------------

def test_the_game_cannot_stop_a_sound_of_ours_on_a_channel_the_mode_owns():
    c = _src()
    g = _body(c, "static int sg_game_may_stop(void *v)")
    assert "sg_ours > 0" in g and "!sg_mute" in g            # our own stops and an unmuted game go by
    assert "sg_mute" in g and "sg_kept++" in g and "return 0;" in g
    assert "kept playing: the game stopped it (%s), but its channel %d is the mode's now" in g
    stop = _body(c, "bool al_stop_sample_instance(")
    assert "if (!sg_game_may_stop(i)) return true;" in stop
    play = _body(c, "bool al_set_sample_instance_playing(")
    assert "if (!on && !sg_game_may_stop(i)) return true;" in play


def test_the_log_counts_the_mode_sounds_that_ran_to_their_end():
    c = _src()
    assert ("mode sound: %lu of %lu of its own sounds ran to their end, %lu cut; "
            "%lu stop(s) by the game refused") in c
    tick = _body(c, "static void ov_tick(void)")
    assert '"no stop call (its voice went quiet)"' in tick     # a voice that went quiet early is a cut


# ---- the game's awards: shut while a mode of ours holds the game -----------

def test_install_hold_also_finds_the_games_award_functions():
    c = _src()
    hold = _body(c, "static void install_hold(void)")
    assert hold.rstrip().endswith("award_install();")
    inst = _body(c, "static void award_install(void)\n{")
    assert "walk_dynsym_type(STT_FUNC, cb_awards)" in inst
    cb = _body(c, "static void cb_awards(")
    assert '"_award_func", 11' in cb and 'strncmp(name, "_Z", 2)' in cb   # free functions named *_award_func
    assert '"5awardE", 7' in cb and '"ModeManager", 11' in cb             # and a mode manager's award()


def test_award_name_match_reads_the_mangled_length():
    """cb_awards reads _Z<len><name> (ends in _award_func) and _ZN<len><...ModeManager>5awardE.
    jjpport.award_name is the same rule on the file (the port report's hold.award_functions)."""
    import sys
    sys.path.insert(0, JJP)
    import jjpport
    match = jjpport.award_name
    assert match("_Z24family_select_award_funcb") == "family_select_award_func"
    assert match("_Z27itf_button_award_func_xv") is None                   # the name must END in _award_func
    assert match("_Z21itf_button_award_funcv") == "itf_button_award_func"  # Guns N' Roses' action button awards
    assert match("_ZN15JobsModeManager5awardEv") == "JobsModeManager::award"
    assert match("_ZN11ModeManager12award_if_litEv") is None
    assert match("_ZN11ModeManager5awardEv") == "ModeManager::award"
    assert match("_ZN9ExtraBall5awardEv") is None             # an extra ball still pays
    assert match("_ZN14RedemptionTask5awardEv") is None       # and tickets
    assert match("_Z18sound_force_speechP11SoundEffect") is None
    assert match("_ZN4Mode5startEv") is None
    assert match("_ZN10CompoundMB11award_locksEi") == "CompoundMB::award_locks"   # PAD-2437: a lock too
    assert match("_ZN7Baptism10award_lockEv") == "Baptism::award_lock"
    assert match("_ZN7Baptism15award_lock_showEv") is None
    assert match("_Z28family_select_award_func_oldv") is None
    c = _src()
    assert "while (*n >= '0' && *n <= '9') len = len * 10 + (*n++ - '0');" in c
    assert "#define MAX_AWARDS %d" % jjpport.MAX_AWARDS in c


def test_the_port_report_lists_the_award_functions_from_the_file():
    """jjpport's hold report names what the gate will shut, read off the file (functions of 16+ bytes only,
    as cb_awards), and the tool prints it."""
    import sys
    sys.path.insert(0, JJP)
    import jjpport

    class Elf:
        syms = {"_Z24family_select_award_funcb": (0x1000, 64), "_ZN11ModeManager5awardEv": (0x2000, 300),
                "_Z15tiny_award_funcv": (0x3000, 8), "_Z22data_named_award_funcv": (0x4000, 64),
                "_ZN9ExtraBall5awardEv": (0x5000, 80)}
        funcs = {"_Z24family_select_award_funcb", "_ZN11ModeManager5awardEv", "_Z15tiny_award_funcv",
                 "_ZN9ExtraBall5awardEv"}
    assert jjpport.award_functions(Elf()) == ["family_select_award_func", "ModeManager::award"]
    src = open(os.path.join(JJP, "jjpport.py"), encoding="utf-8").read()
    assert '("award_functions", award_functions(e))' in src
    assert "hold: award gate shuts %d function(s)" in src
    elf = open(os.path.join(JJP, "jjpelf.py"), encoding="utf-8").read()
    assert "if _info & 0xf == 2:" in elf and "self.funcs.add(name)" in elf


def test_the_gate_shuts_and_opens_on_the_proc_thread_never_under_a_running_award():
    c = _src()
    sync = _body(c, "static void award_sync(void)")
    assert "h0 = holder(0)" in sync and ": h0 != NULL" in sync   # PAD-2437: a lock award has its own rule
    assert "backtrace(fr, 64)" in sync and "/* next tick */" in sync
    assert "b[0] = 0x48; b[1] = 0xb8;" in sync and "b[10] = 0xff; b[11] = 0xe0;" in sync   # movabs rax; jmp rax
    assert "memcpy(b, awards[i].orig, 12)" in sync           # the game's own bytes go back
    tick = _body(c, "static void starts_tick(const char *via, int force)")
    assert "if (hold_wanted) award_sync();" in tick
    assert tick.index("if (hold_wanted) award_sync();") < tick.index("pthread_mutex_unlock(&mu);")
    held = _body(c, "static long award_held(int i)")
    assert "HELD OFF the game's award %s: \\\"%s\\\" is running%s (%u refused; asked by %s)" in held
    assert "return 0;" in held


def test_every_award_slot_has_its_own_gate():
    c = _src()
    m = re.search(r"#define MAX_AWARDS (\d+)", c)
    assert m and int(m.group(1)) == 48
    assert "AG8(1) AG8(2) AG8(3) AG8(4) AG8(5) AG8(6)" in c   # 6 x 8 gates
    assert "{ AGP8(1), AGP8(2), AGP8(3), AGP8(4), AGP8(5), AGP8(6) }" in c


def test_modes_md_says_the_game_awards_are_held_too():
    md = _src("MODES.md")
    assert "award" in md and "game_modes = hold" in md
