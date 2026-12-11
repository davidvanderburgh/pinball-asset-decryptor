/* pbmodes.h - custom rule modes inside a Pinball Brothers game (PAD-2032): the JJP / Spooky `.mode` files, run by
 * padvm_pbio.c's preload in both of the machine's programs. docs/plans/pb_custom_modes.md has the whole design.
 *
 *   THE MODES. $PADVM_DIR/padmodes.cfg, written by the app (tools/pb_modes/mkpbmodes.py) from a mode folder and the
 *   title's port report: plain numbers - switch, lamp, coil and sound numbers, and where the game keeps the calls and
 *   values the modes use. Those places are good for one program only: the file names its size and FNV-1a 64 hash,
 *   and a game program that is not that one runs no modes at all (it says so in padvm.log).
 *   IN PINPROG: THE RULES. Every switch change the board reports (the I/O boards' 0x54 0x31 <sw> <0|1> frame, or a
 *   FAST Neuron's -L:/L: line) goes into a small queue; every FreeWPC task sleeps through pth_nap, and there, between
 *   two of the game's own tasks, the queue is played through the modes. A mode is started by its start switches,
 *   events, score or combo, scores its shots through the game's own score_long_unmultiplied (BCD, no multipliers),
 *   plays the game's own sounds with sound_send, fires coils with sol_request_async (the call that does not sleep)
 *   and flashes lamps with lamp_set_mode(lamp, 4), giving each lamp its own mode back at the end. A mode ends on
 *   time, on completion, at the end of the ball (the bonus, a tilt, the next player or ball) and at game over.
 *   IN VIDPROG: THE PANEL. The running mode's title, points and seconds left are in a second shared file
 *   ($PADVM_DIR/padmodes.shared); each SDL_RenderPresent of the main screen draws them in a box with the game's own
 *   SDL2_ttf and one of its own fonts (fonts/<file>.ttf, beside vidprog).
 */
#define PM_MAX 24
#define PM_SW 16
#define PM_LAMPS 24
#define PM_MAGIC 0x504d4431u             /* "PMD1" */

typedef struct {
    char title[48];
    int start[PM_SW], nstart, start_count, reset_ball, once;      /* once: 0 no, 1 a ball, 2 a game */
    int start_on;                                                 /* PM_EV_* bits */
    long start_score;
    int combo[PM_SW], ncombo, combo_ms;
    int shots[PM_SW], nshots;
    long points, complete_points;
    int seconds, complete;
    int snd[4];                                                   /* start, shot, complete, end: -1 none */
    int lamps[PM_LAMPS], nlamps;
    int coil[3];                                                  /* start, shot, complete: -1 none */
    int panel;                                                    /* 0 middle, 1 bottom, 2 top, 3 none */
    uint32_t col[4];                                              /* title, value, timer, box: RRGGBBAA, 0 default */
    /* the state, per player up (1-4 -> 0-3) */
    int count[4], done_ball[4], done_game[4], score_seen[4], combo_pos[4];
    double combo_at[4];
} pm_mode_t;

enum { PM_EV_BALL = 1, PM_EV_FIRST = 2, PM_EV_PLAYFIELD = 4 };
enum { PM_SND_START, PM_SND_SHOT, PM_SND_COMPLETE, PM_SND_END };

typedef struct {
    uint32_t magic;
    volatile uint32_t seq;                 /* moves on every change */
    volatile int32_t on;                   /* 0 nothing, 1 running, 2 just ended (the result shown a moment) */
    volatile int32_t secs, panel, result;  /* result: 1 complete, 2 time up, 3 the ball ended */
    volatile int64_t value;
    char title[48];
    uint32_t col[4];
} pm_shared_t;

static struct {
    int on, fast, bps;
    pm_mode_t m[PM_MAX];
    int n;
    char font[200];
    /* the game's own, at this program's places */
    void (*score)(const uint8_t *);
    void (*sound)(unsigned);
    void (*sol)(unsigned);
    void (*lamp_set)(unsigned, unsigned);
    volatile uint8_t *in_game, *in_tilt, *in_bonus, *player_up, *ball_up, *valid_playfield, *scores;
    volatile uint32_t *lamp_modes;
    /* the running mode */
    int run, hits, saved[PM_LAMPS];
    long total;
    double t_end, shown_until;
    /* the game as last seen */
    int last_in_game, last_tilt, last_bonus, last_up, last_ball, last_pf;
    pm_shared_t *sh;
} PM = {.run = -1};

