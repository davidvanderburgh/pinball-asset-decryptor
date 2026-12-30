/* PAD-2493: the JJP mode runtime (tools/jjp_emu/jjpmodes.c, its real source) around a fake game, played by a script on
 * stdin, a line a step:
 *
 *   sw <switch>      a playfield switch          state <n>     5 = a ball in play, 4 = between balls, 0 = attract
 *   press <switch>   a cabinet button            player <n>    who is up
 *   left | right     a flipper's press           balls <n>     balls in play
 *   event <word>     a game event                game          a new game's start
 *   raise <mode>     a start rule of its own     wait <ms>
 *   newgame <mode>   a new game: - an ordinary one, practice, or a mode's challenge game
 *   gameend <ABC>    the game takes its scores: each table that is on asks for one set of initials a player
 *   attract          the game's attract hook
 *   coop <players>   PAD-2496: a new game with that many players, title.cfg's co-op style
 *   score <points>   the player up's score        launched        the ball is in play, past the shooter lane
 *   saver <s>        the game's own ball save starts (its clock stands still)          over    the game's end
 *   asking           PAD-2690: the start of a game was sent to the app, which may answer with names and levels
 *   answer <json>    the app's answer
 *
 * Its procs are threads, one at a time, killed at a ball's end as the game's are.  Built -rdynamic: switches, lamps and
 * the flipper readers are found by name in this program. */
#include "../tools/jjp_emu/jjpmodes.c"

int switch_ramp_enter, switch_lane, switch_scoop, dswitch_scoop, dswitch_start, dswitch_action_button, lamp_a, lamp_b, lamp_c;
static volatile int h_l, h_r, h_st = 0, h_p = 1, h_balls = 1, gen;
int left_down(void) __asm__("_Z28jjpe_is_left_flipper_pressedv");
int left_down(void) { return h_l; }
int right_down(void) __asm__("_Z29jjpe_is_right_flipper_pressedv");
int right_down(void) { return h_r; }

static pthread_mutex_t turn = PTHREAD_MUTEX_INITIALIZER;
static struct { volatile int up; unsigned id; } procs[64];
static int h_state(void) { return h_st; }
static int h_player(void) { return h_p; }
static int h_bip(void) { return h_st == 5 ? h_balls : 0; }
static int h_exists(unsigned id) { for (int i = 0; i < 64; i++) if (procs[i].up && procs[i].id == id) return 1; return 0; }
static volatile int h_n = 1, h_cs;
static long long h_sc[9];
static unsigned long long h_score(unsigned long long p, int x) { (void)x; h_sc[h_p] += (long long)p; return p; }
static long long h_pscore(int p) { return p > 0 && p < 9 ? h_sc[p] : 0; }
static int h_num(void) { return h_n; }
static void h_req(int n, int cs) { if (cs > h_cs) h_cs = cs; lg("SAVER asked for %d ball(s), %d cs: %d cs", n, cs, h_cs); }
static void h_add(int n, int cs) { (void)n; (void)cs; }
static void h_kill(void) { h_cs = 0; lg("SAVER stopped"); }
static int h_running(void) { return h_cs > 0; }
static int h_left(void) { return h_cs; }
static __thread int my_slot, my_gen;
static void h_sleep(unsigned n)
{
    pthread_mutex_unlock(&turn); usleep(8000 * n); pthread_mutex_lock(&turn);
    if (my_gen != gen) { procs[my_slot].up = 0; pthread_mutex_unlock(&turn); pthread_exit(NULL); }
}
struct arg { void (*fn)(unsigned); int slot, gen; };
static void *h_proc(void *p)
{
    struct arg a = *(struct arg *)p;
    free(p);
    pthread_mutex_lock(&turn);
    my_slot = a.slot; my_gen = a.gen;
    if (a.gen == gen) a.fn(0);
    procs[a.slot].up = 0;
    pthread_mutex_unlock(&turn);
    return NULL;
}
static unsigned h_create(unsigned id, void (*fn)(unsigned), int survive)
{
    (void)survive;
    struct arg *a = malloc(sizeof *a);
    a->fn = fn; a->gen = gen;
    for (a->slot = 0; procs[a->slot].up; a->slot++) ;
    procs[a->slot].up = 1; procs[a->slot].id = id;
    pthread_t t;
    pthread_create(&t, NULL, h_proc, a);
    pthread_detach(t);
    return 1;
}
static const char *lname(void *o) { return o == &lamp_a ? "lamp_a" : o == &lamp_b ? "lamp_b" : "lamp_c"; }
static struct { void *o; unsigned v; } seen[8];
static void h_note(void *o, unsigned v)                 /* a lamp's colour, said when it is new */
{
    for (int i = 0; i < 8; i++)
        if (seen[i].o == o || !seen[i].o) {
            if (seen[i].o && seen[i].v == v) return;
            seen[i].o = o; seen[i].v = v;
            if (v == 0xffffffffu) lg("LAMP %s back", lname(o)); else lg("LAMP %s %06x", lname(o), v);
            return;
        }
}
static void h_lset(void *o, void *lb, unsigned char r, unsigned char g, unsigned char b, unsigned char a)
{ (void)lb; (void)a; h_note(o, (unsigned)r << 16 | (unsigned)g << 8 | b); }
static void h_ltr(void *o, void *lb) { (void)lb; h_note(o, 0xffffffffu); }

