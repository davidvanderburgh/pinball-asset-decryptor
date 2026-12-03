"""PAD-1845: a Spike 3 machine game's own random draws are recorded and replayed too.

PAD-1825 seeded the Spike 2 framework's generator (TinyMT32) from a recorded seed at each game's start, but only in
the 32-bit runtime. Spike 3 games carry the same generator; the runtime now finds it the 64-bit way, keys rand()'s
call sites by their place in the program (a Spike 3 game is a PIE), and s3replay.sh hands the rig the seed.
Desk only; the compiled part needs a host C compiler (skipped without one)."""
import os
import re
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RUNTIME = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
S3REPLAY = os.path.join(ROOT, "tools", "spike3_emu", "s3replay.sh")


def _src():
    return open(RUNTIME, encoding="utf-8").read()


def _conditions_at(src, needle):
    """The #if conditions open where `needle` is defined."""
    stack = []
    for line in src[:src.index(needle)].splitlines():
        t = line.strip()
        if t.startswith(("#if", "#ifdef", "#ifndef")):
            stack.append(t)
        elif t.startswith("#else") and stack:
            stack[-1] = "else of " + stack[-1]
        elif t.startswith("#endif") and stack:
            stack.pop()
    return stack


def test_the_random_draws_are_built_for_spike_3_too():
    s = _src()
    for fn in ("static void rnd_arm(void)\n{", "static int rnd_rand(void)", "static unsigned rnd_current(void)",
               "static void *chip_slot("):
        conds = _conditions_at(s, fn)
        assert not any("PM_A64" in c for c in conds), (fn, conds)
    # no stubs left that would stand in for them on Spike 3
    assert "static void rnd_arm(void) {}" not in s
    # the NVRAM chip stays Spike 2's
    assert any("!PM_A64" in c for c in _conditions_at(s, "static void chip_arm(void)\n{"))


def test_a_place_that_draws_is_keyed_by_its_place_in_the_program():
    s = _src()
    body = s[s.index("static int rnd_rand(void)"):]
    body = body[:body.index("\n}\n")]
    assert "__builtin_return_address(0) - game_base" in body


def test_the_games_end_says_where_the_generator_stands():
    s = _src()
    over = s[s.index("static void rnd_game_over(void)\n{"):]
    over = over[:over.index("\n}\n")]
    assert "the game's generator stands at %08x" in over and "rnd_tmt_print()" in over
    ev = s[s.index("static void rnd_event(int id)\n{"):]
    ev = ev[:ev.index("\n}\n")]
    # after the game's start (its start picks made) and at each ball's start, for the replay check to compare
    assert "after the game's start, the game's generator stands at %08x" in ev
    assert "at ball %u's start, the game's generator stands at %08x" in ev and 'pm_event("ball_start")' in ev
    # each event the game's logic hands out in a game seeds the generator again, from the game's seed, the event and
    # its count - on the logic thread only (the bus is called from other threads too)
    assert "rnd_tmt_seed(rnd_mix(rnd_seed ^ rnd_mix(((unsigned)id << 20) ^ ++seen[id & 255])));" in ev
    assert ev.index("syscall(SYS_GETTID) != tid") < ev.index("rnd_tmt_seed(")
    assert 'if (id == pm_event("game_over")) in_game = 0;' in ev


def test_s3replay_hands_the_seed_to_the_rig_before_the_record():
    s = open(S3REPLAY, encoding="utf-8").read()
    rm = s.index('rm -f "$DUMP/pad_replay_seed"')
    cp = s.index('cp "$REC/replay_seed" "$DUMP/pad_replay_seed"')
    assert rm < cp < s.index('touch "$GO"')


