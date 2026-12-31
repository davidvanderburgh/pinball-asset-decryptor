"""PAD-2789: "When a drop target is hit": any of the game's, or any of one bank.

Stern's counter lifted verbatim and run on the host, and the C the block makes played against it; Jersey Jack's C++ the
same way; the other makers' runtimes on their stand-in games; the checks, the script, the desk and the words."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
import test_pad2039_spooky_blocks as T39  # noqa: E402
import test_pad2691_drop_targets as T91  # noqa: E402
from test_pad2039_spooky_blocks import godot, mk, standin  # noqa: E402,F401  (fixtures)
from pinball_decryptor.plugins.jjp import block_drops as DR, block_modes as JB  # noqa: E402
from pinball_decryptor.plugins.stern import block_modes as BM, blocks_sim as BS, mode_project as MP, mode_script as MS  # noqa: E402

needs_gxx = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("g++"), reason="needs Linux g++")
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")


@pytest.fixture(autouse=True)
def _own_folders(monkeypatch, tmp_path):
    for k in ("PB", "SPOOKY", "AP", "BOF", "JJP"):
        monkeypatch.setenv("PAD_%s_MODES_DIR" % k, str(tmp_path / "home"))


def _hit(what="*", when="running", do=None):
    return {"hat": {"kind": "drop_hit", "what": what, "when": when}, "do": do or [{"op": "log", "text": "%s %s" % (what, when)}]}


def _prog(*scripts, **more):
    return dict({"v": 1, "name": "X", "seconds": 30, "vars": [], "scripts": list(scripts)}, **more)


# ============================================================================ Stern: the counter
def _runtime_section():
    src = T91._src("tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
    return T91._cut(src, "/* ---- PAD-2789: the drop targets that were hit", "unsigned pm_drop_hits(const char *name)")


@T91.needs_gcc
def test_the_stern_counter(tmp_path):
    out = T91._c(tmp_path, T91.C_HEAD + r"""
#define say lg
#define DROP_N 4
#define DROP_TARGETS 8
static struct { char name[24]; } drops[DROP_N] = {{"left"}, {"center"}, {"right"}};
static int n_drops = 3, playing = 1, tilt, reads, lev[DROP_N][DROP_TARGETS];
static struct { int tilted; } og;
static unsigned long now = 5000, drop_knocked[DROP_N];
static unsigned long pm_ms(void) { return now; }
static int pm_in_game(void) { return playing; }
static int ball_tilted(void) { return tilt; }
static void drops_arm(void) { }
static unsigned drop_levels(int i, int *d) { reads++; for (int k = 0; k < 3; k++) d[k] = lev[i][k]; return 3; }
""" + _runtime_section() + r"""
static void run(int ms) { for (int e = now + ms; now < (unsigned long)e; now += 16) drop_hits_tick(); }
static void see(const char *t) { printf("%s: left %u any %u\n", t, pm_drop_hits("left"), pm_drop_hits("*")); }
int main(void) {
    run(500); printf("reads %d\n", reads);           /* no mode asked: nothing is read */
    pm_drop_hits("left"); run(200); lev[0][0] = 1; run(50); see("F");
    pm_drop_hits("*"); run(300); lev[0][1] = 1; run(50); lev[0][2] = 1; run(50); see("FAB");
    lev[1][2] = 1; run(50); see("a FOUR drop");
    run(3000); see("still down");
    lev[0][0] = lev[0][1] = lev[0][2] = 0; run(50); see("reset");
    lev[0][0] = 1; run(16); see("fell straight back"); lev[0][0] = 0; run(300);
    drop_knocked[0] = now | 1; run(100); lev[0][0] = lev[0][1] = 1; run(1500); see("a mode's own knock-down");
    lev[0][2] = 1; run(50); see("the one left, after it");
    lev[0][0] = lev[0][1] = lev[0][2] = 0; run(300); tilt = 1; run(50); lev[0][0] = 1; run(50); tilt = 0; run(300); see("tilt");
    playing = 0; run(50); lev[0][1] = 1; run(50); playing = 1; run(300); see("between games");
    lev[2][0] = -1; run(300); lev[2][0] = 1; run(50); see("not known before");
    lev[2][1] = 1; run(17); lev[0][2] = 1; lev[2][2] = 1; run(17); see("two at once");
    printf("%u %u\n", pm_drop_hits("nope"), pm_drop_hits(0)); return 0; }
