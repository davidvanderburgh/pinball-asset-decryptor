/* PAD-1805: the input trace on a JJP machine.
 *
 * Every switch edge of every game goes to /jjpe/temp/pad_input_trace.log, so a game
 * played on the machine can be played again on the emulator (Emulate JJP tab,
 * "Replay a machine game").  The JJP twin of Spike 2's /dump/pad_input_trace
 * (PAD-1786, MODE_SDK.md "The input trace"): the same [trace]/[swstate]/[sw]
 * lines, plus one [swmap] line per game naming where each switch sits in the
 * board's input frame, so a trace replays without the device dump.
 *
 * HOW.  The game's input frame cannot be read from here: the Sentinel envelope
 * resolves libc itself, so a read() hook never sees the board.  Every Switch
 * object keeps its live state at +62 (swdump.py), the electrical state the game
 * read from the frame.  A thread of our own reads those bytes for every entry
 * of the exported switch_table every 2 ms and keeps the changes.  It patches
 * nothing, calls nothing in the game but its getters, and runs whether or not
 * the card has modes (the installer gives up early when it has none).
 *
 * Games are told from the game's own getters, polled on the same thread
 * (hook_add is not safe off the installer thread):
 *   attract   the state the game's attract hook names; until it fires, a state
 *             held 10 s with no ball in play (never the boot state, the first seen);
 *   start     the state leaves attract and a ball comes into play within 60 s
 *             (the service menu leaves attract too, with no ball: dropped);
 *   ball end  the ball leaves play for 500 ms.  In play = the game's
 *             ball-in-play flag set AND the game in its ball-in-play state
 *             (jjpmodes' ingame_state, 5 on Wonka): the flag alone stays
 *             set from a game's first ball to its last, bonus and all;
 *   over      the state is back in attract for 1 s.
 *
 * Off with `input_trace = 0` in title.cfg, or JJP_INPUT_TRACE=0.
 * Included by jjpmodes.c; tests/test_jjp_input_trace.py builds it alone with a
 * fake game around it (JJP_TRACE_TEST). */

#define TR_RING      8192            /* edges kept in memory */
#define TR_LEAD_MS   15000           /* edges before the start kept as its lead */
#define TR_MAX_SW    512
#define TR_ROTATE    (2L * 1024 * 1024)
#define TR_TICK_US   2000

typedef struct { long ms; uint16_t idx; uint8_t on; } tr_edge_t;

static tr_edge_t tr_ring[TR_RING];
static unsigned tr_head, tr_count;               /* ring: oldest at head */
static void **tr_table;                          /* switch_table */
static int tr_n;                                 /* its entries */
static uint8_t tr_now[TR_MAX_SW];                /* last state seen, per entry */
static uint8_t tr_at_start[TR_MAX_SW];           /* the state as the state left attract */
static char tr_path[512] = "/jjpe/temp/pad_input_trace.log";
static int (*tr_state)(void), (*tr_ball)(void), (*tr_up)(void);
static long long (*tr_score)(int);
static int tr_attract = -1, tr_cand = -1;        /* attract state; one being timed */
static long tr_cand_since;
static int tr_phase;                             /* 0 attract, 1 left it (no ball yet), 2 game */
static long tr_left_ms, tr_ball_off_ms = -1, tr_back_ms = -1;
static int tr_in_ball, tr_games, tr_balls;
static unsigned tr_written;                      /* edges of the ring already in the file */
static long tr_game_edges;
static FILE *tr_f;
static char tr_title[96] = "?", tr_ver[48] = "?";
#define TR_FLUSH_MS  2000
static long tr_flushed_ms;                       /* when the edges were last written during a game */
static int tr_off;                               /* input_trace = 0: no trace file, the health counts still run */

#include "jjp_health.c"                         /* PAD-1796: health numbers and crash records */

static long long tr_sc(int p) { return tr_score ? tr_score(p) : 0; }