@pytest.mark.parametrize("script, line, before", [
    (("spike2_emu", "watch.sh"), 'rm -f "$ROOT/dump/pad_replay_seed"', None),
    (("spike3_emu", "s3run.sh"), 'rm -f "$SD/connectivity.up/dump/pad_replay_seed"', "exec /games/"),
])
def test_every_rig_boot_drops_a_replay_seed_left_behind(script, line, before):
    # A replay cut short before its game started leaves its seed in the rig's dump, and the next game to start takes
    # it: an ordinary run (a recording, on PAD-1845's own rig) then played a replay's draws. Each boot clears it; the
    # replay scripts write theirs after the boot, once the game is in attract.
    s = open(os.path.join(ROOT, "tools", *script), encoding="utf-8").read()
    assert re.search(r"(?m)^" + re.escape(line) + r"$", s), "cleared at top level, on every boot"
    if before and before in s:
        assert s.index(line) < s.index(before)


# ---- the 64-bit finder, compiled out of the runtime and run on made-up 64-bit code ------------------------------

def _c_function(src, name, nth=-1):
    found = list(re.finditer(r"\nstatic [^\n]*\b" + name + r"\([^\n]*\)\n\{.*?\n\}\n", src, re.S))
    assert found, name
    return found[nth].group(0)


HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long pm_addr;
#define MAP_R 1u
#define MAP_X 2u
#define MAP_GAME 4u
static struct { unsigned long lo, hi; unsigned how; } maps[8];
static int n_maps;
static pm_addr rnd_tmt_init, rnd_tmt;
%(lifted)s

