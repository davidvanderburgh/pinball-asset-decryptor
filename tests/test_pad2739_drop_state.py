"""PAD-2739: a condition for a drop target, or a whole bank, being up or down (pm_drop_state and the `drops` condition).

The runtime's section lifted verbatim and run on the host; every shipped port's lines; the checks, the C, the script, the
desk simulator and the editor's words."""
import json
import pathlib
import re
import sys

import pytest

from pinball_decryptor.core.block_words import value_words
from pinball_decryptor.plugins.stern import block_modes as BM, blocks_sim as BS, dropbanks as DB, mode_project as MP, \
    mode_script as MS
from tests.test_spike2_mode_roster import _host_run

ROOT = pathlib.Path(__file__).resolve().parents[1]
SDK = ROOT / "tools" / "spike2_emu" / "modes" / "sdk"
RUNTIME = (SDK / "pad_mode_runtime.c").read_text(encoding="utf-8")
PORTS = sorted((SDK / "ports").glob("*.port")) + sorted((SDK / "ports" / "spike3").glob("*.port"))
_A = RUNTIME.index("/* ---- PAD-2739: whether the drop targets")
SECTION = RUNTIME[_A:RUNTIME.index("/* ---- PAD-2789: the drop targets that were hit", _A)]


@pytest.mark.parametrize("path", PORTS, ids=lambda p: p.parent.name + "-" + p.stem)
def test_every_bank_names_its_targets(path):
    text = path.read_text(encoding="utf-8")
    banks = re.search(r"^text drop_banks (.*?)\s*$", text, re.M)
    lines = dict(re.findall(r"^text drop_(\w+)_sw (.*?)\s*$", text, re.M))
    table = (DB.SWITCHES3 if path.parent.name == "spike3" else DB.SWITCHES).get(path.stem.rsplit("-", 1)[0], {})
    assert set(lines) == set(banks[1].split() if banks else ()) == set(table)
    for bank, value in lines.items():
        targets = int(re.search(r"^text drop_%s (\d+) " % bank, text, re.M)[1])
        names = DB.read_switches(value, targets)
        assert len(names) == targets == len(set(names)) and targets <= 8
        assert re.match(r"[po]\d+/[12] |n [^ ,]+(,[^ ,]+){%d} |b \d+:\d+(,\d+:\d+){%d} " % (targets - 1, targets - 1), value) and len(value) < 160


def test_names_that_do_not_fit_are_not_used():
    assert DB.read_switches("p12/1 a,b", 2) == ("a", "b")
    assert DB.read_switches("n BANK_BOT,BANK_TOP bottom,top", 2) == ("bottom", "top")
    assert DB.read_switches("b 9:0,9:27 bottom,top", 2) == ("bottom", "top")
    for value in ("n BANK_BOT bottom,top", "b 9:0 bottom,top", "n bottom,top", "p12/1 a,b,c", "x12/1 a,b", "p12/1", "", None):
        assert DB.read_switches(value, 2) == ()