static int tr_open(void)
{
    if (tr_off) return 0;
    if (tr_f) return 1;
    tr_f = fopen(tr_path, "a");
    if (!tr_f) { lg("input trace: cannot write %s", tr_path); return 0; }
    return 1;
}

static void tr_close(void) { if (tr_f) { fclose(tr_f); tr_f = NULL; } }

static const char *tr_name(int i)
{
    const char *n = tr_table[i] ? *(char **)((char *)tr_table[i] + 8) : NULL;
    return n && *n ? n : "?";
}

/* Write the edges up to `upto` ms, then drop them from the ring.  A ball end is
 * seen 500 ms after it happened: the edges since stay for after its line. */
static void tr_flush_upto(long upto)
{
    if (tr_phase != 2 || !tr_open()) return;
    unsigned k = tr_written;
    for (; k < tr_count; k++) {
        tr_edge_t *e = &tr_ring[(tr_head + k) % TR_RING];
        if (e->ms > upto) break;
        fprintf(tr_f, "[sw] %ld ms %c%u\n", e->ms, e->on ? '+' : '-', (unsigned)e->idx);
    }
    tr_game_edges += k - tr_written;
    fflush(tr_f);
    tr_head = (tr_head + k) % TR_RING; tr_count -= k; tr_written = 0;
}

static void tr_flush(void) { tr_flush_upto(0x7fffffffffffffffL); }

static void tr_push(long ms, int idx, int on)
{
    if (tr_count == TR_RING) {                    /* full: the oldest goes (written or lead) */
        tr_head = (tr_head + 1) % TR_RING; tr_count--;
        if (tr_written) tr_written--;
    }
    tr_edge_t *e = &tr_ring[(tr_head + tr_count++) % TR_RING];
    e->ms = ms; e->idx = (uint16_t)idx; e->on = (uint8_t)on;
    if (tr_phase == 2 && tr_count >= TR_RING * 3 / 4) tr_flush();
}

static void tr_drop_old_lead(long ms)
{
    while (tr_count && tr_ring[tr_head].ms < ms - TR_LEAD_MS) { tr_head = (tr_head + 1) % TR_RING; tr_count--; }
}

static void tr_start(void)
{
    if (!tr_open()) {
        if (tr_off) { tr_games++; tr_balls = 0; tr_phase = 2; hl_game_start(); }   /* counted, not written */
        return;
    }
    long pos = ftell(tr_f);
    if (pos > TR_ROTATE) {                        /* the last games in 4 MB */
        tr_close();
        char old[600]; snprintf(old, sizeof old, "%s.1", tr_path);
        rename(tr_path, old);
        if (!tr_open()) return;
    }
    tr_games++; tr_balls = 0; tr_game_edges = 0;
    /* the lead: the edges up to 15 s before the state left attract */
    unsigned k = 0;
    while (k < tr_count && tr_ring[(tr_head + k) % TR_RING].ms < tr_left_ms - TR_LEAD_MS) k++;
    tr_head = (tr_head + k) % TR_RING; tr_count -= k;
    /* [swstate] is the state as the game started; the lead edges come before it, so
     * undo them from it for the state the lead starts from - the reader does that. */
    unsigned lead = 0;
    while (lead < tr_count && tr_ring[(tr_head + lead) % TR_RING].ms <= tr_left_ms) lead++;
    for (unsigned j = 0; j < lead; j++) {
        tr_edge_t *e = &tr_ring[(tr_head + j) % TR_RING];
        fprintf(tr_f, "[sw] %ld ms %c%u\n", e->ms, e->on ? '+' : '-', (unsigned)e->idx);
    }
    fprintf(tr_f, "[trace] %ld ms game %d start at %ld - %s %s, switches 0..%d\n",
            tr_left_ms, tr_games, (long)time(NULL) - (now_ms() - tr_left_ms) / 1000, tr_title, tr_ver, tr_n - 1);
    /* [swmap] idx=frame_byte.bit_mask[i].name: where each switch sits in the input frame
     * (i: an inverted opto); names lose their commas */
    fprintf(tr_f, "[swmap] %ld ms", tr_left_ms);
    for (int i = 0, first = 1; i < tr_n; i++) {
        if (!tr_table[i]) continue;
        const uint8_t *s = (const uint8_t *)tr_table[i];
        int inv = (*(const uint32_t *)(s + 0x24) & 0x2) != 0;
        char nm[64]; snprintf(nm, sizeof nm, "%s", tr_name(i));
        for (char *c = nm; *c; c++) if (*c == ',' || *c == '\n') *c = ';';
        fprintf(tr_f, "%s%d=%u.%u%s.%s", first ? " " : ",", i, s[60], s[61], inv ? "i" : "", nm);
        first = 0;
    }
    fputc('\n', tr_f);
    fprintf(tr_f, "[swstate] %ld ms closed", tr_left_ms);
    int any = 0;
    for (int i = 0; i < tr_n; i++) if (tr_at_start[i]) { fprintf(tr_f, "%s%d", any ? "," : " ", i); any = 1; }
    fputc('\n', tr_f);
    tr_game_edges = 0;
    tr_written = lead;
    tr_phase = 2;
    hl_game_start();
    tr_flush();
    lg("input trace: game %d recorded from its start (%d switches) to %s", tr_games, tr_n, tr_path);
}