static unsigned *code, *data;
static unsigned movz(unsigned rd, unsigned v, int x) { return (x ? 0xd2800000u : 0x52800000u) | v << 5 | rd; }
static unsigned movk16(unsigned rd, unsigned v, int x) { return (x ? 0xf2a00000u : 0x72a00000u) | v << 5 | rd; }
static unsigned adrp(unsigned *at, unsigned rd, void *to)
{
    long d = ((long)((unsigned long)to >> 12) - (long)((unsigned long)at >> 12));
    return 0x90000000u | ((unsigned)d & 3u) << 29 | (((unsigned)d >> 2) & 0x7ffffu) << 5 | rd;
}
static unsigned add_x0(unsigned rn, void *to) { return 0x91000000u | ((unsigned)(unsigned long)to & 0xfffu) << 10 | rn << 5; }
static unsigned br(unsigned *at, unsigned *to, int link)
{
    return (link ? 0x94000000u : 0x14000000u) | ((unsigned)(to - at) & 0x03ffffffu);
}
/* a TinyMT32 init at w (its multiplier, its two parameters), or init_by_array's look (the parameters alone) */
static void tmt_at(unsigned *w, int with_mult)
{
    unsigned i = 0;
    w[i++] = 0x4a417823u;                                  /* eor w3, w1, w1, lsr #30 */
    if (with_mult) { w[i++] = movz(5, 0x8965, 0); w[i++] = movk16(5, 0x6c07, 0); }
    w[i++] = movz(4, 0x11ee, 0); w[i++] = movk16(4, 0x8f70, 0);
    w[i++] = movz(8, 0xff1f, 1); w[i++] = movk16(8, 0xfc78, 1);
    w[i++] = 0xd65f03c0u;                                  /* ret */
}
/* the framework's seeding: mov w1, w0; adrp x2, state; add x0, x2, #lo; b init */
static void seed_at(unsigned *w, unsigned *init, void *state)
{
    w[0] = 0x2a0003e1u;
    w[1] = adrp(&w[1], 2, state);
    w[2] = add_x0(2, state);
    w[3] = br(&w[3], init, 0);
}
int main(int argc, char **argv)
{
    int kind = atoi(argv[1]);
    unsigned i;
    code = aligned_alloc(4096, 16384);
    data = aligned_alloc(4096, 8192);
    for (i = 0; i < 4096; i++) code[i] = 0xd503201fu;     /* nop */
    memset(data, 0, 8192);
    maps[0].lo = (unsigned long)code; maps[0].hi = maps[0].lo + 16384; maps[0].how = MAP_R | MAP_X | MAP_GAME;
    maps[1].lo = (unsigned long)data; maps[1].hi = maps[1].lo + 8192; maps[1].how = MAP_R | MAP_GAME;
    n_maps = 2;
    tmt_at(code + 1024, kind != 3);                        /* the init (kind 3: it lacks the multiplier) */
    tmt_at(code + 1100, 0);                                /* init_by_array's look */
    seed_at(code + 64, code + 1024, data + 0x290 / 4);     /* the global state */
    /* a game's own generator on the stack: add x0, sp, #8; bl init - not the global */
    code[200] = 0x2a0003e1u; code[201] = 0x910023e0u; code[202] = br(&code[202], code + 1024, 1);
    seed_at(code + 300, code + 1100, data + 0x600 / 4);    /* the decoy seeded as a global */
    if (kind == 2) seed_at(code + 400, code + 1024, data + 0x800 / 4);   /* a second global state */
    rnd_tmt_find();
    printf("%%ld %%ld\n", rnd_tmt_init ? (long)((unsigned *)rnd_tmt_init - code) : -1,
           rnd_tmt ? (long)((char *)rnd_tmt - (char *)data) : -1);
    return 0;
}
"""


@pytest.fixture(scope="module")
def finder(tmp_path_factory):
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        pytest.skip("no host C compiler")
    s = _src()
    lifted = "".join(_c_function(s, n) for n in ("maps_has", "code_word64", "rnd_movz_pair", "rnd_is_tmt_init_a64",
                                                 "rnd_adrp_x0", "rnd_branch64_to"))
    lifted += _c_function(s, "rnd_tmt_find", -1)          # the 64-bit one follows the 32-bit one
    d = tmp_path_factory.mktemp("pad1845")
    c = d / "h.c"
    c.write_text(HARNESS % {"lifted": lifted})
    exe = d / "h"
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-function", "-o", str(exe), str(c)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr

    def run(kind):
        out = subprocess.run([str(exe), str(kind)], capture_output=True, text=True, timeout=30).stdout.split()
        return int(out[0]), int(out[1])
    return run


def test_the_64_bit_finder_takes_the_one_global_generator(finder):
    assert finder(1) == (1024, 0x290)


def test_a_second_global_generator_leaves_the_draws_the_games_own(finder):
    assert finder(2) == (-1, -1)


def test_an_init_without_tinymts_multiplier_is_not_taken(finder):
    assert finder(3) == (-1, -1)


# ---- the game's draw function, found the same way and hooked: each place that picks draws from its own stream ----

BELOW = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long pm_addr;
#define MAP_R 1u
#define MAP_X 2u
#define MAP_GAME 4u
static struct { unsigned long lo, hi; unsigned how; } maps[8];
static int n_maps;
static pm_addr rnd_tmt_init, rnd_tmt, rnd_below;
%(lifted)s

static unsigned *code, *data;
static unsigned adrp(unsigned *at, unsigned rd, void *to)
{
    long d = ((long)((unsigned long)to >> 12) - (long)((unsigned long)at >> 12));
    return 0x90000000u | ((unsigned)d & 3u) << 29 | (((unsigned)d >> 2) & 0x7ffffu) << 5 | rd;
}
static unsigned bl(unsigned *at, unsigned *to) { return 0x94000000u | ((unsigned)(to - at) & 0x03ffffffu); }
/* adrp x8, got; ldr x0, [x8, #slot]; mov w1, #6; bl f */
static void got_call(unsigned *w, void *slot, unsigned *f)
{
    w[0] = adrp(&w[0], 8, slot);
    w[1] = 0xf9400000u | (((unsigned)(unsigned long)slot & 0xfffu) / 8) << 10 | 8u << 5;
    w[2] = 0x528000c1u;
    w[3] = bl(&w[3], f);
}
/* adrp x9, state; add x0, x9, #lo; bl f */
static void add_call(unsigned *w, void *state, unsigned *f)
{
    w[0] = adrp(&w[0], 9, state);
    w[1] = 0x91000000u | ((unsigned)(unsigned long)state & 0xfffu) << 10 | 9u << 5;
    w[2] = bl(&w[2], f);
}
/* "a number below n": cmp w1, #1; ...; TinyMT's tempering add (or not); ...; ret */
static void below_at(unsigned *w, int tempers)
{
    w[0] = 0x7100043fu;
    if (tempers) w[9] = 0x0b4520e4u;                       /* add w4, w7, w5, lsr #8 */
    w[20] = 0xd65f03c0u;
}
int main(int argc, char **argv)
{
    int kind = atoi(argv[1]);
    unsigned i, sites = kind == 3 ? 2 : 5;
    void *slot;
    code = aligned_alloc(4096, 16384);
    data = aligned_alloc(4096, 8192);
    for (i = 0; i < 4096; i++) code[i] = 0xd503201fu;     /* nop */
    memset(data, 0, 8192);
    maps[0].lo = (unsigned long)code; maps[0].hi = maps[0].lo + 16384; maps[0].how = MAP_R | MAP_X | MAP_GAME;
    maps[1].lo = (unsigned long)data; maps[1].hi = maps[1].lo + 8192; maps[1].how = MAP_R | MAP_GAME;
    n_maps = 2;
    rnd_tmt = (pm_addr)(data + 0x290 / 4);
    rnd_tmt_init = (pm_addr)(code + 3000);
    slot = data + 0x1100 / 4;                              /* the GOT slot holding the generator's address */
    *(pm_addr *)slot = rnd_tmt;
    *(pm_addr *)(data + 0x1108 / 4) = (pm_addr)(data + 0x600 / 4);   /* another slot: something else */
    below_at(code + 2000, kind != 2);
    below_at(code + 2100, 1);                              /* a decoy with the same look */
    for (i = 0; i < sites; i++)
        if (kind == 4) add_call(code + 100 + 16 * i, (void *)rnd_tmt, code + 2000);
        else got_call(code + 100 + 16 * i, slot, code + 2000);
    got_call(code + 400, slot, code + 2100);               /* one place calls the decoy */
    for (i = 0; i < 6; i++) got_call(code + 500 + 16 * i, data + 0x1108 / 4, code + 2100);   /* not the generator */
    for (i = 0; i < 6; i++) got_call(code + 700 + 16 * i, slot, code + 3000);                /* the init's callers */
    rnd_below_find();
    printf("%%ld\n", rnd_below ? (long)((unsigned *)rnd_below - code) : -1);
    return 0;
}
"""


