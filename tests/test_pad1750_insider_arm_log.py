"""PAD-1750: the Insider gate's boot lines in mode.log must not contradict themselves.

A card of an attract flipper code's set and no modes (PAD-1746) holds nothing back, but insider_arm said
"score reports stay on this machine ... the achievement query ... is held back" and then "Insider Connected is
the game's own". The function is lifted from the runtime and run on the host for every kind of card.
"""
import os

from tests import test_spike2_mode_roster as R

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

ARM_MAIN = r"""
#include <stdio.h>
#include <stdarg.h>
#define MAP_R 1
static void say(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); printf("\n"); }
static int have_sites(const char *const *s) { (void)s; return 1; }
static pm_addr fn(const char *n) { return n[6] == 'h' ? 0x1000u : 0x2000u; }
static int achq_find(pm_addr a) { (void)a; return 28; }
static int hook(pm_addr a, void *f) { (void)a; (void)f; return 1; }
static int hook_veto(pm_addr a, void *f) { (void)a; (void)f; return 1; }
struct site_words { pm_addr addr; unsigned w[2]; };   /* PAD-2181: the sites here are not mapped - nothing to keep */
static struct site_words site_keep(pm_addr a) { struct site_words k = { a, { 0, 0 } }; return k; }
static void site_put_back(const struct site_words *k) { (void)k; }
static int on_agent_header(pm_reg *r) { (void)r; return 0; }
static int on_agent_begin(pm_reg *r) { (void)r; return 0; }
static int insider_achq = -1;
static pm_addr insider_achq_at = 0x3000u;
static unsigned insider_while, row_value = 1;
static int insider_per_game, coop_cfg_only, holds, coop, rec, attract, insider_gated;
static pm_addr row_at;
static pm_addr coop_setting_wanted(void) { return row_at; }
static int attract_holds(void) { return holds; }
static int coop_wanted(void) { return coop; }
static int rec_wanted(void) { return rec; }
static int attract_wanted(void) { return attract; }
static int maps_has(pm_addr a, unsigned n, int m) { (void)a; (void)n; (void)m; return 1; }
static int insider_holding(unsigned w, unsigned v) { (void)w; return v != 0; }
@ARM@
static void card(const char *name)
{
    insider_per_game = 0; insider_while = 0;
    printf("== %s\n", name);
    int armed = insider_arm();                                 /* before reading what it set */
    printf("armed %d per_game %d while %d\n", armed, insider_per_game, insider_while != 0);
    row_at = 0; coop_cfg_only = holds = coop = rec = attract = 0;
}
int main(void)
{
    card("modes");                                             /* a card with modes: everything held back */
    row_at = (pm_addr)(unsigned long)&row_value; coop = 1; card("coop row");
    coop_cfg_only = 1; coop = 1; card("coop per game");
    attract = 1; card("code only");                            /* PAD-1746: nothing held back */
    attract = 1; holds = 1; card("attract item");              /* an item that holds back: the whole gate */
    attract = 1; rec = 1; card("code and modes");
    return 0;
}
"""


def _run(tmp_path):
    src = open(RUNTIME, encoding="utf-8").read()
    arm = R._lift(src, "static int insider_arm(void)")
    out = R._host_run(tmp_path, ARM_MAIN.replace("@ARM@", arm), flags=("-no-pie", "-Wno-unused-variable"))
    cards, name = {}, None
    for line in out.splitlines():
        if line.startswith("== "):
            name = line[3:]
            cards[name] = []
        else:
            cards[name].append(line)
    return cards


def test_a_code_only_card_says_nothing_is_held_back_and_nothing_else(tmp_path):
    cards = _run(tmp_path)
    code = cards["code only"]
    assert code[-1] == "armed 1 per_game 1 while 0"
    lines = code[:-1]
    assert len(lines) == 1, lines
    assert lines[0].startswith("insider: the gate is hooked but holds nothing back (agent_header 0x00001000, "
                               "agent_begin 0x00002000, the achievement query is message type 28 at 0x00003000)")
    assert "score reports, achievements and the rest of Insider Connected are the game's own" in lines[0]
    assert "stay on this machine" not in lines[0] and "is held back" not in lines[0]


def test_every_card_that_holds_back_still_says_score_reports_stay(tmp_path):
    cards = _run(tmp_path)
    for name in ("modes", "coop row", "coop per game", "attract item", "code and modes"):
        lines = cards[name]
        assert lines[0].startswith("insider: score reports stay on this machine (the game session"), name
        assert "message type 28, loaded at 0x00003000, is held back" in lines[0], name
        assert not any("holds nothing back" in ln for ln in lines), name
    assert cards["modes"][1:] == ["armed 1 per_game 0 while 0"]
    assert cards["attract item"][1:] == ["armed 1 per_game 0 while 0"]
    assert cards["code and modes"][1:] == ["armed 1 per_game 0 while 0"]
    assert "only while the service menu's CO-OP PLAY says On" in cards["coop row"][1]
    assert cards["coop row"][-1] == "armed 1 per_game 0 while 1"
    assert "only for a game played as one of ours" in cards["coop per game"][1]
    assert cards["coop per game"][-1] == "armed 1 per_game 1 while 0"