static void tr_scores(char *b, size_t n)
{
    snprintf(b, n, "%lld %lld %lld %lld", tr_sc(1), tr_sc(2), tr_sc(3), tr_sc(4));
}

static void tr_ball_end(long ms)
{
    char sc[128]; tr_scores(sc, sizeof sc);
    tr_flush_upto(ms);
    if (!tr_open()) return;
    fprintf(tr_f, "[trace] %ld ms ball_end %d player %d scores %s\n", ms, ++tr_balls, tr_up ? tr_up() : 0, sc);
    fflush(tr_f);
}

static void tr_over(long ms)
{
    char sc[128]; tr_scores(sc, sizeof sc);
    tr_flush_upto(ms);
    if (tr_open()) {
        fprintf(tr_f, "[trace] %ld ms game %d over scores %s\n", ms, tr_games, sc);
        fflush(tr_f);
    }
    tr_close();
    lg("input trace: game %d over, %ld switch edge(s) written", tr_games, tr_game_edges);
    tr_phase = 0;
    hl_write(ms);
}

/* PAD-2469: JJP_TRACE_SCORES=1 (a replay a video is made of, never a machine) - the score as it changes,
 * "[score] <ms> ms player <n> <score>", looked at 20 times a second. */
static void tr_live_score(long ms)
{
    static int on = -1, who;
    static long at;
    static long long said = -1;
    if (on < 0) { const char *e = getenv("JJP_TRACE_SCORES"); on = e && *e == '1'; }
    if (!on || ms - at < 50 || !tr_up || !tr_score) return;
    at = ms;
    int p = tr_up();
    long long v = p >= 1 && p <= 4 ? tr_sc(p) : -1;
    if (v < 0 || (v == said && p == who) || !tr_open()) return;
    said = v; who = p;
    fprintf(tr_f, "[score] %ld ms player %d %lld\n", ms, p, v);
    fflush(tr_f);
}