static void *h_loop(void *x)
{
    (void)x;
    for (;;) {
        usleep(10000);
        pthread_mutex_lock(&turn);
        starts_tick("the harness", 0);
        pthread_mutex_lock(&mu);
        per_frame();
        if (co_on) co_frame();
        pthread_mutex_unlock(&mu);
        pthread_mutex_unlock(&turn);
    }
    return NULL;
}

static void h_newgame(const char *w)                    /* as played_game_start does: ch_game_start, then the practice's */
{
    pr_pick = strcmp(w, "practice") ? -1 : 0;
    ch_game_start();
    ch_mode = NULL;
    for (int i = 0; i < npm; i++) if (!strcmp(pms[i].name, w)) { ch_mode = &pms[i]; ch_player = 1; }
    ch_in_game = ch_mode != NULL || pr_pick >= 0;
}
static void h_gameend(const char *ini)                  /* HighScoreToDate::game_end over our tables, through their vtable */
{
    static pad_hs h[8];
    int on[8] = {0}, won[8] = {0};
    for (int i = 0; i < npm && i < 8; i++) {
        h[i].vt = hs_vt + 2; h[i].m = &pms[i];
        on[i] = hs_enabled(&h[i]);
        lg("table \"%s\" is %s", pms[i].name, on[i] ? "on" : "off");
        if (on[i]) hs_check(&h[i], "PAD");
    }
    for (int p = 1; p <= MAX_PLAYERS; p++) {
        int any = 0;
        for (int i = 0; i < npm && i < 8; i++) if (on[i] && hs_winner(&h[i], p) >= 0) any = won[i] = 1;
        if (!any) continue;
        lg("INITIALS player %d", p);
        for (int i = 0; i < npm && i < 8; i++) if (on[i] && hs_winner(&h[i], p) >= 0) hs_store(&h[i], p, ini);
    }
}