""")
    assert [ln for ln in out if "drop targets:" not in ln] == [
        "reads 0", "F: left 1 any 1", "FAB: left 3 any 3", "a FOUR drop: left 3 any 4", "still down: left 3 any 4", "reset: left 3 any 4",
        "fell straight back: left 3 any 4", "a mode's own knock-down: left 3 any 4", "the one left, after it: left 4 any 5",
        "tilt: left 4 any 5", "between games: left 4 any 5", "not known before: left 4 any 5", "two at once: left 5 any 8", "0 0"]
    assert out.count("drop targets: left target 1 hit") == 1 and "drop targets: center target 3 hit" in out


# ============================================================================ Stern: the C the block makes
STERN_MAIN = r"""
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include "pad_mode.h"
extern const struct pm_mode *const __start_pm_modes[];
static unsigned left, all; static unsigned long ms = 1000; static int go, stop, playing = 1, paused;
int pm_in_game(void) { return playing; }
unsigned pm_player(void) { return 1; }
unsigned long pm_ms(void) { return ms; }
int pm_begin(void) { return 1; }
int pm_paused(void) { return paused; }
int pm_game_wizard_way(void) { return -1; }
unsigned pm_drop_hits(const char *n) { return !strcmp(n, "*") ? all : !strcmp(n, "left") ? left : 0; }
int pm_trigger(const char *n) { int *w = strstr(n, "start") ? &go : &stop, was = *w; *w = 0; return was; }
void pm_log(const char *f, ...) { char b[400]; va_list a; va_start(a, f); vsnprintf(b, sizeof b, f, a); va_end(a);
    if (strstr(b, "running") || strstr(b, "any") || strstr(b, "idle") || strstr(b, "starts it")) puts(b); }
static void run(const char *t, int n) { const struct pm_mode *m = __start_pm_modes[0]; if (*t) printf("-- %s\n", t); while (n--) { ms += 16; m->tick(); } }
int main(void) {
    left = 2; all = 9;
    if (__start_pm_modes[0]->init) __start_pm_modes[0]->init();
    run("before it", 60);
    left++; all++; run("F while idle", 3);
    go = 1; run("started", 60);
    left++; all++; run("F", 3);
    all++; run("FOUR", 3);
    left += 2; all += 2; run("two in one tick", 3);
    paused = 1; left++; all++; run("paused", 3); paused = 0; run("", 3);
    playing = 0; left++; all++; run("no game", 1); return 0; }
