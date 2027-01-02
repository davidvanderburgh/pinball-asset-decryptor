"""PAD-2422: Insider Connected is held back per game. Standard games are sent, whatever the card carries.

The gate's own functions, lifted from the runtime and run on the host through every kind of game."""
import os
import re

from tests import test_spike2_mode_roster as R

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")

MAIN = r"""
#include <stdio.h>
#include <string.h>
static int quiet = 1;
static void say(const char *f, ...) { (void)f; (void)quiet; }
static void str_copy(char *dst, unsigned cap, const char *src, unsigned n) { (void)n; strncpy(dst, src, cap - 1); }
#define INSIDER_ENDPOINT_MAX 96
#define INSIDER_CARRY_MS 2000ul
#define INSIDER_SESSION_START "/api/v3/game/session_start"
#define INSIDER_HIGH "/api/v1/game/high_score_events"
#define CHALLENGE_OWN 16
#define N_OWN_CHALLENGE 4
static char insider_endpoint[INSIDER_ENDPOINT_MAX];
static unsigned insider_dropped[4], insider_achq_held, insider_awards_held, insider_game;
static int insider_achq = 28, insider_gated = 1, insider_whole, insider_award = 1;
static volatile int insider_held, insider_late;
static volatile unsigned long insider_held_ms;
static struct { int stock; } own_challenge[N_OWN_CHALLENGE];
static struct { int pick; unsigned pick_game; } chg = { -1, 0 };
static volatile int own_pending = -1;
static unsigned long ms = 100000;
static unsigned game, mates;
static int in_game, practice, coop_pick, coop_free, ours, no_modes;
static unsigned long pm_ms(void) { return ms; }
static unsigned chg_game_now(void) { return game; }
static int pm_in_game(void) { return in_game; }
static unsigned pm_player(void) { return (unsigned)in_game; }
static int any_ours(void) { return ours; }
static int coop_game_now(void) { return coop_pick; }
static unsigned coop_teammates(void) { return mates; }
static int coop_insider_free(void) { return coop_free; }
static int insider_no_modes(void) { return no_modes; }
static int table_held;
static int timed;
static int tmg_one_ball(void) { return timed; }      /* PAD-2778: a timed game, from its Start on */
static int insider_table_held(void) { return table_held; }
static void insider_unseen(void) { }
static int msel_insider(void) { return practice ? 1 : -1; }
static void msel_session_start(void) {}
@FNS@
static int sent(const char *endpoint)
{
    unsigned r[8] = {0};
    r[1] = (unsigned)(unsigned long)endpoint;
    on_agent_header(r);
    r[2] = 5;
    return !on_agent_begin(r);
}
static int query(void) { unsigned r[8] = {0}; r[2] = 28; insider_endpoint[0] = 0; return !on_agent_begin(r); }
static int award(void) { unsigned r[8] = {0}; return !on_insider_award(r); }
static void tick(void) { insider_tick(); }
static int start(void) { game++; in_game = 1; ms += 5000; return sent("/api/v3/game/session_start"); }
static int update(void) { ms += 5000; tick(); return sent("/api/v3/game/session_update"); }
static int events(void) { return sent("/ingest/v1/game/game_events"); }
static int end(void) { in_game = 0; ms += 5000; return sent("/api/v3/game/session_end"); }
static int scores(void) { return sent("/api/v1/game/high_score_events"); }
#define P(x) printf(" %d", (x))
static void whole_game(const char *name)
{
    printf("%s", name); P(start()); P(update()); P(events()); P(award()); P(end()); P(scores()); printf("\n");
}
int main(void)
{
    printf("boot"); P(query()); P(scores()); printf("\n");
    whole_game("standard");
    printf("mode"); P(start()); P(update()); insider_taint("a mode begins", 1); P(update()); P(events()); P(award());
    P(sent("/api/v1/player/properties")); P(end()); P(scores()); printf("\n");
    whole_game("next");
    coop_pick = 1; printf("coop"); P(start()); coop_pick = 0; mates = 2; P(update()); P(award()); P(end()); mates = 0;
    P(scores()); printf("\n");
    whole_game("next");
    printf("joined"); P(start()); mates = 2; P(update()); P(end()); mates = 0; printf("\n");
    mates = 1; coop_free = 1; whole_game("characters"); mates = 0; coop_free = 0;
    practice = 1; whole_game("practice"); practice = 0;
    whole_game("next");
    /* Start + Left: a new game with no game over */
    printf("restart"); P(start()); insider_taint("a mode begins", 1); P(update());
    game++; ms += 5000; P(sent("/api/v3/game/session_end")); P(sent("/api/v3/game/session_start")); P(update()); P(award());
    P(end()); printf("\n");
    /* a mode on the ball start dispatched just before the game's own game_start */
    printf("early"); in_game = 1; ms += 5000; insider_taint("a mode begins", 1); ms += 100; game++;
    P(sent("/api/v3/game/session_start")); P(update()); P(end()); printf("\n");
    /* the start menu's pick of a challenge of ours, and of one of the game's own */
    own_pending = 1; printf("challenge"); P(start()); own_pending = -1; chg.pick = 17; chg.pick_game = game; P(update());
    P(end()); chg.pick = -1; printf("\n");
    own_challenge[1].stock = 1; own_pending = 1; whole_game("theirs"); own_pending = -1;
    insider_taint("out of a game", 1); whole_game("next");
    timed = 1; whole_game("timed"); timed = 0; whole_game("next");
    insider_award = 0; printf("no-award"); P(query()); no_modes = 1; P(query()); no_modes = 0; printf("\n");
    insider_award = 1; table_held = 1; whole_game("old-score"); table_held = 0;
    insider_whole = 1; printf("species"); P(query()); whole_game("");
    return 0;
}
"""


