"""PAD-2748: "a drop target is up or down" and "a drop target bank is up or down" on the makers that share the JJP editor.

What each target is called, which switches a condition looks at, the checks, Jersey Jack's C++ and its runtime's answer, the word
the other makers' modes carry, and each of their runtimes reading it on a stand-in game."""
import importlib.util
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
import test_pad2039_spooky_blocks as T39  # noqa: E402
import test_pad2691_drop_targets as T91  # noqa: E402
from test_pad2039_spooky_blocks import godot, mk, standin  # noqa: E402,F401  (fixtures)
from pinball_decryptor.plugins.jjp import block_drops as DR, block_modes as JB  # noqa: E402
from pinball_decryptor.plugins.stern import mode_script as MS  # noqa: E402

UP, SOME, DOWN = 0, 1, 2


@pytest.fixture(autouse=True)
def _own_folders(monkeypatch, tmp_path):
    for k in ("PB", "SPOOKY", "AP", "BOF", "JJP"):
        monkeypatch.setenv("PAD_%s_MODES_DIR" % k, str(tmp_path / "home"))


def _cond(what="*", target=0, state="down"):
    return {"k": "drops", "what": what, "target": target, "state": state}


def _prog(*conds):
    return {"v": 1, "name": "X", "seconds": 30, "vars": [], "scripts": [{"hat": {"kind": "every", "seconds": 1}, "do": [
        {"op": "if", "cond": c, "then": [{"op": "log", "text": "%s %s %s" % (c["what"], c["target"], c["state"])}], "else": None}
        for c in conds] + [{"op": "log", "text": "end"}]}]}


def _table_port(game):
    """A port with every coil and switch the table names for *game*."""
    units = [u for _n, _l, us in DR.GROUPS[game] for u in us]
    return {"game": game, "coils": [c for u in units for c in u[:2] if c], "switches": [s for u in units for s in u[2]]}


# ============================================================================ the table
NAMES = {("EltonJohn", "three_bank"): "left middle right", ("Hobbit", "five_bank"): "1 2 3 4 5", ("Hobbit", "left_bank"): "top center bottom",
         ("Hobbit", "right_bank"): "top center bottom", ("predator", "left"): "1 2 3", ("predator", "top"): "1 2 3",
         ("abba", "notes"): "left middle right", ("abba", "keys"): "left middle right", ("queen", "piano"): "1 2 3 4",
         ("alien", "bank"): "1 2 3", ("evil_dead", "gro"): "G R O", ("evil_dead", "ovy"): "O V Y", ("halloween_78", "bank"): "1 2 3",
         ("ultraman", "bank"): "1 2 3", ("scooby_doo", "rear"): "left middle right", ("scooby_doo", "forward"): "left middle right",
         ("dune", "bank"): "top middle bottom", ("winchester", "lower"): "spirits mystery advance_13", ("winchester", "key"): "K E Y",
         ("winchester", "inline"): "front middle back", ("bbq", "bank"): "1 2 3"}


def test_every_target_of_every_game_has_a_name_of_its_own():
    seen = {}
    for game in DR.GROUPS:
        for g, c in zip(DR.drops(_table_port(game)), DR.choices(_table_port(game))):
            assert len(c["names"]) == len(DR.targets(g)) == len(set(c["names"])), (game, c)
            if len(c["names"]) > 1:
                seen[(game, c["name"])] = " ".join(n.replace(" ", "_") for n in c["names"])
            else:
                assert c["names"] == [c["label"]]
    assert seen == NAMES


def test_which_switches_a_condition_looks_at():
    port = _table_port("evil_dead")
    gro = [("groovy_drop_1_G", 0), ("groovy_drop_2_R", 0), ("groovy_drop_3_O", 0)]
    assert DR.state_switches(port, _cond("gro")) == gro
    assert DR.state_switches(port, _cond("gro", 2)) == gro[1:2]
    assert DR.state_switches(port, _cond("*")) == DR.hit_switches(port, "*") and len(DR.hit_switches(port, "*")) == 8
    for none in (_cond("gro", 4), _cond("gro", -1), _cond("gro", True), _cond("nope"), _cond("nope", 1), _cond("*", 1), _cond("")):
        assert DR.state_switches(port, none) == [], none


