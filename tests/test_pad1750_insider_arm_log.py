"""PAD-1750: the Insider gate's boot lines in mode.log must not contradict themselves.

PAD-2422: the gate holds back per game on every card, except one with added Pokemon. The function is lifted from the runtime and run on the host for every kind of card.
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
static void insider_scores_arm(void) { }              /* PAD-2422: the kept scores, test_pad2422 has them */
static int insider_achq = -1;
static pm_addr insider_achq_at = 0x3000u;
static int insider_gated, insider_whole, insider_award, dex, award, dex_pools_on;
static int dex_wanted(void) { return dex; }
static void insider_award_arm(void) { insider_award = award; }
@ARM@
static void card(const char *name)
{
    int armed;
    printf("== %s\n", name);
    armed = insider_arm();
    printf("armed %d whole %d\n", armed, insider_whole);
    insider_gated = insider_whole = insider_award = dex = award = dex_pools_on = 0;
}
int main(void)
{
    award = 1; card("modes");
    card("no award");                                          /* a program whose award was not found */
    award = dex = 1; card("species");
    award = dex_pools_on = 1; card("pools");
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


def test_a_card_says_what_it_holds_back(tmp_path):
    cards = _run(tmp_path)
    for name, whole, words, query in (
            ("modes", 0, "every other game is sent as always", "is sent"),
            ("no award", 0, "every other game is sent as always", "is sent only on a card without modes"),
            ("species", 1, "added Pokemon change every game", "is not sent"),
            ("pools", 1, "added Pokemon change every game", "is not sent")):
        gate, ask, end = cards[name]
        assert gate.startswith("insider: the gate is in (agent_header 0x00001000, agent_begin 0x00002000)") and words in gate
        assert ask.startswith("insider: the achievement query (message type 28, loaded at 0x00003000) " + query), name
        assert end == "armed 1 whole %d" % whole