def _src():
    with open(RUNTIME, encoding="utf-8") as f:
        return f.read()


def test_only_a_game_something_of_ours_takes_part_in_stays_on_the_machine(tmp_path):
    src = _src()
    blocked = src[src.index("static const char *const INSIDER_BLOCKED[] = {"):]
    blocked = blocked[:blocked.index("};") + 3]
    fns = blocked + "\n".join(R._lift(src[src.index(sig + "\n{"):], sig) for sig in (
        "static int str_starts(const char *s, const char *prefix)", "static int insider_blocked(const char *endpoint)",
        "static void insider_new_game(unsigned game, unsigned long now)", "static void insider_taint(const char *why, int began)",
        "static int insider_holding_now(void)", "static void insider_tick(void)", "static void on_agent_header(pm_reg *r)",
        "static int on_agent_begin(pm_reg *r)", "static int on_insider_award(pm_reg *r)"))
    out = R._host_run(tmp_path, MAIN.replace("@FNS@", fns), flags=("-no-pie", "-Wno-unused-variable")).splitlines()
    # 1 = sent. A whole game: session_start, _update, events, an award, session_end, high scores
    assert out == ["boot 1 1",
                   "standard 1 1 1 1 1 1",
                   "mode 1 1 0 0 0 1 0 0",         # from the mode's start on; the player's own page still loads
                   "next 1 1 1 1 1 1",
                   "coop 0 0 0 0 0",
                   "next 1 1 1 1 1 1",
                   "joined 1 0 0",
                   "characters 1 1 1 1 1 1",
                   "practice 0 0 0 0 0 0",
                   "next 1 1 1 1 1 1",
                   "restart 1 0 0 1 1 1 1",        # the held game's end stays, the new game is sent
                   "early 0 0 0",
                   "challenge 0 0 0",
                   "theirs 1 1 1 1 1 1",
                   "next 1 1 1 1 1 1",
                   "timed 0 0 0 0 0 0",
                   "next 1 1 1 1 1 1",
                   "no-award 0 1",
                   "old-score 1 1 1 1 1 0",         # a held game's score is still among the machine's best
                   "species 0 0 0 0 0 0 0"]


def test_everything_that_changes_a_game_holds_it():
    src = _src()
    for sig, why in (("int pm_ball_save(unsigned seconds)", "a mode of ours gives a ball save"),
                     ("int pm_stock_pw_set(struct pm_stock_rule *r, long at, unsigned player, int value)",
                      "a mode of ours changed one of the game's rules"),
                     ("int pm_stock_w_set(struct pm_stock_rule *r, long at, int value)",
                      "a mode of ours changed one of the game's rules"),
                     ("static int stock_remap_shot(struct stock_rule *x, uint64_t *shot)", "a changed shot rule counted"),
                     ("static uint64_t stock_w_shot(pm_addr r0,", "a changed shot rule counted"),
                     ("int pm_multiball_start(unsigned balls, unsigned ballsave_s)", "one of the game's own"),
                     ("int pm_extra_ball(", "one of the game's own")):
        i = src.index(sig + "\n{") if sig.endswith(")") else [m.start() for m in re.finditer(re.escape(sig), src)][-1]
        body = src[i:src.index("\n}\n", i)]
        assert "insider_taint(" in body and why in body, sig
    # CHARACTERS plays a Standard game: the ball save the game itself would give holds nothing
    assert "insider_own_save = coop_insider_free();" in src and "if (!insider_own_save) insider_taint(" in src