static volatile uint16_t pm_q[512];
static volatile unsigned pm_qh, pm_qt;

/* a switch went made (on 1) or open: from the board's own read, any thread */
static void pm_edge(int sw, int on)
{
    if (!PM.on || !on || sw < 0 || sw > 255) return;
    unsigned h = pm_qh;
    if (h - pm_qt >= 512) return;                                 /* a full queue drops the newest */
    pm_q[h & 511] = (uint16_t)sw;
    __sync_synchronize();
    pm_qh = h + 1;
}

/* a FAST Neuron's line "-L:<hex>" (made) */
static void pm_fast_line(const char *s)
{
    if (!PM.on || !s || s[0] != '-' || s[1] != 'L' || s[2] != ':') return;
    char *e;
    long v = strtol(s + 3, &e, 16);
    if (e != s + 3) pm_edge((int)v, 1);
}

static int pm_list(const char *s, int *out, int cap)
{
    return ints(s, out, cap);
}

static uint32_t pm_hex(const char *s)
{
    while (*s == ' ' || *s == '#') s++;
    return (uint32_t)strtoul(s, NULL, 16);
}

static void pm_shared_map(void)
{
    char p[700];
    snprintf(p, sizeof p, "%s/padmodes.shared", C.dir);
    int fd = open(p, O_RDWR | O_CREAT, 0666);
    if (fd < 0) { say("modes: no shared file %s (%s): no panel", p, strerror(errno)); return; }
    fchmod(fd, 0666);
    void *m = MAP_FAILED;
    if (ftruncate(fd, sizeof(pm_shared_t)) == 0)
        m = mmap(NULL, sizeof(pm_shared_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return;
    PM.sh = (pm_shared_t *)m;
    if (PM.sh->magic != PM_MAGIC || role == 1) { memset(PM.sh, 0, sizeof *PM.sh); PM.sh->magic = PM_MAGIC; }
}

/* $PADVM_DIR/padmodes.cfg -> PM; role 1 checks the program and finds the game's places */
static void pm_init(void)
{
    const char *d = getenv("PADVM_DIR");
    if (!d || !*d) return;
    char p[700];
    snprintf(p, sizeof p, "%s/padmodes.cfg", d);
    FILE *f = fopen(p, "r");
    if (!f) return;
    if (!C.dir[0]) snprintf(C.dir, sizeof C.dir, "%s", d);
    unsigned long size = 0;
    unsigned long long hash = 0, thash = 0;
    unsigned long tsize = 0;
    unsigned long a[16] = {0};
    static const char *names[] = {"score", "sound", "sol", "lamp_set", "in_game", "in_tilt", "in_bonus", "player_up",
                                  "ball_up", "valid_playfield", "scores", "lamp_modes", NULL};
    char ln[600];
    pm_mode_t *m = NULL;
    while (fgets(ln, sizeof ln, f)) {
        char *nl = strpbrk(ln, "\r\n");
        if (nl) *nl = 0;
        char k[40] = "";
        int off = 0;
        if (sscanf(ln, "%39s %n", k, &off) < 1 || k[0] == '#') continue;
        const char *v = ln + off;
        if (!strcmp(k, "prog")) sscanf(v, "%lu %llx", &size, &hash);
        else if (!strcmp(k, "text")) sscanf(v, "%lu %llx", &tsize, &thash);
        else if (!strcmp(k, "proto")) PM.fast = !strcmp(v, "fast");
        else if (!strcmp(k, "bps")) PM.bps = atoi(v);
        else if (!strcmp(k, "font")) snprintf(PM.font, sizeof PM.font, "%s", v);
        else if (!strcmp(k, "addr")) {
            char nm[40];
            unsigned long x;
            if (sscanf(v, "%39s %lx", nm, &x) == 2)
                for (int i = 0; names[i]; i++) if (!strcmp(nm, names[i])) a[i] = x;
        } else if (!strcmp(k, "mode")) {
            if (PM.n >= PM_MAX) { m = NULL; continue; }
            m = &PM.m[PM.n++];
            memset(m, 0, sizeof *m);
            m->start_count = 1; m->combo_ms = 5000; m->points = 0; m->seconds = 20;
            for (int i = 0; i < 4; i++) m->snd[i] = -1;
            for (int i = 0; i < 3; i++) m->coil[i] = -1;
        } else if (!m) continue;
        else if (!strcmp(k, "title")) snprintf(m->title, sizeof m->title, "%s", v);
        else if (!strcmp(k, "start")) m->nstart = pm_list(v, m->start, PM_SW);
        else if (!strcmp(k, "start_count")) m->start_count = atoi(v) > 0 ? atoi(v) : 1;
        else if (!strcmp(k, "start_reset")) m->reset_ball = !strcmp(v, "ball");
        else if (!strcmp(k, "start_once")) m->once = !strcmp(v, "ball") ? 1 : !strcmp(v, "game") ? 2 : 0;
        else if (!strcmp(k, "start_on")) m->start_on = atoi(v);
        else if (!strcmp(k, "start_score")) m->start_score = atol(v);
        else if (!strcmp(k, "combo")) m->ncombo = pm_list(v, m->combo, PM_SW);
        else if (!strcmp(k, "combo_ms")) m->combo_ms = atoi(v);
        else if (!strcmp(k, "shots")) m->nshots = pm_list(v, m->shots, PM_SW);
        else if (!strcmp(k, "points")) m->points = atol(v);
        else if (!strcmp(k, "seconds")) m->seconds = atoi(v);
        else if (!strcmp(k, "complete")) m->complete = atoi(v);
        else if (!strcmp(k, "complete_points")) m->complete_points = atol(v);
        else if (!strcmp(k, "snd_start")) m->snd[PM_SND_START] = atoi(v);
        else if (!strcmp(k, "snd_shot")) m->snd[PM_SND_SHOT] = atoi(v);
        else if (!strcmp(k, "snd_complete")) m->snd[PM_SND_COMPLETE] = atoi(v);
        else if (!strcmp(k, "snd_end")) m->snd[PM_SND_END] = atoi(v);
        else if (!strcmp(k, "lamps")) m->nlamps = pm_list(v, m->lamps, PM_LAMPS);
        else if (!strcmp(k, "coil_start")) m->coil[0] = atoi(v);
        else if (!strcmp(k, "coil_shot")) m->coil[1] = atoi(v);
        else if (!strcmp(k, "coil_complete")) m->coil[2] = atoi(v);
        else if (!strcmp(k, "panel")) m->panel = atoi(v);
        else if (!strcmp(k, "color_title")) m->col[0] = pm_hex(v);
        else if (!strcmp(k, "color_value")) m->col[1] = pm_hex(v);
        else if (!strcmp(k, "color_timer")) m->col[2] = pm_hex(v);
        else if (!strcmp(k, "color_panel")) m->col[3] = pm_hex(v);
    }
    fclose(f);
    if (!PM.n) { say("modes: %s has no modes", p); return; }
    if (role == 2) { pm_shared_map(); PM.on = PM.sh != NULL; return; }
    /* pinprog: this program, and no other, is the one the places were read from */
    uint8_t *b = NULL;
    uint32_t n = 0;
    if (read_file("/proc/self/exe", &b, &n) || n < sizeof(Elf64_Ehdr)) { free(b); say("modes: cannot read the game program"); return; }
    unsigned long long h = 14695981039346656037ULL;
    for (uint32_t i = 0; i < n; i++) { h ^= b[i]; h *= 1099511628211ULL; }
    uintptr_t bias = 0;
    Elf64_Ehdr *eh = (Elf64_Ehdr *)b;
    if (eh->e_type == ET_DYN) {
        Elf64_Phdr *ph = (Elf64_Phdr *)(b + eh->e_phoff);
        for (int i = 0; i < eh->e_phnum; i++)
            if (ph[i].p_type == PT_PHDR) bias = getauxval(AT_PHDR) - ph[i].p_vaddr;
    }
    /* the emulator gives the program another loader path (patchelf): the file changes, its code, strings and tables
       (.text, .rodata, .data, as mkpbmodes.text_id) don't */
    int same = n == size && h == hash;
    if (!same && tsize) {
        static const char *const secs[] = {".text", ".rodata", ".data"};
        unsigned long long t = 14695981039346656037ULL;
        unsigned long got = 0;
        int found = 0;
        if (eh->e_shoff && eh->e_shentsize == sizeof(Elf64_Shdr) && eh->e_shoff + (uint64_t)eh->e_shnum * sizeof(Elf64_Shdr) <= n
            && eh->e_shstrndx < eh->e_shnum) {
            Elf64_Shdr *sh = (Elf64_Shdr *)(b + eh->e_shoff);
            Elf64_Shdr *ss = &sh[eh->e_shstrndx];
            for (int k = 0; k < 3; k++)
                for (int i = 0; i < eh->e_shnum; i++) {
                    if (ss->sh_offset + sh[i].sh_name >= n || strcmp((char *)b + ss->sh_offset + sh[i].sh_name, secs[k])) continue;
                    if (sh[i].sh_offset + sh[i].sh_size > n) break;
                    for (uint64_t j = 0; j < sh[i].sh_size; j++) { t ^= b[sh[i].sh_offset + j]; t *= 1099511628211ULL; }
                    got += sh[i].sh_size;
                    found++;
                    break;
                }
        }
        same = found == 3 && got == tsize && t == thash;
        if (same) say("modes: this game program is the modes' own with another loader path (the emulator's)");
    }
    free(b);
    if (!same) {
        say("modes: this game program (%u bytes, %016llx) is not the one the modes were built for (%lu bytes, %016llx): "
            "no modes", n, h, size, hash);
        return;
    }
    for (int i = 0; names[i]; i++)
        if (!a[i]) { say("modes: the file has no place for %s: no modes", names[i]); return; }
    if (PM.bps < 4 || PM.bps > 8) { say("modes: bps %d: no modes", PM.bps); return; }
    PM.score = (void (*)(const uint8_t *))(a[0] + bias);
    PM.sound = (void (*)(unsigned))(a[1] + bias);
    PM.sol = (void (*)(unsigned))(a[2] + bias);
    PM.lamp_set = (void (*)(unsigned, unsigned))(a[3] + bias);
    PM.in_game = (volatile uint8_t *)(a[4] + bias);
    PM.in_tilt = (volatile uint8_t *)(a[5] + bias);
    PM.in_bonus = (volatile uint8_t *)(a[6] + bias);
    PM.player_up = (volatile uint8_t *)(a[7] + bias);
    PM.ball_up = (volatile uint8_t *)(a[8] + bias);
    PM.valid_playfield = (volatile uint8_t *)(a[9] + bias);
    PM.scores = (volatile uint8_t *)(a[10] + bias);
    PM.lamp_modes = (volatile uint32_t *)(a[11] + bias);
    pm_shared_map();
    PM.on = 1;
    say("modes: %d mode%s for this game (%s board)", PM.n, PM.n == 1 ? "" : "s", PM.fast ? "a FAST" : "PB's I/O");
}

/* ------------------------------------------------------------------------------------------ pinprog: the rules */
static long pm_player_score(int up)
{
    long v = 0;
    for (int i = 0; i < PM.bps; i++) {
        uint8_t b = PM.scores[(up - 1) * PM.bps + i];
        v = v * 100 + (b >> 4) * 10 + (b & 15);
    }
    return v;
}

static void pm_pay(long pts)
{
    if (pts <= 0 || !*PM.in_game) return;
    uint8_t bcd[8] = {0};
    long v = pts;
    for (int i = PM.bps - 1; i >= 0 && v; i--) { bcd[i] = (uint8_t)((v % 10) | ((v / 10 % 10) << 4)); v /= 100; }
    int up = *PM.player_up;
    long before = up >= 1 && up <= 4 ? pm_player_score(up) : -1;
    PM.score(bcd);
    say("modes: scored %ld: player %d %ld -> %ld", pts, up, before, up >= 1 && up <= 4 ? pm_player_score(up) : -1);
}

static void pm_sound(int code)
{
    if (code < 0) return;
    PM.sound((unsigned)code);
    say("modes: sound %d", code);
}

static void pm_coil(int sol)
{
    if (sol < 0) return;
    PM.sol((unsigned)sol);
    say("modes: coil %d", sol);
}

static void pm_panel(void)
{
    if (!PM.sh) return;
    pm_mode_t *m = &PM.m[PM.run];
    snprintf(PM.sh->title, sizeof PM.sh->title, "%s", m->title);
    memcpy(PM.sh->col, m->col, sizeof m->col);
    PM.sh->panel = m->panel;
    PM.sh->value = PM.total;
    PM.sh->secs = m->seconds > 0 ? (int)(PM.t_end - now_s() + 0.999) : -1;
    if (PM.sh->secs < 0 && m->seconds > 0) PM.sh->secs = 0;
    PM.sh->on = 1;
    PM.sh->seq++;
}

static void pm_start(int i, const char *why)
{
    pm_mode_t *m = &PM.m[i];
    int up = *PM.player_up;
    PM.run = i; PM.hits = 0; PM.total = 0;
    PM.t_end = now_s() + m->seconds;
    if (up >= 1 && up <= 4) { m->done_ball[up - 1] = 1; m->done_game[up - 1] = 1; }
    say("modes: %s started (%s)", m->title, why);
    pm_sound(m->snd[PM_SND_START]);
    pm_coil(m->coil[0]);
    for (int k = 0; k < m->nlamps; k++) {
        PM.saved[k] = (int)PM.lamp_modes[m->lamps[k]];
        PM.lamp_set((unsigned)m->lamps[k], 4);
    }
    pm_panel();
}

static void pm_end(int result, const char *why)
{
    if (PM.run < 0) return;
    pm_mode_t *m = &PM.m[PM.run];
    for (int k = 0; k < m->nlamps; k++) PM.lamp_set((unsigned)m->lamps[k], (unsigned)PM.saved[k]);
    if (result == 2) pm_sound(m->snd[PM_SND_END]);
    say("modes: %s over (%s): %d shot%s, %ld points", m->title, why, PM.hits, PM.hits == 1 ? "" : "s", PM.total);
    if (PM.sh) {
        PM.sh->result = result;
        PM.sh->value = PM.total;
        PM.sh->secs = -1;
        PM.sh->on = result == 3 ? 0 : 2;
        PM.sh->seq++;
    }
    PM.shown_until = now_s() + 2.5;
    PM.run = -1;
}

static int pm_has(const int *l, int n, int sw)
{
    for (int i = 0; i < n; i++) if (l[i] == sw) return 1;
    return 0;
}

static void pm_shot(int sw)
{
    pm_mode_t *m = &PM.m[PM.run];
    const int *l = m->nshots ? m->shots : m->start;
    int n = m->nshots ? m->nshots : m->nstart;
    if (!pm_has(l, n, sw)) return;
    PM.hits++;
    PM.total += m->points;
    pm_pay(m->points);
    if (m->complete > 0 && PM.hits >= m->complete) {
        PM.total += m->complete_points;
        pm_pay(m->complete_points);
        pm_sound(m->snd[PM_SND_COMPLETE]);
        pm_coil(m->coil[2]);
        pm_end(1, "complete");
        return;
    }
    pm_sound(m->snd[PM_SND_SHOT]);
    pm_coil(m->coil[1]);
    pm_panel();
}

static int pm_may(pm_mode_t *m, int up)
{
    if (m->once == 1 && m->done_ball[up - 1]) return 0;
    if (m->once == 2 && m->done_game[up - 1]) return 0;
    return 1;
}

/* a start rule of mode i fired: counted toward start_count */
static void pm_fire(int i, int up, const char *why)
{
    pm_mode_t *m = &PM.m[i];
    if (!pm_may(m, up)) return;
    if (++m->count[up - 1] < m->start_count) { say("modes: %s %d of %d (%s)", m->title, m->count[up - 1], m->start_count, why); return; }
    m->count[up - 1] = 0;
    pm_start(i, why);
}

static void pm_switch(int sw, int up)
{
    if (PM.run >= 0) { pm_shot(sw); return; }
    char why[48];
    for (int i = 0; i < PM.n && PM.run < 0; i++) {
        pm_mode_t *m = &PM.m[i];
        if (pm_has(m->start, m->nstart, sw)) { snprintf(why, sizeof why, "switch %d", sw); pm_fire(i, up, why); continue; }
        if (m->ncombo >= 2) {
            int p = m->combo_pos[up - 1];
            double now = now_s();
            if (p > 0 && m->combo_ms > 0 && (now - m->combo_at[up - 1]) * 1000.0 > m->combo_ms) p = 0;
            if (m->combo[p] == sw) p++;
            else p = m->combo[0] == sw ? 1 : 0;
            m->combo_at[up - 1] = now;
            if (p >= m->ncombo) { p = 0; pm_fire(i, up, "the combo"); }
            m->combo_pos[up - 1] = p;
        }
    }
}

static void pm_event(int ev, int up)
{
    for (int i = 0; i < PM.n && PM.run < 0; i++)
        if (PM.m[i].start_on & ev)
            pm_fire(i, up, ev == PM_EV_BALL ? "ball_start" : ev == PM_EV_FIRST ? "first_ball" : "valid_playfield");
}

/* every FreeWPC task's sleep: the game between two of its tasks */
static void pm_tick(void)
{
    static int busy;
    if (!PM.on || role != 1 || busy) return;
    busy = 1;
    int g = *PM.in_game, t = *PM.in_tilt, bo = *PM.in_bonus, up = *PM.player_up, bu = *PM.ball_up, pf = *PM.valid_playfield;
    if (g && !PM.last_in_game)                                     /* a new game: every count starts again */
        for (int i = 0; i < PM.n; i++) {
            pm_mode_t *m = &PM.m[i];
            memset(m->count, 0, sizeof m->count); memset(m->done_game, 0, sizeof m->done_game);
            memset(m->done_ball, 0, sizeof m->done_ball); memset(m->score_seen, 0, sizeof m->score_seen);
            memset(m->combo_pos, 0, sizeof m->combo_pos);
        }
    if (PM.run >= 0) {
        if (!g) pm_end(3, "the game is over");
        else if (t && !PM.last_tilt) pm_end(3, "a tilt");
        else if (bo && !PM.last_bonus) pm_end(3, "the ball ended");
        else if (up != PM.last_up || bu != PM.last_ball) pm_end(3, "the next ball");
    }
    int new_ball = g && up >= 1 && up <= 4 && (up != PM.last_up || bu != PM.last_ball || !PM.last_in_game);
    if (new_ball)
        for (int i = 0; i < PM.n; i++) {
            pm_mode_t *m = &PM.m[i];
            m->done_ball[up - 1] = 0;
            m->combo_pos[up - 1] = 0;
            if (m->reset_ball) m->count[up - 1] = 0;
        }
    int live = g && !t && !bo && up >= 1 && up <= 4;
    if (live && new_ball) { pm_event(PM_EV_BALL, up); if (bu == 1) pm_event(PM_EV_FIRST, up); }
    if (live && pf && !PM.last_pf) pm_event(PM_EV_PLAYFIELD, up);
    while (pm_qt != pm_qh) {
        int sw = pm_q[pm_qt & 511];
        pm_qt++;
        if (live) pm_switch(sw, up);
    }
    if (live && PM.run < 0)
        for (int i = 0; i < PM.n && PM.run < 0; i++) {
            pm_mode_t *m = &PM.m[i];
            if (m->start_score > 0 && !m->score_seen[up - 1] && pm_player_score(up) >= m->start_score) {
                m->score_seen[up - 1] = 1;
                pm_fire(i, up, "start_score");
            }
        }
    if (PM.run >= 0) {
        pm_mode_t *m = &PM.m[PM.run];
        double now = now_s();
        if (m->seconds > 0 && now >= PM.t_end) pm_end(2, "time");
        else if (PM.sh && PM.sh->secs != (m->seconds > 0 ? (int)(PM.t_end - now + 0.999) : -1)) pm_panel();
    } else if (PM.sh && PM.sh->on == 2 && now_s() >= PM.shown_until) { PM.sh->on = 0; PM.sh->seq++; }
    PM.last_in_game = g; PM.last_tilt = t; PM.last_bonus = bo; PM.last_up = up; PM.last_ball = bu; PM.last_pf = pf;
    busy = 0;
}

/* ------------------------------------------------------------------------------------------- vidprog: the panel */
typedef struct { uint8_t r, g, b, a; } pm_color_t;
typedef struct { uint32_t flags; void *format; int w, h; } pm_surface_t;     /* SDL_Surface's first members */
static struct {
    int (*WasInit)(void);
    int (*Init)(void);
    void *(*OpenFont)(const char *, int);
    pm_surface_t *(*Render)(void *, const char *, pm_color_t);
    SDL_Texture *(*FromSurface)(SDL_Renderer *, pm_surface_t *);
    void (*FreeSurface)(pm_surface_t *);
    int (*SetDrawColor)(SDL_Renderer *, uint8_t, uint8_t, uint8_t, uint8_t);
    int (*SetDrawBlend)(SDL_Renderer *, int);
    int (*FillRect)(SDL_Renderer *, const rect_t *);
    int (*GetDrawColor)(SDL_Renderer *, uint8_t *, uint8_t *, uint8_t *, uint8_t *);
    int (*GetDrawBlend)(SDL_Renderer *, int *);
} pt;
static int pt_ok, pt_h;
static void *pt_font[3];

static int pm_text_bind(void)
{
#define T(f, n) if (!(*(void **)&pt.f = dlsym(RTLD_DEFAULT, n))) { say("modes: no panel (no %s)", n); return -1; }
    T(WasInit, "TTF_WasInit") T(Init, "TTF_Init") T(OpenFont, "TTF_OpenFont") T(Render, "TTF_RenderUTF8_Blended")
    T(FromSurface, "SDL_CreateTextureFromSurface") T(FreeSurface, "SDL_FreeSurface")
    T(SetDrawColor, "SDL_SetRenderDrawColor") T(SetDrawBlend, "SDL_SetRenderDrawBlendMode")
    T(FillRect, "SDL_RenderFillRect") T(GetDrawColor, "SDL_GetRenderDrawColor") T(GetDrawBlend, "SDL_GetRenderDrawBlendMode")
#undef T
    if (!pt.WasInit() && pt.Init() != 0) { say("modes: no panel (TTF_Init failed)"); return -1; }
    return 1;
}

/* the font file, looked for where the games keep theirs (vidprog runs in the game's folder: Queen's are in
   media/fonts, others' in fonts): the cfg's by name, else a bold one the games share, else the first by name */
static const char *const PM_FONT_DIRS[] = {"", "media/fonts/", "fonts/", "media/"};
static const char *const PM_FONT_PICKS[] = {"AvenirBlack.ttf", "Cinzel-Bold.ttf", "cabinsb.ttf"};

static int pm_font_at(char *path, size_t n, const char *name)
{
    for (size_t d = 0; d < sizeof PM_FONT_DIRS / sizeof *PM_FONT_DIRS; d++) {
        snprintf(path, n, "%s%s", PM_FONT_DIRS[d], name);
        if (access(path, R_OK) == 0) return 1;
    }
    path[0] = 0;
    return 0;
}

static void pm_fonts(int H)
{
    char path[300] = "";
    int got = PM.font[0] && pm_font_at(path, sizeof path, PM.font);
    for (size_t i = 0; !got && i < sizeof PM_FONT_PICKS / sizeof *PM_FONT_PICKS; i++)
        got = pm_font_at(path, sizeof path, PM_FONT_PICKS[i]);
    for (size_t d = 1; !got && d < sizeof PM_FONT_DIRS / sizeof *PM_FONT_DIRS; d++) {
        DIR *dd = opendir(PM_FONT_DIRS[d]);
        struct dirent *e;
        char best[256] = "";
        while (dd && (e = readdir(dd))) {
            size_t l = strlen(e->d_name);
            if (l > 4 && l < sizeof best && !strcasecmp(e->d_name + l - 4, ".ttf") && (!best[0] || strcmp(e->d_name, best) < 0))
                snprintf(best, sizeof best, "%s", e->d_name);
        }
        if (dd) closedir(dd);
        if (best[0]) { snprintf(path, sizeof path, "%s%s", PM_FONT_DIRS[d], best); got = 1; }
    }
    int sz[3] = {H / 14, H / 9, H / 18};
    for (int i = 0; i < 3; i++) pt_font[i] = path[0] ? pt.OpenFont(path, sz[i] > 8 ? sz[i] : 8) : NULL;
    pt_h = H;
    say("modes: the panel's font %s (%d px high screen)%s", path[0] ? path : "-", H, pt_font[0] ? "" : ": none opened, no panel");
}

static pm_color_t pm_col(uint32_t c, uint32_t dflt)
{
    if (!c) c = dflt;
    pm_color_t k = {(uint8_t)(c >> 24), (uint8_t)(c >> 16), (uint8_t)(c >> 8), (uint8_t)c};
    return k;
}

static void pm_line(SDL_Renderer *r, void *font, const char *s, pm_color_t c, int cx, int y, int *h_out)
{
    *h_out = 0;
    if (!font || !*s) return;
    pm_surface_t *su = pt.Render(font, s, c);
    if (!su) return;
    SDL_Texture *t = pt.FromSurface(r, su);
    rect_t d = {cx - su->w / 2, y, su->w, su->h};
    *h_out = su->h;
    pt.FreeSurface(su);
    if (!t) return;
    sdl.RenderCopy(r, t, NULL, &d);
    sdl.DestroyTexture(t);
}

static void pm_commas(char *out, size_t cap, long v)
{
    char b[32];
    snprintf(b, sizeof b, "%ld", v);
    int n = (int)strlen(b), k = 0;
    for (int i = 0; i < n && k < (int)cap - 2; i++) {
        out[k++] = b[i];
        if ((n - i - 1) % 3 == 0 && i < n - 1) out[k++] = ',';
    }
    out[k] = 0;
}

static void pm_draw(SDL_Renderer *r)
{
    if (!PM.sh || !PM.sh->on || PM.sh->panel == 3) return;
    if (!pt_ok) pt_ok = pm_text_bind();
    if (pt_ok < 0) return;
    int W = 0, H = 0;
    SDL_Texture *tg = sdl.GetRenderTarget(r);
    if (tg) sdl.QueryTexture(tg, NULL, NULL, &W, &H);
    else sdl.GetRendererOutputSize(r, &W, &H);
    if (W <= 0 || H <= 0) return;
    if (pt_h != H) pm_fonts(H);
    if (!pt_font[0]) return;
    char title[64], value[48], timer[24] = "";
    snprintf(title, sizeof title, "%s", PM.sh->title);
    pm_commas(value, sizeof value, (long)PM.sh->value);
    if (PM.sh->on == 2)
        snprintf(timer, sizeof timer, "%s", PM.sh->result == 1 ? "COMPLETE" : "OVER");
    else if (PM.sh->secs >= 0)
        snprintf(timer, sizeof timer, "%d", (int)PM.sh->secs);
    int bh = H * 30 / 100, bw = W * 60 / 100;
    int by = PM.sh->panel == 2 ? H / 20 : PM.sh->panel == 1 ? H - bh - H / 20 : (H - bh) / 2;
    rect_t box = {(W - bw) / 2, by, bw, bh}, vp, clip;
    float sx = 1, sy = 1;
    int clipped = sdl.RenderIsClipEnabled ? sdl.RenderIsClipEnabled(r) : 0, blend = 0;
    uint8_t c0, c1, c2, c3;
    sdl.RenderGetViewport(r, &vp);
    sdl.RenderGetClipRect(r, &clip);
    sdl.RenderGetScale(r, &sx, &sy);
    pt.GetDrawColor(r, &c0, &c1, &c2, &c3);
    pt.GetDrawBlend(r, &blend);
    sdl.RenderSetScale(r, 1.0f, 1.0f);
    sdl.RenderSetViewport(r, NULL);
    sdl.RenderSetClipRect(r, NULL);
    pm_color_t bc = pm_col(PM.sh->col[3], 0x000000c0u);
    pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
    pt.SetDrawColor(r, bc.r, bc.g, bc.b, bc.a);
    pt.FillRect(r, &box);
    int y = by + bh / 12, h = 0;
    pm_line(r, pt_font[0], title, pm_col(PM.sh->col[0], 0xffd040ffu), W / 2, y, &h);
    y += h;
    pm_line(r, pt_font[1], value, pm_col(PM.sh->col[1], 0xffffffffu), W / 2, y, &h);
    y += h;
    pm_line(r, pt_font[2], timer, pm_col(PM.sh->col[2], 0x80e0ffffu), W / 2, y, &h);
    pt.SetDrawColor(r, c0, c1, c2, c3);
    pt.SetDrawBlend(r, blend);
    sdl.RenderSetScale(r, sx, sy);
    sdl.RenderSetViewport(r, &vp);
    sdl.RenderSetClipRect(r, clipped ? &clip : NULL);
}

static int pm_io(void)
{
    return PM.on && !PM.fast;
}