/* One sample: every switch, then the game's state. */
static void tr_tick(long ms)
{
    for (int i = 0; i < tr_n; i++) {
        if (!tr_table[i]) continue;
        uint8_t v = ((const uint8_t *)tr_table[i])[62] ? 1 : 0;
        if (v != tr_now[i]) { tr_now[i] = v; tr_push(ms, i, v); hl_sw_edge(ms, i, v); }
    }
    int st = tr_state(), flag = tr_ball ? tr_ball() != 0 : 0, ball = flag && st == ingame_state;
    /* attract: the game's own attract hook says which state it is (jjpmodes' attract_st,
     * once attract_hooked: before that it holds the state at install, often boot);
     * until it fires, a state held 10 s with no ball in play, outside a game, but never
     * the first state seen: Wonka holds its boot state (2) for 25 s */
    static int tr_first = -1;
    if (tr_first < 0) tr_first = st;
    if (attract_hooked && attract_st >= 0 && tr_attract != attract_st && tr_phase == 0) {
        tr_attract = attract_st;
        lg("input trace: attract is state %d", tr_attract);
    }
    if ((tr_phase == 0 || tr_phase == 1) && !attract_hooked) {
        if (ball || st != tr_cand) { tr_cand = ball ? -1 : st; tr_cand_since = ms; }
        else if (ms - tr_cand_since >= 10000 && st != tr_attract && st != tr_first && tr_phase == 0) {
            tr_attract = st;
            lg("input trace: attract is state %d", st);
        }
    }
    switch (tr_phase) {
    case 0:
        if (tr_attract >= 0 && st != tr_attract) {
            tr_phase = 1; tr_left_ms = ms;
            memcpy(tr_at_start, tr_now, sizeof tr_at_start);
        } else tr_drop_old_lead(ms);
        break;
    case 1:
        if (ball) { tr_in_ball = 1; tr_ball_off_ms = -1; tr_back_ms = -1; tr_start(); }
        else if (st == tr_attract || ms - tr_left_ms > 60000) {
            tr_phase = 0;                         /* the service menu, or a start that never came */
            lg("input trace: state %d left attract for %ld s with no ball in play: not a game", st, (ms - tr_left_ms) / 1000);
            if (st != tr_attract) tr_attract = -1;   /* learn it again */
        }
        break;
    case 2:
        if (ball) { tr_ball_off_ms = -1; tr_in_ball = 1; }
        else if (tr_in_ball) {
            if (tr_ball_off_ms < 0) tr_ball_off_ms = ms;
            else if (ms - tr_ball_off_ms >= 500 && tr_in_ball) { tr_in_ball = 0; tr_ball_end(tr_ball_off_ms); }
        }
        if (st == tr_attract && !ball) {
            if (tr_back_ms < 0) tr_back_ms = ms;
            else if (ms - tr_back_ms >= 1000) {
                if (tr_in_ball) { tr_in_ball = 0; tr_ball_end(tr_back_ms); }
                tr_over(tr_back_ms);
            }
        } else tr_back_ms = -1;
        /* never back in attract (it was learned wrong): two minutes with no ball ends it */
        if (tr_phase == 2 && !ball && tr_ball_off_ms >= 0 && ms - tr_ball_off_ms >= 120000) {
            tr_over(tr_ball_off_ms);
            tr_attract = -1;
        }
        break;
    }
    if (tr_phase == 2) {
        tr_live_score(ms);
        /* PAD-2573: every 2 s, for PAD's Machine health page, which follows the file.  With no ball in play only up
         * to the moment it went: that may turn out a ball end, whose line comes before the edges after it. */
        if (ms - tr_flushed_ms >= TR_FLUSH_MS) {
            tr_flush_upto(tr_ball_off_ms >= 0 ? tr_ball_off_ms : ms);
            tr_flushed_ms = ms;
        }
    }
    hl_tick(ms);
}

/* title.cfg `input_trace = 0` (the installer's parser runs on another thread) */
static int tr_cfg_off(void)
{
    const char *e = getenv("JJP_INPUT_TRACE");
    if (e && (*e == '0' || !strcasecmp(e, "off"))) return 1;
    char p[600]; snprintf(p, sizeof p, "%s/title.cfg", moddir);
    FILE *f = fopen(p, "r");
    if (!f) return 0;
    char line[256]; int off = 0;
    while (fgets(line, sizeof line, f)) {
        char *s = line; while (*s == ' ' || *s == '\t') s++;
        if (strncmp(s, "input_trace", 11)) continue;
        s += 11; while (*s == ' ' || *s == '\t' || *s == '=') s++;
        off = *s == '0' || !strncasecmp(s, "off", 3) || !strncasecmp(s, "no", 2);
    }
    fclose(f);
    return off;
}