HEAD = r"""#include <stdio.h>
#include <stdarg.h>
#include <string.h>
typedef unsigned long host_addr;             /* the shared harness has the 32-bit names */
#define pm_addr host_addr
#undef PM_A64
#define MAP_R 1
#define N_SWITCH_IDS 256
#define DROP_N 4
#define SW_ENT 32
#define SW_ENT_P1 8
#define PM_A64 %d
#define PM_DROP_UP 0
#define PM_DROP_SOME 1
#define PM_DROP_DOWN 2
#define pm_snprintf snprintf
static struct { char name[24]; unsigned targets; pm_addr obj; } drops[DROP_N];
static int n_drops, mapped = 1, looks;
static unsigned long now = 5000;
static int level[N_SWITCH_IDS];
static void say(const char *f, ...) { (void)f; }
static unsigned long pm_ms(void) { return now; }
static void drops_arm(void) { }
static void maps_read(void) { looks++; }
static int maps_has(pm_addr a, unsigned long n, int f) { (void)n; (void)f; return mapped && a > 4096; }
static pm_addr drop_object(int i) { return drops[i].obj; }
static int drop_index(const char *n) { int i; for (i = 0; n && i < n_drops; i++) if (!strcmp(drops[i].name, n)) return i; return -1; }
static unsigned short high[20], low[20];             /* two descriptions: +28 bit 2 = active high */
static unsigned char ents[N_SWITCH_IDS][SW_ENT];
static unsigned opto;                                /* the one switch that is active low */
static pm_addr swn_entries(void)
{
    unsigned i;
    high[14] = 4;
    for (i = 0; i < N_SWITCH_IDS; i++) *(pm_addr *)(void *)(ents[i] + SW_ENT_P1) = (pm_addr)(i == opto ? low : high);
    return (pm_addr)ents;
}
#define SW_NODES 32u
#define SW_IDS 0u
#define SW_ENT_BIT 18u
#define SW_ENT_NODE 20u
static unsigned short map[SW_NODES][64];             /* the service's map: board, input -> switch */
#define SW_BLOCK(st, n) ((pm_addr)map[n])
static pm_addr st_ents;
static pm_addr data(const char *k) { (void)k; st_ents = swn_entries(); return (pm_addr)&st_ents; }
static void wire(unsigned n, unsigned b, unsigned id, unsigned says)
{
    map[n][b] = (unsigned short)id; ents[id][SW_ENT_NODE] = (unsigned char)n; ents[id][SW_ENT_BIT] = (unsigned char)says;
}
static long pm_port_value(const char *k, long d) { (void)k; return d; }
static const char *swn_name(pm_addr e) { (void)e; return 0; }
static long sw_by_name(const char *n) { return !strcmp(n, "BANK (B)OT") ? 60 : !strcmp(n, "BANK TOP") ? 61 : -1; }
static int sw_level(long id) { return level[id]; }
static const char *place = "p16/2 a,b,c";
static const char *pm_port_text(const char *k) { return !strcmp(k, "drop_solo_sw") ? "o6/1 target" : !strcmp(k, "drop_bare_sw") ? 0 : !strcmp(k, "drop_named_sw") ? "n BANK_(B)OT,BANK_TOP bottom,top" : place; }
static const char *word(const char *s, char *o, unsigned n) { while (*s && *s != ' ' && n-- > 1) *o++ = *s++; *o = 0; return s; }
"""
MAIN = r"""
#if PM_A64
static int edge64_held(unsigned id) { return level[id]; }
#endif
static unsigned short ids[4] = { 40, 41, 42, 0 };
static struct { pm_addr pad[2]; pm_addr list, next; } bank;
static unsigned char solo[16];
int main(void)
{
    char at[16];
    snprintf(at, sizeof at, "p%u/2 a,b,c", (unsigned)(2 * sizeof(pm_addr)));
    place = at;
    bank.list = (pm_addr)ids; bank.next = 3;
    solo[6] = 90;
    strcpy(drops[0].name, "left"); drops[0].targets = 3;
    strcpy(drops[1].name, "solo"); drops[1].targets = 1; drops[1].obj = (pm_addr)solo;
    n_drops = 2;
#define S printf("%d %d%d%d %d %d\n", pm_drop_state("left", 0), pm_drop_state("left", 1), pm_drop_state("left", 2), \
                 pm_drop_state("left", 3), pm_drop_state("solo", 1), pm_drop_state("*", 0))
    S;                                                  /* the game has not made the bank yet */
    drops[0].obj = (pm_addr)&bank; now += 1500; S;      /* all up */
    level[41] = 1; S;                                   /* the middle one down */
    level[40] = level[42] = 1; S;                       /* the bank down, the other target up */
    level[90] = 1; S;                                   /* every one down */
    level[40] = -1; S; level[40] = 0;                   /* a switch that cannot be read */
    printf("%d %d %d %d\n", pm_drop_state("no", 0), pm_drop_state(0, 0), pm_drop_state("left", 4), pm_drop_state("*", 1));
    strcpy(drops[3].name, "named"); drops[3].targets = 2; n_drops = 4;
    level[60] = 1; printf("%d %d %d\n", pm_drop_state("named", 0), pm_drop_state("named", 1), pm_drop_state("named", 2));
    opto = 90; printf("%d ", pm_drop_state("solo", 1)); level[90] = 0; printf("%d\n", pm_drop_state("solo", 1)); opto = 0; level[90] = 1;
    strcpy(drops[2].name, "bare"); drops[2].targets = 1; drops[2].obj = (pm_addr)solo; n_drops = 3;
    printf("%d %d\n", pm_drop_state("bare", 1), pm_drop_state("*", 0));   /* a bank whose port has no line */
    {
        struct drop_sw w; unsigned id[8];
        printf("%d%d%d%d ", drop_sw_read("p12/1", &w), drop_sw_read("o22/2", &w), drop_sw_read("p12/3", &w), drop_sw_read("q1/1", &w));
        { char tok[16]; word(at, tok, sizeof tok); drop_sw_read(tok, &w); }
        bank.next = bank.list + 6; printf("%d", drop_ids((pm_addr)&bank, &w, 3, id));    /* a vector: the end, not the count */
        bank.next = 4; printf("%d", drop_ids((pm_addr)&bank, &w, 3, id));                /* another count */
        bank.next = 3; ids[2] = 41; printf("%d", drop_ids((pm_addr)&bank, &w, 3, id));   /* two targets on one switch */
        ids[2] = 0; printf("%d", drop_ids((pm_addr)&bank, &w, 3, id));                   /* no switch */
        ids[2] = 42; printf("%d", drop_ids((pm_addr)&bank, &w, 3, id));
        printf(" %d%d%d%d%d ", drop_named("BANK_(B)OT,BANK_TOP a,b", 2, id, 0), drop_named("BANK_TOP,BANK_TOP a,b", 2, id, 0),
               drop_named("BANK_TOP a", 2, id, 0), drop_named("BANK_TOP,BANK_(B)OT a,b", 1, id, 0), drop_named("BANK_TOP,NO a,b", 2, id, 0));
        wire(9, 0, 61, 0); wire(9, 27, 60, 27); wire(8, 3, 70, 4);
        printf("%d", drop_named("9:0,9:27 a,b", 2, id, 1)); printf("(%u,%u)", id[0], id[1]);
        printf("%d%d%d%d%d ", drop_named("8:3 a", 1, id, 1), drop_named("9:1 a", 1, id, 1), drop_named("40:1 a", 1, id, 1),
               drop_named("9:0x a", 1, id, 1), drop_named("9 a", 1, id, 1));
        mapped = 0; printf("%d\n", drop_ids((pm_addr)&bank, &w, 3, id));
    }
    return 0;
}
"""