"""


def _stern_run(tmp_path, prog, main):
    from tests import test_spike2_mode_roster as R
    cc = R._cc()
    stubs, _n = R.weak_stubs(T91._src("tools", "spike2_emu", "modes", "sdk", "pad_mode.h"))
    for name, text in (("mode.c", BM.to_c(BM.normalize(prog), "x")), ("main.c", main), ("stubs.c", stubs)):
        (tmp_path / name).write_text(text, encoding="utf-8")
    r = None
    for std in ("-std=gnu2x", "-std=gnu17"):
        r = subprocess.run([cc, std, "-w", "-I", SDK, "-c", "-o", str(tmp_path / "stubs.o"), str(tmp_path / "stubs.c")], capture_output=True, text=True)
        if r.returncode == 0:
            break
    assert r.returncode == 0, r.stderr
    r = subprocess.run([cc, "-std=gnu17", "-Wall", "-Wno-unused-parameter", "-Wno-unused-function", "-I", SDK, "-o", str(tmp_path / "x"),
                        str(tmp_path / "mode.c"), str(tmp_path / "main.c"), str(tmp_path / "stubs.o")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return subprocess.run([str(tmp_path / "x")], capture_output=True, text=True, timeout=30, check=True).stdout.splitlines()


def test_the_stern_block_runs_once_for_each_target(tmp_path):
    out = _stern_run(tmp_path, _prog(_hit("left"), _hit("*", "any"), _hit("*", "idle")), STERN_MAIN)
    assert out == ["-- before it", "-- F while idle", "* any", "* idle", "-- started", "-- F", "left running", "* any", "-- FOUR", "* any",
                   "-- two in one tick", "left running", "left running", "* any", "* any", "-- paused", "-- no game"]


def test_the_target_that_starts_a_stern_mode_is_not_one_hit_while_it_runs(tmp_path):
    prog = _prog(_hit("*", "idle", [{"op": "log", "text": "starts it"}, {"op": "start_mode"}]), _hit("left"))
    out = _stern_run(tmp_path, prog, STERN_MAIN.replace("go = 1; ", ""))
    assert out[:5] == ["-- before it", "-- F while idle", "starts it", "-- started", "-- F"] and out[5] == "left running", out
    assert out.count("starts it") == 1 and out.count("left running") == 3


def test_a_mode_without_the_block_makes_the_c_it_always_did():
    c = BM.to_c(BM.normalize(_prog({"hat": {"kind": "mode_start"}, "do": [{"op": "log", "text": "x"}]})), "x")
    assert "static void on_tick(void)" in c and "tick_all" not in c and "pm_drop_hits" not in c and "dh_on" not in c


def _profile(game):
    return next(p for k, p in MP.profiles().items() if k.startswith(game + "_") and re.fullmatch(r"[\d_]+", k[len(game) + 1:]))


def test_the_stern_checks():
    def probs(profile, hat):
        return [x for x in BM.problems(BM.normalize(_prog(hat)), **BM.card_checks(profile)) if "drop target" in x]
    dp, gz = _profile("deadpool_le"), _profile("godzilla_le")
    assert probs(dp, _hit("left")) == probs(dp, _hit("*", "any")) == []
    assert "center drop targets" in probs(dp, _hit("center"))[0]
    assert "cannot tell" in probs(gz, _hit())[0]


def test_a_script_says_it_and_reads_it_back():
    for kit, prog in ((None, BM.normalize(_prog(_hit("left"), _hit("*", "any")))), (JB, JB.normalize(_prog(_hit("left"), _hit("*", "any"))))):
        text = MS.to_script(prog, **({"kit": kit} if kit else {}))
        back = MS.from_script(text, **({"kit": kit} if kit else {}))
        assert "drop_hit" in text and [s["hat"] for s in back["scripts"]] == [s["hat"] for s in prog["scripts"]]


def test_the_desk_hits_them():
    num = {"k": "num", "v": 1}
    prog = BM.normalize(_prog(_hit("left", "any", [{"op": "change", "var": "one", "by": num}]),
                              _hit("*", "any", [{"op": "change", "var": "any", "by": num}]),
                              vars=[{"name": "one", "start": 0, "reset": "game"}, {"name": "any", "start": 0, "reset": "game"}]))
    s = BS.Sim(prog)
    for bank, target in (("left", 1), ("left", 2), ("left", 1), ("center", 1)):
        s.drop_hit(bank, target)
    got = json.dumps(s.vars, default=str)
    assert '"one": 2' in got and '"any": 3' in got, got


# ============================================================================ Jersey Jack: the C++ the block makes
def _jjp_port():
    return T91._find("Godfather")


def test_jersey_jack_names_the_banks_switches():
    port = _jjp_port()
    names = {"kit": "jjp", "drops": DR.choices(port)}
    assert JB.problems(_prog(_hit(), _hit("bad_guy")), names) == []
    assert any("no left drop targets" in p for p in JB.problems(_prog(_hit("left")), names))
    assert any("no drop targets PAD can read" in p for p in JB.problems(_prog(_hit()), {"kit": "jjp", "drops": []}))
    assert [s for s, _d in DR.hit_switches(port, "bad_guy")] == ["switch_drop_target"]
    assert len(DR.hit_switches(port, "*")) == 2


JJP_MAIN = r'''
#include <cstdio>
#include <cstring>
#include "jjp_mode.h"
extern "C" {
extern const struct jm_mode *jm_mode_def;
static int on, moving;
int jm_running(void) { return on; }
int jm_drop_moving(const char *sw) { return moving && !std::strcmp(sw, "switch_drop_target"); }
void jm_log(const char *f, ...) { __builtin_va_list a; __builtin_va_start(a, f); std::vprintf(f, a); __builtin_va_end(a); std::puts(""); }
}
static void hit(const char *sw) { std::printf("-- %s\n", sw); if (on) jm_mode_def->shot(sw); else if (jm_mode_def->idle) jm_mode_def->idle(sw); }
int main() {
    hit("switch_drop_target"); on = 1; if (jm_mode_def->start) jm_mode_def->start();
    hit("switch_drop_target"); hit("switch_r_drop_target"); hit("switch_left_orbit");
    moving = 1; hit("switch_drop_target"); return 0; }
'''


@needs_gxx
def test_jersey_jacks_block_runs_once_for_each_target(tmp_path):
    prog = _prog(_hit("bad_guy"), _hit("*", "any"), _hit("*", "idle"))
    (tmp_path / "mode.cpp").write_text(JB.to_cpp(prog, "X", "x", port=_jjp_port()), encoding="utf-8")
    (tmp_path / "main.cpp").write_text(JJP_MAIN, encoding="utf-8")
    r = subprocess.run(["g++", "-std=c++20", "-Wall", "-Werror", "-I", os.path.join(ROOT, "tools", "jjp_emu", "modes", "sdk"),
                        str(tmp_path / "mode.cpp"), str(tmp_path / "main.cpp"), "-o", str(tmp_path / "x")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = subprocess.run([str(tmp_path / "x")], capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == ["-- switch_drop_target", "* any", "* idle", "-- switch_drop_target", "bad_guy running", "* any",
                   "-- switch_r_drop_target", "* any", "-- switch_left_orbit", "-- switch_drop_target"]


@T91.needs_gcc
def test_jersey_jacks_runtime_knows_its_own_knock_down(tmp_path):
    src = T91._src("tools", "jjp_emu", "jjpmodes.c")
    fn = T91._cut(src, "JMAPI int jm_drop_moving(const char *sw)", "JMAPI int jm_drop_moving(const char *sw)")
    out = T91._c(tmp_path, T91.C_HEAD + r"""