def test_the_checks():
    names = {"kit": "jjp", "drops": DR.choices(_table_port("Hobbit"))}
    ok = [_cond(), _cond(state="some"), _cond("five_bank", 5, "up"), _cond("left_bank", 0, "some")]
    assert JB.problems(_prog(*ok), names) == []
    for bad, says in ((_cond("five_bank", 6), "target 6 of the 5-bank drop targets, which have 5"),
                      (_cond("five_bank", 1, "some"), "up, or down"), (_cond(state="sideways"), "all down, partly down, or all up"),
                      (_cond("nope"), "the nope drop targets, which this game has not got"), (_cond(""), "none chosen"),
                      (_cond("*", 2), "none chosen"), (_cond("five_bank", "x"), "")):
        got = JB.problems(_prog(bad), names)
        assert len(got) == 1 and says in got[0], (bad, got)
    # inside And and Not too, and nothing is claimed of a game whose targets are not known
    both = {"k": "and", "a": _cond(), "b": {"k": "not", "a": _cond("nope")}}
    prog = _prog(_cond())
    prog["scripts"][0]["do"][0]["cond"] = both
    assert len(JB.problems(prog, names)) == 1
    assert JB.problems(_prog(_cond("nope")), {"kit": "jjp"}) == []
    assert any("has not got" in p for p in JB.problems(_prog(_cond()), {"kit": "jjp", "drops": []}))


def test_offered_where_the_game_has_drop_targets(mk):  # noqa: F811
    S = mk.spk()
    for label, there in ((T39.RM, True), (T39.UNITY[2], True), (T39.LOONEY[0], True), (T39.PINHECK[0], False)):
        assert ("drops" in S.catalogue(mk.load_port(label))["conds"]) == there, label
    for path in T91.PORTS:
        port = T91._port(path)
        if os.sep + "jjp_emu" + os.sep in os.path.normpath(path):
            assert ("drops" in JB.catalogue(port)["conds"]) == bool(DR.drops(port)), path


def test_the_script_view_says_it_and_reads_it_back():
    prog = _prog(_cond("left_bank", 2, "up"), _cond("*", 0, "some"))
    text = MS.to_script(JB.normalize(prog), kit=JB)
    assert "drops(" in text
    back = MS.from_script(text, kit=JB)
    assert [b["cond"] for b in back["scripts"][0]["do"] if b["op"] == "if"] == [b["cond"] for b in prog["scripts"][0]["do"] if b["op"] == "if"]


# ============================================================================ Jersey Jack
def test_jersey_jacks_code():
    port = T91._find("Godfather")
    cpp = JB.to_cpp(_prog(_cond("bad_guy", 1, "up"), _cond("*", 0, "some"), _cond("nope")), "X", "x", port=port)
    assert '(jm_drop_state("switch_drop_target") == JM_DROP_UP)' in cpp
    assert '(jm_drop_state("switch_drop_target switch_r_drop_target") == JM_DROP_SOME)' in cpp
    assert "if (false)" in cpp


@T91.needs_gcc
def test_jersey_jacks_runtime_reads_the_targets(tmp_path):
    src = T91._src("tools", "jjp_emu", "jjpmodes.c")
    header = T91._src("tools", "jjp_emu", "modes", "sdk", "jjp_mode.h")
    defs = "\n".join(re.findall(r"^#define (?:SWITCH_(?:MADE|FLAGS|ACTIVE)|JM_DROP_)\w*.*$", src + "\n" + header, re.M))
    fn = T91._cut(src, "JMAPI int jm_drop_state(", "JMAPI int jm_drop_state(")
    out = T91._c(tmp_path, T91.C_HEAD + "#define JMAPI\n#undef lg\n#define lg(...) printf(\"!\")\n" + defs + r"""
static unsigned char A[64], B[64], I[64];
static const volatile unsigned char *sym(const char *n) { return !strcmp(n, "a") ? A : !strcmp(n, "b") ? B : !strcmp(n, "i") ? I : 0; }
""" + fn + r"""
int main(void) {
    I[SWITCH_FLAGS] = 2; I[SWITCH_MADE] = 1;                    /* The Godfather's: a beam, closed while the target stands */
    printf("%d", jm_drop_state("a b i")); A[SWITCH_MADE] = 1; printf("%d%d", jm_drop_state("a b i"), jm_drop_state("a"));
    B[SWITCH_MADE] = 1; printf("%d", jm_drop_state("a b i")); I[SWITCH_MADE] = 0; printf("%d%d ", jm_drop_state("a b i"), jm_drop_state("i"));
    printf("%d%d", jm_drop_state(""), jm_drop_state(0)); printf("%d", jm_drop_state("a no")); printf("%d\n", jm_drop_state("no")); return 0; }
""")
    assert out == ["012122 -1-1!-1-1"]


