/* PAD-2621: Alice's rules (pinball_decryptor/plugins/dp/padrules_aaiw.c) on a stand-in for the game's memory: two
 * players in a co-op game pick characters with the flippers, and each ability changes what it says.  Prints one line a
 * check for tests/test_pad2621_alice_characters.py.  argv[1]: the lines the build writes. */
#include "padrules_aaiw.c"

static uint64_t paid;
static void add(void *me, int64_t p, uint32_t one) { (void)one; *(uint64_t *)me += (uint64_t)p; paid += (uint64_t)p; }
static int timer_s;
static void set_timer(void *t, int key, int s) { (void)t; if (!key) timer_s = s; }
static void save_on(void *t, int on) { (void)t; (void)on; }
static uint32_t setting(void *box, int which) { (void)box; (void)which; return 3; }
static uint32_t clock_ms = 1000;

/* one flipper state for a tick; lane or play */
static void tick(int lane, int left, int right)
{
    clock_ms += 5;
    aw_now = clock_ms;
    ac_game_tick();
    ap_tick(aw_now, lane, !lane, aw_up() + 1, left, right);
    aw_screen();
}
static void press(int left, int right) { tick(1, left, right); tick(1, 0, 0); }
static void show(const char *what) { printf("%s: %s | %s | %s | %d\n", what, aw_show.title, aw_show.line, aw_show.hint, aw_show.where); }
static void level(const char *what, int i)
{
    printf("%s: %u s %u shots save %u\n", what, (unsigned)pr_seconds(i), (unsigned)pr_complete(i), (unsigned)pr_ball_save_s(i));
}

int main(int argc, char **argv)
{
    static struct shared list[5];
    static struct pr_mode modes[2];
    static struct pr_data d = { .magic = PR_MAGIC, .count = 2, .coop = 1, .game = "AAIW" };
    volatile struct players *g;
    char *lines = strdup(argc > 1 ? argv[1] : "characters on");
    int n;
    aw_base = calloc(1, 0x400000);
    aw_add = add; aw_timer = set_timer; aw_save_on = save_on; aw_setting = setting;
    g = aw_game;
    for (n = 0; n < 5; n++) list[n].p = (uint8_t *)calloc(1, 0x100);
    g->list.at = list; g->list.end = list + 5;
    g->count = 1; g->up = 1; g->ball = 1;
    for (n = 0; n < 2; n++) {
        modes[n].name = modes[n].title = n ? "Kept" : "Tea";
        modes[n].seconds = 20; modes[n].complete = 8; modes[n].points = 1000; modes[n].panel = PR_PANEL_BOTTOM;
        modes[n].shots.n = 1; modes[n].shots.id[0] = 43;
    }
    modes[0].levels = 1;
    for (n = 0; n < 4; n++) modes[0].lv[n] = (struct pr_lrow){ 40, 4, 1, 3 };
    d.mode = modes;
    ac_lines(lines);
    aw_data = &d;
    pr_init(&d);
    cd_ready(d.coop);
    aw_in_game = 1;
    pr_game_start();
    ac_game_start();

    tick(1, 0, 0); show("one player");
    level("no character", 0);
    g->count = 2;
    tick(1, 1, 0); show("opened with a flipper held");           /* that press does not count */
    tick(1, 0, 0); show("let go");
    press(1, 0); show("back");
    press(0, 1); press(0, 1); show("on twice");
    tick(1, 0, 1); tick(1, 1, 1); show("both");                 /* the first of both does not step */
    tick(1, 1, 0); tick(1, 0, 0);
    printf("picked %d\n", cr_pick[1]);
    level("ace", 0); level("ace, use_handicap = no", 1);
    clock_ms += AP_SHOWN; tick(1, 0, 0); show("later");
    tick(0, 0, 0);

    g->up = 2;
    tick(1, 0, 0); show("player 2");
    press(0, 1); tick(0, 0, 0); show("launched");
    printf("picked %d\n", cr_pick[2]);
    aw_live = 1;
    pr_ball_start();
    PR.active = 0; PR.side = 0; PR.total = 0;
    pr_switch(43);
    printf("star: paid %llu, the mode's total %u\n", (unsigned long long)paid, PR.total);
    PR.active = PR_NONE;

    ac_game_start();                                             /* a new game: everyone picks again */
    g->up = 1;
    tick(1, 0, 0);
    clock_ms += CR_MS; tick(1, 0, 0); show("time is up");
    level("clock", 0); level("clock, use_handicap = no", 1);
    g->up = 2;
    tick(1, 0, 0);
    ac_game_tick(); ap_tick(aw_now, 0, 0, 2, 0, 0);              /* tilted */
    printf("after a tilt: %d %d\n", AP.up, cr_pick[2]);
    tick(1, 0, 0); press(1, 0); press(1, 1);
    printf("picked %s\n", cr[cr_pick[2]].name);
    aw_saved = 0; aw_ball_at = aw_now - 3000;
    ac_save_tick();
    printf("own save %d\n", timer_s);
    tick(1, 0, 0);
    aw_in_game = 0; aw_screen(); printf("hint after: '%s'\n", aw_show.hint);
    return 0;
}