int main(int argc, char **argv)
{
    static int lb[64];
    if (argc < 2) return 2;
    snprintf(moddir, sizeof moddir, "%s", argv[1]);
    attract_state = 0; ingame_state = 5;
    state_get = h_state; player_up = h_player; score_up = h_score; balls_in_play = h_bip;
    p_cret = (__typeof__(p_cret))h_create; p_sleep = h_sleep; p_exists = h_exists;
    lamp_set = (__typeof__(lamp_set))h_lset; lamp_tr = (__typeof__(lamp_tr))h_ltr; our_lb = (__typeof__(our_lb))lb;
    load_modes();
    engine_proc = 1; installed = 1; rules_on = 1;
    hb_installed = 1; vm_nkvts = 1;
    co_score = h_pscore; co_up = h_player; co_num = h_num; co_installed = co_on;
    mb_request = h_req; mb_add = h_add; mb_kill_saver = h_kill; saver_running = h_running; saver_time = h_left;
    cd_install();
    sel_install();
    for (int i = 0; i < npm; i++) if (pms[i].ts_places) ts_load(&pms[i]);
    pthread_t t;
    pthread_create(&t, NULL, h_loop, NULL);
    char line[200], w[100];
    while (fgets(line, sizeof line, stdin)) {
        int n = 0;
        *w = 0;
        sscanf(line, "%*s %99s", w);
        n = atoi(w);
        if (!strncmp(line, "wait", 4)) { usleep(n * 1000); continue; }
        lg("> %.*s", (int)strcspn(line, "\n"), line);
        if (!strncmp(line, "left", 4)) { h_l = 1; usleep(60000); h_l = 0; usleep(60000); continue; }
        if (!strncmp(line, "right", 5)) { h_r = 1; usleep(60000); h_r = 0; usleep(60000); continue; }
        if (!strncmp(line, "asking", 6)) { names_on("1", 0, 0); names_take_levels(hc_on); names_game_start(1, 1); continue; }
        if (!strncmp(line, "answer", 6)) {
            char http[400];
            int k = (int)strcspn(line + 7, "\n");
            k = snprintf(http, sizeof http, "HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%.*s", k, k, line + 7);
            names_answer(http, (unsigned)k, 200, 1);
            continue;
        }
        pthread_mutex_lock(&turn);
        if (!strncmp(line, "sw ", 3)) on_switch(sw_index(w));
        else if (!strncmp(line, "press", 5)) lg("press %s: %s", w, sel_swallow(sw_index(w)) ? "swallowed" : "the game's");
        else if (!strncmp(line, "state", 5)) { if (h_st == 5 && n != 5) gen++; h_st = n; }
        else if (!strncmp(line, "player", 6)) h_p = n;
        else if (!strncmp(line, "balls", 5)) h_balls = n;
        else if (!strncmp(line, "newgame", 7)) { pthread_mutex_lock(&mu); h_newgame(w); pthread_mutex_unlock(&mu); }
        else if (!strncmp(line, "gameend", 7)) h_gameend(w);
        else if (!strncmp(line, "coop", 4)) { h_n = n; h_p = 1; h_st = 4; memset(h_sc, 0, sizeof h_sc); co_hk_game_start(NULL); }
        else if (!strncmp(line, "score", 5)) h_sc[h_p] = atoll(w);
        else if (!strncmp(line, "launched", 8)) cd_hk_valid(NULL);
        else if (!strncmp(line, "saver", 5)) h_cs = n * 100;
        else if (!strncmp(line, "over", 4)) { h_st = 0; co_hk_attract(NULL); }
        else if (!strncmp(line, "attract", 7)) { h_st = 0; hk_attract(NULL); }
        else if (!strncmp(line, "game", 4)) { h_st = 4; for (int i = 0; i < npm; i++) if (pms[i].carried) pms[i].carry_end = "a new game"; }
        else if (!strncmp(line, "event", 5)) { for (int e = 0; e < NEVENTS; e++) if (!strcmp(EVENTS[e].word, w)) on_event(e); }
        else if (!strncmp(line, "raise", 5)) {
            pthread_mutex_lock(&mu);
            for (int i = 0; i < npm; i++) if (!strcmp(pms[i].name, w)) raise_start(&pms[i], "its rule");
            pthread_mutex_unlock(&mu);
        }
        pthread_mutex_unlock(&turn);
    }
    return 0;
}
