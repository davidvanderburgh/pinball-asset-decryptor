/* PAD-2392: the JJP mode runtime (tools/jjp_emu/jjpmodes.c, its real source) around a fake game, for a watched mode.
 *
 *   jjp_watch_harness <modes folder> <seconds to play>          PAD_BLK_DIR: where the watched modes write
 *
 * The folder is what a card has: title.cfg, *.mode and their built .so.  A ball is in play from the start and the first
 * mode is started at once.  Its proc is a thread, and as in the game only one proc runs at a time.  Built -rdynamic:
 * a mode's .so finds the runtime's jm_* calls in this program. */
#include "../tools/jjp_emu/jjpmodes.c"

int switch_other;                                /* PAD-2746: a switch of the game's that no mode names at the start */

static pthread_mutex_t turn = PTHREAD_MUTEX_INITIALIZER;
static int up_procs;
static int h_state(void) { return 5; }
static int h_player(void) { return 1; }
static int h_exists(unsigned id) { (void)id; return up_procs; }
static unsigned long long h_points;
static unsigned long long h_score(unsigned long long p, int x) { (void)x; h_points += p; return p; }
static void h_sleep(unsigned n) { pthread_mutex_unlock(&turn); usleep(8000 * n); pthread_mutex_lock(&turn); }
static void *h_proc(void *fn)
{
    pthread_mutex_lock(&turn);
    ((void (*)(unsigned))fn)(0);
    up_procs = 0;
    pthread_mutex_unlock(&turn);
    return NULL;
}
static unsigned h_create(unsigned id, void (*fn)(unsigned), int survive)
{
    (void)id; (void)survive;
    pthread_t t;
    up_procs = 1;
    if (pthread_create(&t, NULL, h_proc, (void *)fn)) return 0;
    pthread_detach(t);
    return 1;
}

int main(int argc, char **argv)
{
    if (argc < 3) return 2;
    snprintf(moddir, sizeof moddir, "%s", argv[1]);
    load_modes();
    if (!npm || !pms[0].cm) { lg("no mode with code in %s", moddir); return 3; }
    engine_proc = 1;
    state_get = h_state; player_up = h_player; score_up = h_score;
    p_cret = h_create; p_sleep = h_sleep; p_exists = h_exists;
    rules_on = 1; installed = 1;
    int started = 0;
    for (long i = 0; i < atol(argv[2]) * 50; i++) {
        usleep(20000);
        pthread_mutex_lock(&turn);
        if (!started) { started = 1; start_mode(&pms[0], 0); }
        starts_tick("the harness", 0);
        if (!running(&pms[0])) mode_over(&pms[0]);      /* as per_frame does */
        code14_frame(1);                         /* the game's frame hook: a mode's always() */
        pthread_mutex_unlock(&turn);
    }
    return 0;
}