@pytest.fixture(scope="module")
def below(tmp_path_factory):
    cc = next((c for c in ("gcc", "cc", "clang") if shutil.which(c)), None)
    if not cc:
        pytest.skip("no host C compiler")
    s = _src()
    lifted = "".join(_c_function(s, n) for n in ("maps_has", "code_word64", "rnd_branch64_to"))
    lifted += _c_function(s, "rnd_below_find", -1)
    d = tmp_path_factory.mktemp("pad1845b")
    c = d / "b.c"
    c.write_text(BELOW % {"lifted": lifted})
    exe = d / "b"
    r = subprocess.run([cc, "-std=gnu17", "-O1", "-Wall", "-Wno-unused-function", "-o", str(exe), str(c)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr

    def run(kind):
        return int(subprocess.run([str(exe), str(kind)], capture_output=True, text=True, timeout=30).stdout)
    return run


def test_the_draw_function_is_the_one_most_places_call_with_the_generator(below):
    # the init (more callers) is never it, nor a function called with something else
    assert below(1) == 2000


def test_the_draw_function_found_by_adrp_and_add_too(below):
    assert below(4) == 2000


def test_a_target_without_tinymts_tempering_is_not_taken(below):
    # the most-called one has no tempering step: nothing hooked (not the decoy either)
    assert below(2) == -1


def test_too_few_places_hook_nothing(below):
    assert below(3) == -1


def test_the_hook_reseeds_from_the_places_own_stream():
    s = _src()
    hk = s[s.index("static void on_rnd_below(pm_reg *r)\n{"):]
    hk = hk[:hk.index("\n}\n")]
    assert "(pm_addr)r[0] != rnd_tmt" in hk and "rnd_epoch" in hk
    assert "rnd_tmt_seed(rnd_draw(ep, (unsigned long)(r[PM_REG_LR] - game_base)" in hk
    arm = s[s.index("static void rnd_arm(void)\n{"):]
    arm = arm[:arm.index("\n}\n")]
    assert arm.index("rnd_tmt_find();") < arm.index("rnd_below_find();") < arm.index("hook(rnd_below, on_rnd_below)")