/* The game's version: the mode card's build.json beside the modes folder.  The
   rig has no mode card, so run_game.sh passes the image's version as
   PAD_GAME_VERSION (PAD-1817); a build.json, where there is one, still wins. */
static void tr_read_version(void)
{
    const char *g = getenv("GAMENAME");
    if (g && *g) snprintf(tr_title, sizeof tr_title, "%s", g);
    const char *v = getenv("PAD_GAME_VERSION");
    if (v && *v) snprintf(tr_ver, sizeof tr_ver, "%s", v);
    char p[600]; snprintf(p, sizeof p, "%s/../build.json", moddir);
    FILE *f = fopen(p, "r");
    if (!f) return;
    char buf[8192]; size_t n = fread(buf, 1, sizeof buf - 1, f); fclose(f); buf[n] = 0;
    const char *k = strstr(buf, "\"game_version\"");
    if (k && (k = strchr(k + 14, '"'))) {
        k++; size_t L = strcspn(k, "\""); if (L >= sizeof tr_ver) L = sizeof tr_ver - 1;
        memcpy(tr_ver, k, L); tr_ver[L] = 0;
    }
    if (!(g && *g) && (k = strstr(buf, "\"title\"")) && (k = strchr(k + 7, '"'))) {
        k++; size_t L = strcspn(k, "\""); if (L >= sizeof tr_title) L = sizeof tr_title - 1;
        memcpy(tr_title, k, L); tr_title[L] = 0;
    }
}

/* switch_table and its size; 0 when this game has none. */
static int tr_find_table(void)
{
    void *t = sym("switch_table");
    if (!t) return 0;
    const ElfW(Sym) *es = NULL; Dl_info di;
    if (!dladdr1(t, &di, (void **)&es, RTLD_DL_SYMENT) || !es || !es->st_size) return 0;
    tr_table = (void **)t;
    tr_n = (int)(es->st_size / sizeof(void *));
    if (tr_n > TR_MAX_SW) tr_n = TR_MAX_SW;
    return tr_n;
}

static void tr_setup_path(void)
{
    const char *p = getenv("JJP_INPUT_TRACE_FILE");
    if (p && *p) snprintf(tr_path, sizeof tr_path, "%s", p);
}

#ifndef JJP_TRACE_TEST
static void *tr_thread(void *arg)
{
    (void)arg;
    if (tr_cfg_off()) { lg("input trace: off (title.cfg input_trace); the health counts still run"); tr_off = 1; }
    tr_setup_path();
    tr_state = (int (*)(void))sym("_Z14jjpe_state_getv");
    tr_ball = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    tr_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    tr_score = (long long (*)(int))sym("_Z22score_get_player_scorei");
    if (!tr_state || !tr_ball || !tr_find_table()) {
        lg("input trace: off - this game exports no %s", !tr_state ? "jjpe_state_get" : !tr_ball ? "game_flow_get_ball_in_play" : "switch_table");
        return NULL;
    }
    /* the table fills as the game's constructors run */
    for (int t = 0; t < 600; t++) {
        int set = 0;
        for (int i = 1; i < tr_n; i++) if (tr_table[i]) set++;
        if (set >= tr_n - 2) break;
        usleep(100000);
    }
    sleep(3);
    tr_read_version();
    for (int i = 0; i < tr_n; i++) tr_now[i] = tr_table[i] && ((const uint8_t *)tr_table[i])[62] ? 1 : 0;
    if (!tr_off) lg("input trace: every switch edge of every game to %s (%d switches, %s %s)", tr_path, tr_n, tr_title, tr_ver);
    hl_setup();
    for (;;) { tr_tick(now_ms()); usleep(TR_TICK_US); }
    return NULL;
}
#endif