@pytest.mark.parametrize("a64", (0, 1))
def test_the_runtime_reads_the_targets_switches(tmp_path, a64):
    out = _host_run(tmp_path, HEAD % a64 + SECTION + MAIN, flags=("-Wno-unused",)).splitlines()
    assert out == ["-1 -1-1-1 0 -1", "0 000 0 0", "1 020 0 1", "2 222 0 1", "2 222 2 2", "-1 -122 2 -1",
                   "-1 -1 -1 -1", "1 2 0", "2 0" if a64 else "0 2", "-1 -1", "1100 10001 10000 1(61,60)00000 0"]


def test_it_only_reads():
    code = re.sub(r"/\*.*?\*/", "", SECTION, flags=re.S)
    for call in ("coil_fire", "proc_create", "pm_drop_raise", "pm_drop_knock", "poke"):
        assert call not in code, call
    assert "int pm_drop_state(const char *name, int target);" in (SDK / "pad_mode.h").read_text(encoding="utf-8")


def _profile(game):
    return next(p for k, p in MP.profiles().items() if k.startswith(game + "_") and re.fullmatch(r"[\d_]+", k[len(game) + 1:]))


def _prog(cond):
    return BM.normalize({"name": "X", "scripts": [{"hat": {"kind": "mode_start"},
                                                   "do": [{"op": "if", "cond": cond, "then": [{"op": "log", "text": "x"}], "else": None}]}]})