SCORES = r"""
#include <stdio.h>
#include <string.h>
#define INSIDER_KEEP 48
#define PM_ADDR 1
static unsigned long long insider_kept[INSIDER_KEEP], insider_were[16];
static unsigned insider_kept_n, insider_were_n;
static int insider_kept_all, insider_scores_held, insider_gated = 1, held, unreadable, ours_in, writes;
static unsigned long long score[5], table[5] = { 500, 400, 300, 200, 100 };
static char file[INSIDER_KEEP * 21 + 8];
static long file_n;
static int insider_holding_now(void) { return held; }
static unsigned long long trace_score(unsigned p) { return score[p]; }
static unsigned insider_table(unsigned long long *out, int *ours)
{
    if (unreadable) return 0;
    if (ours) *ours = ours_in;
    memcpy(out, table, sizeof table);
    return 5;
}
static long insider_kept_text(char *b);
static void insider_kept_write(void) { file_n = insider_kept_text(file); writes++; }
@FNS@
static void enter(unsigned long long v)
{
    int k, j;
    for (k = 0; k < 5 && table[k] >= v; k++) ;
    if (k == 5) return;
    for (j = 4; j > k; j--) table[j] = table[j - 1];
    table[k] = v;
}
static void play(unsigned long long v, int h)
{
    held = h; score[1] = v; insider_scores(0); enter(v); insider_scores(1); held = 0;
    printf("%llu %d\n", v, insider_table_held());
}
int main(void)
{
    int k;
    play(350, 0);                               /* a Standard game's */
    play(50, 1);                                /* held, but not among the best */
    play(450, 1);                               /* held, and among them */
    insider_kept_n = 0; insider_kept_read(file, file_n); printf("power %d\n", insider_table_held());
    play(600, 0); play(700, 0); play(800, 0);   /* 450 is the last but one, then the last */
    play(900, 0);                               /* pushed out: the table goes again */
    held = 1; score[1] = 950; insider_scores(0); enter(950); held = 0;      /* switched off at the initials */
    insider_kept_n = 0; insider_kept_read(file, file_n); printf("off %d\n", insider_table_held());
    for (k = 0; k < 100; k++) { held = 1; score[1] = 10 + k; insider_scores(0); insider_scores(1); held = 0; }
    printf("full %d %d\n", insider_table_held(), insider_kept_n <= INSIDER_KEEP);
    ours_in = 1; printf("ours %d\n", insider_table_held()); ours_in = 0;
    insider_kept_all = 1; printf("all, readable %d\n", insider_table_held());
    insider_kept_write(); insider_kept_all = 0; insider_kept_read(file, file_n);
    unreadable = 1; printf("all, unreadable %d\n", insider_table_held());
    return 0;
}
"""


def test_a_held_games_score_keeps_the_high_score_table_on_the_machine_while_it_is_in_it(tmp_path):
    src = _src()
    fns = "\n".join(R._lift(src[src.index(sig + "\n{"):], sig) for sig in (
        "static int insider_among(unsigned long long v, const unsigned long long *l, unsigned n)",
        "static void insider_kept_read(const char *b, long n)", "static long insider_kept_text(char *b)",
        "static int insider_keep_score(unsigned long long v, const unsigned long long *table, unsigned table_n)",
        "static void insider_scores(int after)", "static int insider_table_held(void)"))
    out = R._host_run(tmp_path, SCORES.replace("@FNS@", fns), flags=("-no-pie", "-Wno-unused-variable")).splitlines()
    assert out == ["350 0", "50 0", "450 1", "power 1", "600 1", "700 1", "800 1", "900 0", "off 1", "full 1 1",
                   "ours 2", "all, readable 1", "all, unreadable 3"]
    assert "insider_scores(0);" in src and "insider_scores(1);" in src