#define JMAPI
#define DROPS_MAX 4
static unsigned char A[8], B[8];
static struct { void *m; int up, tries, n; const volatile unsigned char *sw[4]; } dropq[DROPS_MAX];
static const volatile unsigned char *sym(const char *n) { return !strcmp(n, "a") ? A : !strcmp(n, "b") ? B : 0; }
""" + fn + r"""
int main(void) {
    dropq[1].m = A; dropq[1].n = 1; dropq[1].sw[0] = A;
    printf("%d", jm_drop_moving("a"));                          /* asked, its coil not fired yet */
    dropq[1].tries = 1; printf("%d%d%d%d%d", jm_drop_moving("a"), jm_drop_moving("b"), jm_drop_moving("no"), jm_drop_moving(""), jm_drop_moving(0));
    dropq[1].up = 1; printf("%d\n", jm_drop_moving("a")); return 0; }
""")
    assert out == ["0100000"]


# ============================================================================ Pinball Brothers
@T91.needs_gcc
def test_pinball_brothers_hears_its_banks_switches(tmp_path):
    fn = T91._cut(T91._src("tools", "padvm", "pbblocks.h"), "static int pb_drop_hit(", "static int pb_drop_hit(")
    out = T91._c(tmp_path, T91.C_HEAD + r"""
