"""PAD-1996: a JJP mode's coils are found on every boot.

Godfather 02.03 (rig, JJP_MODEL=ce), four boots of the same Kiss the Ring
runtime: on one the install's look found the shaker, the topper flash and the
knocker missing from the game's coil_table ("not in the game's coil table: not
fired") and every jm_pulse of that power-up was refused.  The table is the
game's own and is not complete at that look on every boot, so a coil it does
not hold yet is looked for again until it does, and a mode's pulse or hold of
it looks too.  The coils the game's trough and plunger use (hook_*_coil) are
read at each use, as the game may set them after the install.

The second half: a mode's multiball once served no ball.  The runtime now says,
3 s after its request, how many kicks the game asked of each ball device, so a
lost request and a device that did not fire can be told apart.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")


def _src(name):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


def _fn(src, head):
    i = src.index(head + "\n{")
    j = src.index("\n}\n", i)
    return src[i:j + 3]


def test_a_coil_missing_at_install_is_not_written_off():
    body = _fn(_src("jjpmodes.c"), "static void resolve_coils(void)")
    # the old one-shot look cleared pulse_ok/hold_ok on a miss: never fired again
    assert "is not in the game's coil table: not fired" not in body
    miss = body[body.index("if (!coil_find(&wcs[i]))"):]
    miss = miss[:miss.index("}")]
    assert "pulse_ok" not in miss and "hold_ok" not in miss
    assert "looked for again until it is" in body
    assert "coil_late" in body and "pthread_create" in body


def test_the_late_look_runs_until_every_coil_is_found():
    body = _fn(_src("jjpmodes.c"), "static void *coil_late(void *arg)")
    assert "for (;;)" in body
    assert "coil_find(&wcs[i])" in body
    assert "pthread_mutex_lock(&coil_mu)" in body
    # it stops only when nothing is left, and slows down (never stops) after a minute
    assert re.search(r"if \(!n\) \{[^}]*return NULL;", body)
    assert "60000 ? 100000 : 5000000" in body


def test_a_found_late_coil_says_when():
    body = _fn(_src("jjpmodes.c"), "static int coil_find(wc_t *c)")
    assert "in the table %.1f s after the first look" in body
    assert "coil_tab[k] != o" in body


def test_a_pulse_or_hold_of_a_coil_not_found_yet_looks_again():
    src = _src("jjpmodes.c")
    fire = _fn(src, "static void coil_fire(pm_t *m, int ci, int ms, const char *why)")
    hold = _fn(src, "static void coil_hold(pm_t *m, const char *why)")
    for body in (fire, hold):
        assert "coil_find(c)" in body
        assert "not in the game's coil table (yet)" in body
        assert "ball_coil_of(c->obj)" in body
    # a coil's object is read only after the look: no `!c->obj` short cut left
    assert "!c->obj ||" not in fire and "!c->obj ||" not in hold


def test_the_games_ball_coils_are_read_at_each_use():
    src = _src("jjpmodes.c")
    of = _fn(src, "static const char *ball_coil_of(void *o)")
    assert "*ball_hook[b] == o" in of
    body = _fn(src, "static void resolve_coils(void)")
    assert "ball_hook[i] = sym(ball_hook_name[i])" in body


def test_a_multiball_says_what_the_game_asked_of_its_ball_devices():
    src = _src("jjpmodes.c")
    serve = _fn(src, "static void serve_multiball(pm_t *m, const char *why)")
    assert serve.index("mb_kicks_mark()") < serve.index("mb_request(")
    assert "t - m->mb_served_at >= 3000" in src and "mb_check(m)" in src
    vm = _src("jjp_vmode.c")
    gate = _fn(vm, "static long vm_kick_gate(void *self, int n)")
    # counted only when the kick goes to the game's device, not when a hold keeps it
    assert gate.index("hb_keep(self, n)) { dw_kept(self); return 1; }") < gate.index("vm_kick_count(self)")
    assert "vm_kick_count(self)" in _fn(vm, "static void vm_kick_now(void *self, int n)")
    check = _fn(vm, "static void mb_check(pm_t *m)")
    assert "MULTIBALL after 3 s" in check and "kicks the game asked for since" in check
    assert '"NONE"' in check and "not watched (no kick gates on this title)" in check


def test_a_kick_at_the_moment_the_hold_lets_go_is_never_lost():
    vm = _src("jjp_vmode.c")
    keep = _fn(vm, "static int hb_keep(void *self, int n)")
    # kept only while the hold is on, checked under the lock the release takes
    assert keep.index("pthread_mutex_lock(&hb_mu)") < keep.index("if (!hb.on) kept = 0;")
    assert "return kept;" in keep
    rel = _fn(vm, "static void hold_ball(pm_t *m, int on, const char *why)")
    lock = rel.index("pthread_mutex_lock(&hb_mu)")
    assert lock < rel.index("__atomic_store_n(&hb.on, 0") < rel.rindex("hb.nkept = 0;") < rel.index("pthread_mutex_unlock(&hb_mu)")
    # the kept kicks are made from the copy, after the lock is let go
    assert rel.index("pthread_mutex_unlock(&hb_mu)") < rel.index("vm_kick_now(ks[k].o")