# ============================================================================ the word, and Pinball Brothers
def test_the_word_comes_last_everywhere():
    for p in (("tools", "pb_modes", "pbblocks.py"), ("tools", "padvm", "pbblocks.h"), ("tools", "spooky_emu", "modes", "proc", "padblocks_proc.py"),
              ("tools", "spooky_emu", "modes", "godot", "pad_blocks.gd"), ("tools", "spooky_emu", "modes", "unity", "PadBlocks.cs")):
        assert re.search(r'"dhit",[^"]*"dst"', T91._src(*p)), p


@T91.needs_gcc
def test_pinball_brothers_reads_the_targets(tmp_path):
    fn = T91._cut(T91._src("tools", "padvm", "pbblocks.h"), "static int pb_sw_now(", "static int pb_drop_state(")
    out = T91._c(tmp_path, T91.C_HEAD + r"""
#undef say
#define say(...) printf("!")
typedef struct { const long long *p; int bad, i; } pb_x;
static struct { unsigned char told[256], down[256]; } PL;
static struct { struct { char title[8]; } m[1]; } PM;
static long long pb_tok(pb_x *x) { return *x->p++; }
static int pb_walk, ph_net_fd = -1, ph_seen[256], first[256];     /* first: the board's report at power-on */
static int ph_level(int sw) { return first[sw]; }
""" + fn + r"""
static void ask(const char *t) {                                /* 45 is made while its target stands; 99 comes behind the word */
    printf("%s ", t);
    for (int want = 0; want < 3; want++) {
        long long c[] = {want, 3, 47, 1, 46, 1, 45, 0, 99}; pb_x x = {c, 0, 0};
        printf("%d", pb_drop_state(&x)); if (*x.p != 99) printf(" LOST ITS PLACE");
    }
    printf(" ");
}
int main(void) {
    pb_walk = 1; ask("read"); pb_walk = 0;                        /* only read through: says nothing */
    PL.told[47] = PL.told[46] = 1; ask("unknown");
    PL.told[46] = 0; ph_net_fd = 3; first[45] = 1; ask("untouched"); first[46] = 1; ask("one_left_down"); ph_net_fd = -1; first[45] = first[46] = 0;
    PL.told[46] = 1; PL.told[45] = PL.down[45] = 1; ask("up");
    PL.down[47] = 1; ask("one"); PL.down[46] = 1; ask("two"); PL.down[45] = 0; ask("down"); puts(""); return 0; }
""")
    assert out == ["read 000 unknown !000 untouched 100 one_left_down 010 up 100 one 010 two 010 down 001 "]


@T91.needs_gcc
def test_pinball_brothers_hears_a_whole_bank_stand_up(tmp_path):
    """Predator's board answers a bank reset with its three targets in one read: all of them are heard, not the first alone."""
    fast, modes = T91._src("tools", "padvm", "pbio_fast.h"), T91._src("tools", "padvm", "pbmodes.h")
    out = T91._c(tmp_path, T91.C_HEAD + r"""
static struct { int on; } PM = {1};
static void pm_edge(int sw, int on) { printf("%d%c ", sw, on ? '+' : '-'); }
static void fast_init(void) {}
static int fast_one(int fd, char *b, size_t L) { return strncmp(b, "TL:P", 4) || L != 4; }
""" + T91._cut(modes, "static void pm_fast_line(", "static void pm_fast_line(")
        + T91._cut(fast, "static int fast_fgets_line(", "static int fast_fgets_line(") + r"""
int main(void) {
    pm_fast_line("/L:2D\r/L:2E\r/L:2F\r"); pm_fast_line("-L:20\n"); pm_fast_line("WD:P\r-L:05"); pm_fast_line("");
    char a[] = "/L:2D\rTL:P\r/L:2E\r", b[] = "TL:P\r", c[] = "-L:01\n";
    int ka = fast_fgets_line(0, a), kb = fast_fgets_line(0, b), kc = fast_fgets_line(0, c);
    printf("%d%d%d %d %d\n", ka, kb, kc, !strcmp(a, "/L:2D\r/L:2E\r"), !strcmp(c, "-L:01\n")); return 0; }
""")
    assert out == ["45- 46- 47- 32+ 5+ 101 1 1"]


