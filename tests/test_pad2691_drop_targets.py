"""PAD-2691: Mode Blocks stand drop targets up and knock them down on Jersey Jack, Pinball Brothers, Spooky, Barrels of Fun and
American Pinball: the groups name coils and switches the game has, the compiler writes them, and every runtime fires a coil only when it
is needed, one at a time, and says so. The games themselves: tools/spooky_emu/modes/proc/proof_pad2691.py in the emulators."""
import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
import test_pad2039_spooky_blocks as T39  # noqa: E402
from test_pad2039_spooky_blocks import godot, mk, standin  # noqa: E402,F401  (fixtures)
from pinball_decryptor.plugins.jjp import block_drops as DR, block_modes as BM  # noqa: E402

PORTS = [p for d in ("jjp_emu/modes", "pb_modes", "spooky_emu/modes", "bof_emu/modes", "proc_modes")
         for p in sorted(glob.glob(os.path.join(ROOT, "tools", *d.split("/"), "ports", "*.json")))]
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs Linux gcc")


def _port(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(autouse=True)
def _folders_put_back(monkeypatch, tmp_path):
    """proof_pad2691.py points every maker's modes folder at its own: put back, or the worker's next tests open them."""
    for k in ("PB", "SPOOKY", "AP", "BOF", "JJP"):
        monkeypatch.setenv("PAD_%s_MODES_DIR" % k, str(tmp_path / "home"))


def _proof():
    spec = importlib.util.spec_from_file_location(
        "pad_proof2691", os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "proof_pad2691.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ============================================================================ the table and the compiler
def test_every_group_is_made_of_the_games_own_coils_and_switches():
    seen = set()
    for path in PORTS:
        port = _port(path)
        names = lambda k: {(c.get("name") or c.get("symbol")) if isinstance(c, dict) else c for c in port.get(k) or []}    # noqa: E731
        coils, sws = names("coils"), names("switches")
        for g in DR.drops(port):
            seen.add(os.path.basename(path).split("-")[0])
            assert g["units"], (path, g["name"])
            for u in g["units"]:
                assert u["up"] in coils and (not u["down"] or u["down"] in coils), (path, u)
                assert set(u["switches"]) <= sws and u["down_is"] in (0, 1), (path, u)
            assert g["knock"] == all(u["down"] for u in g["units"]), (path, g["name"])
    assert seen == {"Godfather", "EltonJohn", "Hobbit", "ToyStory", "WizardOfOz", "predator", "abba", "queen", "alien", "alice_cooper",
                    "rick_and_morty", "beetlejuice", "evil_dead", "halloween_78", "ultraman", "texas_chainsaw", "scooby_doo",
                    "legends_of_tera", "dune", "labyrinth", "winchester", "bonjovi", "bbq", "hot_wheels", "oktoberfest"}


def _prog(*do):
    return {"v": 1, "vars": [], "scripts": [{"hat": {"kind": "mode_start"}, "do": list(do)}]}


def _drop(what="*", to="up"):
    return {"op": "drop", "what": what, "to": to}


def _find(name):
    return _port(next(p for p in PORTS if os.path.basename(p).startswith(name + "-")))


def test_jersey_jacks_code_names_the_coil_and_its_switches():
    port = _find("Godfather")
    cpp = BM.to_cpp(_prog(_drop(), _drop("bad_guy", "down")), "A", "a", port=port)
    assert 'jm_drop(1, "coil_bad_guy_drop_target_up", "switch_drop_target");' in cpp
    assert 'jm_drop(1, "coil_right_drop_target_up", "switch_r_drop_target");' in cpp
    assert 'jm_drop(0, "coil_bad_guy_drop_target_down", "switch_drop_target");' in cpp
    assert "jm_drop(" not in BM.to_cpp(_prog(_drop()), "A", "a", port={"title": "Wonka"})       # carried to a game with none


def test_the_check_says_what_a_game_cannot_do():
    names = {"kit": "jjp", "drops": DR.choices(_find("EltonJohn"))}
    assert BM.problems(_prog(_drop(), _drop("rocketman", "down")), names) == []
    for bad in (_drop("three_bank", "down"), _drop("bad_guy"), _drop("*", "down")):
        assert BM.problems(_prog(bad), names), bad
    assert BM.problems(_prog(_drop()), {"kit": "jjp", "drops": []})


def test_the_block_is_offered_only_where_the_game_has_such_a_coil(mk):  # noqa: F811
    S = mk.spk()
    for label, there in ((T39.RM, True), (T39.UNITY[2], True), (T39.LOONEY[0], True), (T39.PINHECK[0], False)):
        assert ("drop" in S.catalogue(mk.load_port(label))["ops"]) == there, label


# ============================================================================ the runtimes' own queue, on stand-in games
def _lines(text, name="DROP"):
    return [ln.split("drop targets, coil ", 1)[1].strip() for ln in text.splitlines() if "%s: drop targets, coil " % name in ln]


def _stage(maker, label, out, *groups):
    import contextlib
    import io
    got = io.StringIO()
    with contextlib.redirect_stdout(got):
        rc = _proof().main(maker, label, str(out), *groups)
    assert rc == 0, rc
    text = got.getvalue()
    units = [ln[5:].split("|") for ln in text.splitlines() if ln.startswith("UNIT=")]
    return re.search("^PAD=(.*)$", text, re.M).group(1), re.search("^START=(.*)$", text, re.M).group(1), units


def _wires(port, group):
    """The group's coils wired to its switches: up takes them off, down makes them."""
    steps = []
    for to in ("up", "down"):
        for coil, sws, down_is in DR.moves(port, group, to)[1]:
            steps += ["wire:%s:%s:%d" % (coil.replace(" ", "~"), s, down_is if to == "down" else 1 - down_is) for s in sws]
    return steps


def _unity(standin, pad, steps):  # noqa: F811
    run, path, exe = standin
    got = run("mono '%s' '%s' x %s" % (path(str(exe)), path(os.path.join(pad, "modes")),
                                       " ".join("'%s'" % s.replace("~", " ") for s in steps)))
    assert got.returncode == 0, got.stdout + got.stderr
    return got.stdout


def _godot(godot, pad, steps):  # noqa: F811
    (run, path), proj = godot
    got = run(["--headless", "--path", path(str(proj)), "--script", path(os.path.join(T39.GODOT_DIR, "BlocksStandIn.gd")), "--",
               path(os.path.join(T39.GODOT_DIR, "pad_blocks.gd")), path(os.path.join(pad, "modes")), "x"]
              + [s.replace("~", " ") for s in steps])
    assert got.returncode == 0 and "SCRIPT ERROR" not in got.stdout + got.stderr, got.stdout + got.stderr
    return got.stdout


def _story(port, start, group, down):
    """The target is down; the mode stands it up, knocks it down, asks again, stands it up."""
    first = [s for _c, sws, is_ in DR.moves(port, group, "up")[1] for s in (("on:%s" if is_ else "off:%s") % x for x in sws)]
    return first + (_wires(port, group) if down else []) + [start, "wait:22"]


def _check_run(text, up, down):
    assert _lines(text) == ["%s: up" % up, "%s: down" % down, "%s: already down" % down, "%s: up" % up], text


@pytest.mark.parametrize("label, group", [("evil_dead-2026.07.15", "cabin_front"), ("texas_chainsaw-1.00", "drop_target"),
                                          ("beetlejuice-2026.09.15.11", "right")])
def test_unity_stands_up_and_knocks_down(standin, mk, tmp_path, label, group):  # noqa: F811
    pad, start, _u = _stage("spooky", label, tmp_path, group, group)
    port = mk.load_port(label)
    text = _unity(standin, pad, _story(port, start, group, True))
    _check_run(text, DR.moves(port, group, "up")[1][0][0], DR.moves(port, group, "down")[1][0][0])


def test_godot_and_unity_say_the_same(godot, standin, mk, tmp_path):  # noqa: F811
    label = T39.LOONEY[0]
    pad, start, _u = _stage("spooky", label, tmp_path, "drop_target", "drop_target")
    port = mk.load_port(label)
    steps = _story(port, start, "drop_target", True)
    text = _godot(godot, pad, steps)
    _check_run(text, DR.moves(port, "drop_target", "up")[1][0][0], DR.moves(port, "drop_target", "down")[1][0][0])
    assert _lines(text) == _lines(_unity(standin, pad, steps))


def test_a_stuck_target_gets_three_tries_and_a_tilt_none(godot, standin, mk, tmp_path):  # noqa: F811
    label = T39.LOONEY[0]
    pad, start, _u = _stage("spooky", label, tmp_path, "drop_target")
    port = mk.load_port(label)
    up = DR.moves(port, "drop_target", "up")[1][0][0]
    steps = _story(port, start, "drop_target", False)
    steps[-1] = "wait:8"
    for text in (_godot(godot, pad, steps), _unity(standin, pad, steps)):
        assert _lines(text) == ["%s: not up after 3 tries" % up], text
    steps[-1:] = ["tilt", "wait:3"]
    for text in (_godot(godot, pad, steps), _unity(standin, pad, steps)):
        assert _lines(text) == ["%s: left alone (no ball in play)" % up], text


def _queue():
    pbk = T39._load("pad_padblocks_2691", os.path.join(T39.MODES, "proc", "padblocks_proc.py"))

    class Host(object):
        def __init__(self):
            self.on, self.live, self.said, self.fired, self.now, self.does = {}, True, [], [], 0.0, {}

        def playing(self):
            return self.live

        def switch_on(self, n):
            return self.on.get(n)

        def log(self, t):
            self.said.append(t.split("coil ", 1)[1])

        def coil(self, _m, c, _ms):
            self.fired.append((round(self.now, 2), c))
            self.on.update(self.does.get(c, {}))
    h = Host()
    q = pbk.Drops(h)

    def run(s):
        for _ in range(int(s * 20)):
            h.now += 0.05
            q.tick(h.now)
    return h, q, run


def test_p_roc_fires_what_is_needed_one_at_a_time():
    h, q, run = _queue()
    m = {"name": "M"}
    h.on = {"a": True, "b": True, "c": False}
    h.does = {"A": {"a": False}, "B": {"b": False}}
    for c in "ABC":
        q.ask(m, 1, c, 1, [c.lower()])
    q.ask(m, 1, "D", 1, [])                              # nothing says where it is: once
    run(6)
    assert [c for _t, c in h.fired] == ["A", "B", "D"] and h.fired[1][0] - h.fired[0][0] >= 0.3
    assert sorted(h.said) == ["A: up", "B: up", "C: already up", "D: asked up"]


def test_p_roc_the_last_word_counts_and_no_ball_means_no_coil():
    h, q, run = _queue()
    m = {"name": "M"}
    h.on = {"a": False}
    q.ask(m, 0, "DOWN", 1, ["a"])
    q.ask(m, 1, "UP", 1, ["a"])
    run(3)
    assert h.fired == [] and h.said == ["UP: already up"]
    h.live = False
    q.ask(m, 0, "DOWN", 1, ["a"])
    run(1)
    assert h.fired == [] and h.said[-1] == "DOWN: left alone (no ball in play)"


def test_p_roc_plays_the_proof_mode(mk, tmp_path, monkeypatch):  # noqa: F811
    port = mk.load_port(T39.RM)
    pad, start, _u = _stage("spooky", T39.RM, tmp_path, "left", "left")
    logf = tmp_path / "padmodes.log"
    monkeypatch.setenv("PAD_MODES_LOG", str(logf))
    pm = T39._load("pad_padmodes_2691", os.path.join(pad, "padmodes_proc.py"))
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    game = T39._Game(port)
    made = {"leftDrop": True}
    for sw in game.switches:
        monkeypatch.setattr(sw, "is_active", lambda *a, _n=sw.name: made.get(_n, False), raising=False)
    modes, title = pm.load_modes(game, os.path.join(pad, "modes"))
    monkeypatch.setattr(pm, "panel_layer", lambda *a, **k: None)
    r = pm._runtime_class(T39._Mode)(game, modes, title)

    def wait(secs):
        for _ in range(int(secs * 20)):
            clock[0] += 0.05
            n = len(game.calls)
            r.mode_tick()
            for call in game.calls[n:]:
                if "leftDropReset" in str(call):
                    made["leftDrop"] = False
                if "leftDropKnockdown" in str(call):
                    made["leftDrop"] = True
    r.evt_game_starting()
    r.evt_ball_starting()
    wait(1)
    r.pad_switch(T39._Sw(start))
    wait(24)
    _check_run(logf.read_text(), "leftDropReset", "leftDropKnockdown")


# ============================================================================ the C runtimes' own queue
def _cut(text, a, b):
    i = text.index(a)
    return text[i:text.index("\n}\n", text.index(b, i)) + 3]


def _c(tmp_path, prog):
    (tmp_path / "t.c").write_text(prog, encoding="utf-8", newline="\n")
    exe = str(tmp_path / "t")
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wno-unused", "-fsanitize=address,undefined", "-o", exe, str(tmp_path / "t.c")], check=True)
    r = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.splitlines()


C_HEAD = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdarg.h>
static void lg(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); printf("\n"); }
"""


@needs_gcc
def test_pinball_brothers_queue(tmp_path):
    q = _cut(_src("tools", "padvm", "pbblocks.h"), "#define PB_DROPS", "static void pb_drop_tick(int live)")
    out = _c(tmp_path, C_HEAD + r"""
#define say lg
static double T = 100; static double now_s(void) { return T; }
static struct { struct { const char *title; } m[2]; } PM = {{{"M"}, {"N"}}};
static struct { unsigned char down[256], told[256]; } PL;
static int works = 1;
static void pm_coil(int c) { if (works) for (int k = 0; k < 256; k++) if (k / 10 == c) PL.down[k] = 0; }
""" + q + r"""
static void run(double s, int live) { for (double e = T + s; T < e; T += 0.016) pb_drop_tick(live); }
int main(void) {
    int a[] = {31, 32}, b[] = {41}, c[] = {51}, u[] = {61};
    PL.told[31] = PL.told[32] = PL.told[41] = PL.told[51] = 1; PL.down[32] = PL.down[51] = 1;
    pb_drop_ask(0, 1, 3, 1, 2, a); pb_drop_ask(0, 1, 4, 1, 1, b); pb_drop_ask(0, 1, 5, 1, 1, c); pb_drop_ask(0, 1, 6, 1, 1, u);
    run(3, 1); lg("--");
    works = 0; PL.down[31] = 1; pb_drop_ask(1, 1, 3, 1, 2, a); run(6, 1); lg("--");
    pb_drop_ask(0, 1, 3, 1, 2, a); run(0.5, 0); lg("--");
    PL.told[31] = 0; PL.down[31] = 0; PL.down[32] = 1; pb_drop_ask(0, 1, 3, 1, 2, a); run(6, 1); return 0; }
""")
    say = lambda c, w: "modes: M: drop targets, coil %d: %s" % (c, w)     # noqa: E731
    first, second, third, fourth = "\n".join(out).split("\n--\n")
    first = first.splitlines()
    assert say(4, "already up") in first and say(3, "up") in first and say(5, "up") in first and say(6, "asked up") in first
    assert [ln for ln in first if "fires" in ln] == ["modes: M: drop targets up: coil %d fires (try 1)" % c for c in (3, 5, 6)]
    assert [ln[-7:] for ln in second.splitlines()[:-1]] == ["(try 1)", "(try 2)", "(try 3)"]
    assert second.endswith("modes: N: drop targets, coil 3: not up after 3 tries")
    assert third == say(3, "left alone (no ball in play)")
    assert fourth.endswith(say(3, "not up after 3 tries"))       # the board has not said about 31, but 32 is down


@needs_gcc
def test_jersey_jacks_queue(tmp_path):
    src = _src("tools", "jjp_emu", "jjpmodes.c")
    defs = "\n".join(re.findall(r"^#define (?:DROPS_MAX|DROP_SW|SWITCH_\w+)\b.*$", src, re.M))
    q = _cut(src, "static struct { pm_t *m; int up, ci, n, tries;", "static void drop_tick(int live, long t)")
    out = _c(tmp_path, C_HEAD + r"""
#define MAX_COILS 8
typedef struct { char name[32]; } pm_t;
static struct { const char *name; } wcs[MAX_COILS] = {{"up_a"}, {"down_a"}, {"up_b"}};
static unsigned char A[128], B[128]; static int works = 1;
static int coil_fire(pm_t *m, int ci, int ms, const char *why);
""" + defs + "\n" + q + r"""
static int coil_fire(pm_t *m, int ci, int ms, const char *why) { lg("fire %s, %s", wcs[ci].name, why);
    if (works) { if (ci == 0) A[SWITCH_MADE] = 1; if (ci == 1) A[SWITCH_MADE] = 0; if (ci == 2) B[SWITCH_MADE] = 0; } return 1; }
static long T = 100000;
static void run(long ms, int live) { for (long e = T + ms; T < e; T += 14) drop_tick(live, T); }
int main(void) {
    pm_t m = {"M"}; const volatile unsigned char *a[] = {A}, *b[] = {B};
    A[SWITCH_FLAGS] = 3; A[SWITCH_MADE] = 0;     /* A is a beam wired the other way round (The Godfather's), and down; B is plain, and up */
    drop_ask(&m, 1, 0, 1, a); drop_ask(&m, 1, 2, 1, b); run(3000, 1); lg("--");
    drop_ask(&m, 0, 1, 1, a); run(2000, 1); drop_ask(&m, 0, 1, 1, a); run(2000, 1); lg("--");
    works = 0; drop_ask(&m, 1, 0, 1, a); run(6000, 1); lg("--");
    drop_ask(&m, 1, 0, 1, a); run(100, 0); return 0; }
""")
    a, b, c, d = [x.splitlines() for x in "\n".join(out).split("\n--\n")]
    assert a == ["fire up_a, drop targets up", '"M" drop targets: up_b already up', '"M" drop targets: up_a up']
    assert b == ["fire down_a, drop targets down", '"M" drop targets: down_a down', '"M" drop targets: down_a already down']
    assert c == ["fire up_a, drop targets up"] * 3 + ['"M" drop targets: up_a: not up after 3 tries']
    assert d == ['"M" drop targets: up_a left alone (no ball in play)']