def _drops(what, target, state):
    return {"k": "drops", "what": what, "target": target, "state": state}


def _probs(profile, *a):
    return [x for x in BM.problems(_prog(_drops(*a)), **BM.card_checks(profile)) if "drop target" in x]


def test_the_checks_know_each_games_targets():
    dp, gz = _profile("deadpool_le"), _profile("godzilla_le")
    assert dict(dp.drop_names)["bashpool"] == ("left", "middle", "right") and gz.drop_names == ()
    for ok in (("left", 0, "down"), ("left", 0, "some"), ("left", 4, "up"), ("*", 0, "up"), ("bashpool", 2, "down")):
        assert _probs(dp, *ok) == [], ok
    for bad, says in ((("center", 0, "down"), "center drop targets"), (("left", 5, "down"), "target 5"),
                      (("left", 1, "some"), "up, or down"), (("left", 0, "open"), "partly down"),
                      (("", 0, "down"), "none chosen"), (("*", 2, "down"), "none chosen"), (("left", "x", "up"), "none chosen")):
        got = _probs(dp, *bad)
        assert len(got) == 1 and says in got[0], (bad, got)
    assert "has not got" in _probs(gz, "left", 0, "down")[0]


def test_the_c_asks_the_runtime():
    c = BM.to_c(_prog(_drops("left", 2, "down")), "x")
    assert '(pm_drop_state("left", 2) == PM_DROP_DOWN)' in c and 'pm_drop_known("");' in c
    assert '(pm_drop_state("*", 0) == PM_DROP_SOME)' in BM.to_c(_prog(_drops("*", 0, "some")), "x")


def test_a_script_says_it_and_reads_it_back():
    for cond in (_drops("left", 2, "down"), _drops("*", 0, "some")):
        prog = _prog(cond)
        text = MS.to_script(prog)
        assert "drops(" in text
        assert BM.normalize(MS.from_script(text))["scripts"][0]["do"][0]["cond"] == prog["scripts"][0]["do"][0]["cond"]


def test_the_desk_moves_them():
    s = BS.Sim(_prog(_drops("left", 0, "down")))
    assert s.cond(_drops("left", 0, "up")) and s.cond(_drops("*", 0, "up")) and s.cond(_drops("left", 1, "up"))
    s.drops_down.add(("left", 2))
    assert s.cond(_drops("left", 2, "down")) and s.cond(_drops("left", 0, "some")) and s.cond(_drops("*", 0, "some"))
    s.drops_knocked.add("left")
    assert s.cond(_drops("left", 0, "down")) and s.cond(_drops("left", 3, "down")) and s.cond(_drops("right", 0, "up"))


def test_the_words():
    sys.path.insert(0, str(ROOT / "tools" / "mode_views"))
    try:
        import describe as D
    finally:
        sys.path.pop(0)
    for a, says in ((("left", 2, "down"), "left drop targets: target 2 is down"),
                    (("*", 0, "some"), "drop targets are partly down"), (("dance_floor", 0, "up"), "dance floor drop targets are all up")):
        assert D.cond(_drops(*a)) == says == value_words(_drops(*a))
    js = (ROOT / "pinball_decryptor" / "webui" / "static" / "js" / "tabs")
    helps = (js / "modes_palette_help.js").read_text(encoding="utf-8")
    assert "drops:" in helps and "drops_bank:" in helps
    assert 'case "drops"' in (js / "modes_views.js").read_text(encoding="utf-8")
    for lang in ("de", "es", "fr"):
        cat = json.loads((ROOT / "pinball_decryptor/webui/static/i18n" / (lang + ".json")).read_text(encoding="utf-8"))
        assert cat.get("a drop target is up or down") and cat.get("partly down")