# ============================================================================ the runtimes on stand-in games
def _stage(maker, label, out, group):
    import contextlib
    import io
    spec = importlib.util.spec_from_file_location("pad_proof2748", os.path.join(T39.MODES, "proc", "proof_pad2748.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    got = io.StringIO()
    with contextlib.redirect_stdout(got):
        rc = m.main(maker, label, str(out), group)
    assert rc == 0, rc
    return re.search("^PAD=(.*)$", got.getvalue(), re.M).group(1), re.search("^START=(.*)$", got.getvalue(), re.M).group(1)


def _said(text):
    return [int(m.group(1)) for m in re.finditer(r"state(?: =)? (\d+)", text)]


def _flip(sw, down):
    """Target (switch, made = down?) is down / up."""
    return "%s:%s" % ("on" if (sw[1] == 1) == down else "off", sw[0])


def _walk(port, start, group):
    """Every target stands; the mode starts; the group's go down one by one and come back up -> (steps, what it says)."""
    every, mine = DR.hit_switches(port, "*"), DR.hit_switches(port, group)
    steps = [_flip(s, False) for s in every] + ["wait:1", start, "wait:2"]
    n, want = len(mine), [int("11" + "1" * len(mine))]
    for k, s in enumerate(mine, 1):
        steps += [_flip(s, True), "wait:2"]
        want.append(int("%d%d%s%s" % (4 if k == n else 2, 4 if k == len(every) else 2, "4" * k, "1" * (n - k))))
    return steps + [_flip(s, False) for s in mine] + ["wait:2"], want + want[:1]


def test_godot_follows_a_target(godot, mk, tmp_path):  # noqa: F811
    label = T39.LOONEY[0]
    pad, start = _stage("spooky", label, tmp_path, "drop_target")
    steps, want = _walk(mk.load_port(label), start, "drop_target")
    text = T91._godot(godot, pad, steps)
    assert _said(text) == want, text


@pytest.mark.parametrize("label, group", [("evil_dead-2026.07.15", "gro"), ("evil_dead-2026.07.15", "cabin_front"),
                                          ("halloween_78-1.18.1", "bank")])
def test_unity_follows_a_bank_either_way_round(standin, mk, tmp_path, label, group):  # noqa: F811
    pad, start = _stage("spooky", label, tmp_path, group)
    steps, want = _walk(mk.load_port(label), start, group)
    text = T91._unity(standin, pad, steps)
    assert _said(text) == want, text


def test_p_roc_follows_a_bank_and_an_unknown_switch_is_neither():
    m = T39._load("pad_padblocks_2748", os.path.join(T39.MODES, "proc", "padblocks_proc.py"))
    made, logs = {}, []

    class Host(object):
        switch_on = staticmethod(made.get)
        log = staticmethod(logs.append)
    d = m.Drops(Host())
    bank = [("a", 1), ("b", 1), ("c", 0)]
    assert d.state(bank, "M") is None and d.state(bank, "M") is None and len(logs) == 1
    made.update(a=False, b=False, c=True)
    got = [d.state(bank, "M")]
    for k, v in (("a", True), ("b", True), ("c", False)):
        made[k] = v
        got.append(d.state(bank, "M"))
    assert got == [UP, SOME, SOME, DOWN] and d.state(bank[:1], "M") == DOWN and d.state([], "M") is None
    made["b"] = None
    assert d.state(bank, "M") is None and d.state([("a", 1), (None, 1)], "M") is None


def test_p_roc_plays_it(mk, tmp_path, monkeypatch):  # noqa: F811
    port = mk.load_port(T39.RM)
    pad, start = _stage("spooky", T39.RM, tmp_path, "left")
    logf = tmp_path / "padmodes.log"
    monkeypatch.setenv("PAD_MODES_LOG", str(logf))
    pm = T39._load("pad_padmodes_2748", os.path.join(pad, "padmodes_proc.py"))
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
            r.mode_tick()
    r.evt_game_starting()
    r.evt_ball_starting()
    r.pad_switch(T39._Sw(start))
    steps, want = _walk(port, start, "left")
    for s in steps[steps.index(start) + 1:]:
        kind, arg = s.split(":")
        if kind == "wait":
            wait(float(arg))
        else:
            made[arg] = kind == "on"
    assert _said(logf.read_text()) == want, logf.read_text()


# ============================================================================ the page
def test_the_page_offers_it_to_every_maker():
    js = T91._src("pinball_decryptor", "webui", "static", "js", "tabs", "modes_blocks.js")
    cond = js[js.index("const condTemplates"):]
    cond = cond[:cond.index("];\n") + 2]
    assert cond.count("...dropConds(ch)") == 2
    from pinball_decryptor.core import block_reasons as BR
    assert json.dumps(BR.__dict__, default=str).count("drop targets that PAD can read") >= 2


def test_every_port_that_has_targets_gets_their_names():
    for path in T91.PORTS:
        for d in DR.choices(T91._port(path)):
            assert d["names"] and all(d["names"]), (path, d)