#define PB_DROPS 4
typedef struct { int code[32]; } pb_t; typedef struct { int hat, a0, a1, a2; } pb_script_t;
typedef struct { int on, up, tries, n, sw[4]; } pb_drop_t;
static pb_drop_t pb_dq[PB_DROPS];
""" + fn + r"""
int main(void) {
    pb_t b = {{0, 0, 31, 1, 32, 1, 40, 0}}; pb_script_t h = {0, 0, 3, 2};
    printf("%d%d%d%d ", pb_drop_hit(&b, &h, 31), pb_drop_hit(&b, &h, 32), pb_drop_hit(&b, &h, 33), pb_drop_hit(&b, &h, 40));
    pb_dq[2] = (pb_drop_t){1, 0, 0, 1, {31}}; printf("%d", pb_drop_hit(&b, &h, 31));
    pb_dq[2].tries = 1; printf("%d%d", pb_drop_hit(&b, &h, 31), pb_drop_hit(&b, &h, 32));
    pb_dq[2].up = 1; printf("%d\n", pb_drop_hit(&b, &h, 31)); return 0; }
""")
    assert out == ["1100 1011"]


def test_the_word_is_the_last_one_everywhere():
    for p in (("tools", "pb_modes", "pbblocks.py"), ("tools", "padvm", "pbblocks.h"), ("tools", "spooky_emu", "modes", "proc", "padblocks_proc.py"),
              ("tools", "spooky_emu", "modes", "godot", "pad_blocks.gd"), ("tools", "spooky_emu", "modes", "unity", "PadBlocks.cs")):
        assert re.search(r'"saver", "saveoff", "saved", "saveon",[^"]*"dhit"', T91._src(*p)), p


# ============================================================================ the other makers' runtimes on stand-in games
def _stage(maker, label, out, *groups):
    spec = importlib.util.spec_from_file_location("pad_proof2789", os.path.join(T39.MODES, "proc", "proof_pad2789.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    got = io.StringIO()
    with contextlib.redirect_stdout(got):
        rc = m.main(maker, label, str(out), *groups)
    assert rc == 0, rc
    return re.search("^PAD=(.*)$", got.getvalue(), re.M).group(1), re.search("^START=(.*)$", got.getvalue(), re.M).group(1)


def _said(text, name="DROP"):
    return [m.group(1) for ln in text.splitlines() for m in [re.search(r"%s says: (runs|one|any|idle)\s*$" % name, ln)] if m]


def test_the_block_is_offered_where_the_game_has_drop_targets(mk):  # noqa: F811
    S = mk.spk()
    for label, there in ((T39.RM, True), (T39.UNITY[2], True), (T39.LOONEY[0], True), (T39.PINHECK[0], False)):
        assert ("drop_hit" in S.catalogue(mk.load_port(label))["hats"]) == there, label


def test_unity_and_godot_hear_a_target_go_down(godot, standin, mk, tmp_path):  # noqa: F811
    label = T39.LOONEY[0]
    pad, start = _stage("spooky", label, tmp_path, "drop_target", "drop_target")
    port = mk.load_port(label)
    sws = [s for s, _d in DR.hit_switches(port, "drop_target")]
    steps = ["off:%s" % s for s in sws] + T91._wires(port, "drop_target") + [sws[0], start, sws[0], start, "wait:14"]
    for text in (T91._godot(godot, pad, steps), T91._unity(standin, pad, steps)):
        assert _said(text) == ["any", "idle", "runs", "one", "any"], text
        assert T91._lines(text), text                        # its own knock-down fired its coil, and was no hit


@pytest.mark.parametrize("label", ["evil_dead-2026.07.15", "halloween_78-1.18.1"])
def test_unity_sees_a_target_whose_switch_is_made_while_it_stands(standin, mk, tmp_path, label):  # noqa: F811
    port = mk.load_port(label)
    group = next(g["name"] for g in DR.drops(port) if any(not u["down_is"] for u in g["units"]))
    sws = [s for s, d in DR.hit_switches(port, group) if not d]
    assert sws
    pad, start = _stage("spooky", label, tmp_path, group)
    up = ["on:%s" % s for s in sws]
    a = sws[0]
    b = sws[-1]
    text = T91._unity(standin, pad, up + ["wait:1", "off:%s" % a, "wait:1", "wait:1", "on:%s" % a, "wait:1", start, "off:%s" % a, "wait:1",
                                          "off:%s" % b, "wait:1", "wait:1"])
    assert _said(text) == ["any", "idle", "runs"] + ["one", "any"] * 2, text
    text = T91._unity(standin, pad, up + ["wait:1", start, "tilt", "off:%s" % a, "wait:1"])
    assert _said(text) == ["runs"], text


def test_p_roc_hears_one_and_not_its_own_knock_down(mk, tmp_path, monkeypatch):  # noqa: F811
    port = mk.load_port(T39.RM)
    pad, start = _stage("spooky", T39.RM, tmp_path, "left", "left")
    logf = tmp_path / "padmodes.log"
    monkeypatch.setenv("PAD_MODES_LOG", str(logf))
    pm = T39._load("pad_padmodes_2789", os.path.join(pad, "padmodes_proc.py"))
    clock = [1000.0]
    monkeypatch.setattr(pm.time, "time", lambda: clock[0])
    game = T39._Game(port)
    made = {}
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
            if any("leftDropKnockdown" in str(c) for c in game.calls[n:]):
                made["leftDrop"] = True
                r.pad_switch(T39._Sw("leftDrop"))
    r.evt_game_starting()
    r.evt_ball_starting()
    wait(1)
    sws = dict(DR.hit_switches(port, "*"))
    other = next(s for s in sws if s != "leftDrop")
    for sw in ("leftDrop", start, "leftDrop", other):
        r.pad_switch(T39._Sw(sw))
        wait(0.5)
    assert _said(logf.read_text()) == ["any", "idle", "runs", "one", "any", "any"], logf.read_text()
    wait(12)
    assert made.get("leftDrop") and _said(logf.read_text())[6:] == [], logf.read_text()


# ============================================================================ the words
def test_the_words():
    sys.path.insert(0, os.path.join(ROOT, "tools", "mode_views"))
    try:
        import describe as D
    finally:
        sys.path.pop(0)
    from pinball_decryptor.core import block_reasons as BR
    assert "drop targets" in json.dumps(BR.__dict__, default=str)
    for hat, says in ((_hit("*")["hat"], "any drop target"), (_hit("left")["hat"], "a left drop target"), (_hit("dance_floor")["hat"], "a dance floor drop target")):
        assert says in BM._hat_words(hat) and says in JB.hat_words(hat) and says in D.hat(hat)


def test_the_page_says_the_same(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    js = T91._src("pinball_decryptor", "webui", "static", "js", "tabs", "modes_views.js")
    fn = re.search(r"^export (function dropHitName\(.*?^\})", js, re.M | re.S).group(1)
    p = tmp_path / "w.js"
    p.write_text(fn + '\nconsole.log(JSON.stringify(["*", "left", "dance_floor"].map((w) => dropHitName({}, w))));', encoding="utf-8")
    r = subprocess.run([node, str(p)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["any drop target", "any of the left drop targets", "any of the dance floor drop targets"]
    helps = T91._src("pinball_decryptor", "webui", "static", "js", "tabs", "modes_palette_help.js")
    assert helps.count("drop_hit") >= 2
