/* pbcode.h - PAD-2495: a mode's own code in C on Pinball Brothers' games (pbmodes.h includes it after pbblocks.h).
 *
 * The cfg's "bcode <name>" loads <name>.so (tools/pb_modes/sdk/pad_mode.h: what it may have and call). The mode carries an
 * empty blocks program: each call runs the blocks' own statement of the same meaning (pb_stmt), so a code mode does what
 * a block mode does, and what it took is given back the same way. padcode.names beside the cfg has the title's names.
 *
 * The code runs in the game's own process. A call that crashes is left where it was (siglongjmp) and said in the log;
 * the fifth, or one that does not return in PC_STALL_S, switches that mode's code off until the next power-up. The mode
 * goes on by its form. */
#include <dlfcn.h>
#include <setjmp.h>
#include <signal.h>
#include <stdarg.h>
#define PAD_MODE_RUNTIME
#include "../pb_modes/sdk/pad_mode.h"

#define PC_STALL_S 2.0
#define PC_MAX_FAULTS 5
#define PC_TICK_S 0.1

typedef struct pc_code {
    char file[48];
    void *so;
    int off, faults, nplace, place[PM_GM];
    double next;
    void (*start)(const pad_mode *), (*scored)(const pad_mode *, const char *), (*tick)(const pad_mode *);
    int (*shot)(const pad_mode *, const char *);
    void (*end)(const pad_mode *, const char *), (*idle)(const pad_mode *, const char *), (*always)(const pad_mode *);
    void (*ball)(const pad_mode *, const char *), (*game_mode)(const pad_mode *, const char *, int);
    void (*on_place)(const pad_mode *, const char *);
} pc_t;

/* one call into a mode's code; a call of ours in it may start another mode's (prev) */
typedef struct pc_frame {
    struct pc_frame *prev;
    sigjmp_buf jb;
    int i;
    volatile int in_api;                                           /* one of our own calls is running: not left half done */
    double t0;
    pthread_t th;
} pc_frame;
static pc_frame *volatile pc_top;
static volatile int pc_late;
static int pc_any;

/* ------------------------------------------------------------------------------------------ the title's names */
typedef struct { char kind; int id; char *name, *key; } pc_name_t;
static struct { pc_name_t *n; int count, cap, read; } PN;

static void pc_key(char *out, size_t cap, const char *s)
{
    size_t k = 0;
    for (; *s && k + 1 < cap; s++) out[k++] = *s == ' ' ? '_' : (char)tolower((unsigned char)*s);
    out[k] = 0;
}

/* "<kind> <id> <name>": s switch, l lamp, c coil, g sound, h light show, m one of the game's modes (its id t:<hex>) */
static void pc_names(void)
{
    if (PN.read) return;
    PN.read = 1;
    char p[PM_PATH + 700], line[256], ref[64], name[160], key[160];
    snprintf(p, sizeof p, "%s/padcode.names", PM.dir);
    FILE *f = fopen(p, "r");
    if (!f) { say("modes: no %s: a mode's code knows no names", p); return; }
    while (fgets(line, sizeof line, f)) {
        char kind;
        if (sscanf(line, "%c %63s %159[^\r\n]", &kind, ref, name) != 3) continue;
        if (PN.count == PN.cap) {
            pc_name_t *more = realloc(PN.n, sizeof *PN.n * (size_t)(PN.cap ? PN.cap * 2 : 512));
            if (!more) break;
            PN.n = more; PN.cap = PN.cap ? PN.cap * 2 : 512;
        }
        pc_key(key, sizeof key, name);
        PN.n[PN.count++] = (pc_name_t){kind, kind == 'm' ? pb_gm_ref(ref) : atoi(ref), strdup(name), strdup(key)};
    }
    fclose(f);
}

static int pc_id(char kind, const char *name)
{
    char key[160];
    pc_key(key, sizeof key, name ? name : "");
    for (int k = 0; k < PN.count; k++) if (PN.n[k].kind == kind && !strcmp(PN.n[k].key, key)) return PN.n[k].id;
    return -1;
}

static const char *pc_name(char kind, int id)
{
    for (int k = 0; k < PN.count; k++) if (PN.n[k].kind == kind && PN.n[k].id == id) return PN.n[k].name;
    return "";
}

/* ------------------------------------------------------------------------------------------ the calls */
/* a call of ours: the mode it is for (i, b), and its strings' room given back after (PC_OUT) */
#define PC_IN(none) \
    pc_frame *fr = pc_top; \
    if (!fr) return none; \
    int i = fr->i; \
    pm_mode_t *m = &PM.m[i]; \
    pb_t *b = m->b; \
    int str0 = b->nstr; \
    (void)m; \
    fr->in_api++;
#define PC_OUT pc_out(fr, b, str0)

static void pc_out(pc_frame *fr, pb_t *b, int str0)
{
    b->nstr = str0;
    if (--fr->in_api == 0 && pc_late) { pc_late = 0; siglongjmp(fr->jb, SIGALRM); }
}

/* the blocks' statement of these numbers */
static void pc_do(int i, int n, const long long *w)
{
    pb_t *b = PM.m[i].b;
    int at = b->ncode;
    if (at + n > PB_CODE) return;
    for (int k = 0; k < n; k++) b->code[at + k] = w[k];
    b->ncode = at + n;
    pb_x x = {i, b, at, at + n, 0};
    pb_stmt(&x, 1);
    b->ncode = at;
}
#define PC_DO(...) pc_do(i, (int)(sizeof((long long[]){__VA_ARGS__}) / sizeof(long long)), (long long[]){__VA_ARGS__})

static long long pc_val(int i, long long w, long long a)
{
    pb_t *b = PM.m[i].b;
    int at = b->ncode;
    if (at + 2 > PB_CODE) return 0;
    b->code[at] = w; b->code[at + 1] = a;
    b->ncode = at + 2;
    pb_x x = {i, b, at, at + 2, 0};
    long long v = pb_val(&x);
    b->ncode = at;
    return v;
}

static int pc_cond(int i, long long w, long long a)
{
    pb_t *b = PM.m[i].b;
    int at = b->ncode;
    if (at + 2 > PB_CODE) return 0;
    b->code[at] = w; b->code[at + 1] = a;
    b->ncode = at + 2;
    pb_x x = {i, b, at, at + 2, 0};
    int v = pb_cond(&x);
    b->ncode = at;
    return v;
}

static long long pc_str(pb_t *b, const char *s)
{
    int at = b->nstr;
    for (s = s ? s : ""; *s && b->nstr < PB_STRS - 1; s++) b->str[b->nstr++] = *s;
    if (b->nstr >= PB_STRS) return -1;
    b->str[b->nstr++] = 0;
    return at;
}

/* a name the title does not have: said, once a name */
static int pc_need(int i, char kind, const char *what, const char *name)
{
    static char said[32][64];
    static int nsaid;
    int id = pc_id(kind, name);
    if (id >= 0) return id;
    char s[64];
    snprintf(s, sizeof s, "%s", name ? name : "");
    for (int k = 0; k < nsaid; k++) if (!strcmp(said[k], s)) return -1;
    if (nsaid < 32) snprintf(said[nsaid++], sizeof said[0], "%s", s);
    say("modes: %s: %s.c: no %s %s on this game", PM.m[i].title, PM.m[i].b->pc->file, what, s);
    return -1;
}

static int pc_file(int i, const char *name)
{
    pb_t *b = PM.m[i].b;
    for (int k = 0; k < b->nfiles; k++)
        if (!strncmp(b->file[k], "modes_", 6) && !strcmp(b->file[k] + 6, name ? name : "")) return k;
    say("modes: %s: %s.c: no file %.60s beside the mode", PM.m[i].title, b->pc->file, name ? name : "");
    return -1;
}

static int pc_blink(int flashes)
{
    return flashes <= 0 ? 1 : flashes == 1 ? 2 : flashes == 2 ? 3 : flashes <= 5 ? 4 : 5;
}

static double pc_t0;
static void api_score(long long n) { PC_IN(); PC_DO(PBW_SCORE, PBW_N, n); PC_OUT; }
static long long api_total(void) { PC_IN(0); long long v = m->total; PC_OUT; return v; }
static int api_hits(const char *sw)
{
    PC_IN(0);
    int id = sw ? pc_need(i, 's', "switch", sw) : 0, v = !sw ? m->hits : id >= 0 && id < 256 ? b->hits[id] : 0;
    PC_OUT;
    return v;
}
static int api_seconds_left(void) { PC_IN(0); int v = (int)pc_val(i, PBW_SL, 0); PC_OUT; return v; }
static void api_set_seconds(int s) { PC_IN(); PC_DO(PBW_SETT, PBW_N, s > 1 ? s : 1); PC_OUT; }
static void api_add_seconds(int s)
{
    PC_IN();
    if (s < 0) { int left = (int)pc_val(i, PBW_SL, 0); if (s < 1 - left) s = 1 - left; if (s > 0) s = 0; }
    if (s) PC_DO(PBW_ADDT, PBW_N, s);
    PC_OUT;
}
static double api_now(void) { return now_s() - pc_t0; }
static long long api_ms(void) { return (long long)(api_now() * 1000.0); }
static long long api_div(long long a, long long b) { return !b ? 0 : b == -1 ? (long long)(0ull - (unsigned long long)a) : a / b; }
static long long api_mod(long long a, long long b) { return !b || b == -1 ? 0 : a % b; }
static void api_start(void) { PC_IN(); PC_DO(PBW_STARTM); PC_OUT; }
static void api_end(void) { PC_IN(); PC_DO(PBW_ENDM); PC_OUT; }
static int api_running(void) { PC_IN(0); int v = m->on; PC_OUT; return v; }
static int api_can_start(void) { PC_IN(0); int v = !m->on && PB.live && pc_cond(i, PBW_CAN, 0); PC_OUT; return v; }
static void api_start_mode(const char *n) { PC_IN(); PC_DO(PBW_STARTN, pc_str(b, n)); PC_OUT; }
static void api_end_mode(const char *n) { PC_IN(); PC_DO(PBW_ENDN, pc_str(b, n)); PC_OUT; }
static void api_place_pass(void) { PC_IN(); PC_DO(PBW_PASS); PC_OUT; }
static int api_setting(const char *key) { PC_IN(0); int v = (int)ms_value(m, b->str + pc_str(b, key)); PC_OUT; return v; }
static void api_title(const char *t) { PC_IN(); PC_DO(PBW_TITLE, pc_str(b, t), 0, PBW_N, 0); PC_OUT; }
static void api_words(const char *t, int rgb) { PC_IN(); PC_DO(PBW_WORDS, pc_str(b, t), 0, PBW_N, 0, rgb & 0xffffff); PC_OUT; }
static void api_hud(const char *t) { PC_IN(); PC_DO(PBW_HUD, pc_str(b, t), 0, PBW_N, 0); PC_OUT; }
static void api_award(const char *t, const char *sub, int ms)
{
    PC_IN();
    long long a = pc_str(b, t), s = pc_str(b, sub);
    PC_DO(PBW_AWARD, a, 0, PBW_N, 0, s, ms > 0 ? ms : 2000);
    PC_OUT;
}
static void api_progress(long long v) { PC_IN(); PC_DO(PBW_PROG, PBW_N, v); PC_OUT; }
static const char *api_text(const char *fmt, ...)
{
    static char ring[8][256];
    static int at;
    char *t = ring[at = (at + 1) % 8];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(t, sizeof ring[0], fmt, ap);
    va_end(ap);
    return t;
}
static void api_sound(const char *n) { PC_IN(); int s = pc_need(i, 'g', "sound", n); if (s >= 0) PC_DO(PBW_GSND, s); PC_OUT; }
static void api_file_sound(const char *n) { PC_IN(); int f = pc_file(i, n); if (f >= 0) PC_DO(PBW_SND, f); PC_OUT; }
static void api_music(const char *n)
{
    PC_IN();
    int f = n && *n ? pc_file(i, n) : -1;
    if (f >= 0 || !n || !*n) PC_DO(PBW_MUSIC, f);
    PC_OUT;
}
static void api_game_sounds(int on) { PC_IN(); PC_DO(PBW_HEAR, on != 0); PC_OUT; }
static void api_music_duck(int keep) { PC_IN(); PC_DO(PBW_DUCK, keep < 0 ? 0 : keep > 100 ? 100 : keep); PC_OUT; }
static int api_lamp(const char *n, int rgb, int flashes)
{
    PC_IN(0);
    int l = pc_need(i, 'l', "lamp", n);
    if (l >= 0) PC_DO(PBW_LAMP, l, fx_4bit((uint32_t)rgb & 0xffffff), pc_blink(flashes));
    PC_OUT;
    return l >= 0;
}
static void api_lamp_fade(const char *n, int rgb, int ms)
{
    PC_IN();
    int l = pc_need(i, 'l', "lamp", n);
    if (l >= 0) PC_DO(PBW_FADE, l, fx_4bit((uint32_t)rgb & 0xffffff), ms);
    PC_OUT;
}
static void api_lamp_off(const char *n) { PC_IN(); int l = pc_need(i, 'l', "lamp", n); if (l >= 0) PC_DO(PBW_LAMPOFF, l); PC_OUT; }
static void api_lights(int show, const char *const *names, const char *effect, int rgb, int rgb2, int ms, int size)
{
    static const char *const fx[] = {"dark", "fill", "chase", "wave", "rise", "drain", "breathe"};
    PC_IN();
    long long w[8 + PB_SLAMPS];
    int n = 0, e = -1;
    for (; names && names[n] && n < PB_SLAMPS; n++) {
        int l = pc_need(i, 'l', "lamp", names[n]);
        w[8 + n] = l;
    }
    int k = 0;
    for (int j = 0; j < n; j++) if (w[8 + j] >= 0) w[8 + k++] = w[8 + j];
    for (int j = 0; j < 7; j++) if (!strcmp(fx[j], effect ? effect : "chase")) e = j;
    if (!k) PC_DO(PBW_SHOWOFF, show);
    else if (e < 0) say("modes: %s: %s.c: lights: no effect %.20s (dark, fill, chase, wave, rise, drain, breathe)", m->title,
                        b->pc->file, effect);
    else {
        w[0] = PBW_SHOW; w[1] = show; w[2] = e; w[3] = fx_4bit((uint32_t)rgb & 0xffffff);
        w[4] = fx_4bit((uint32_t)rgb2 & 0xffffff); w[5] = ms; w[6] = size; w[7] = k;
        pc_do(i, 8 + k, w);
    }
    PC_OUT;
}
static void api_game_show(const char *n) { PC_IN(); int s = pc_need(i, 'h', "light show", n); if (s >= 0) PC_DO(PBW_GSHOW, s); PC_OUT; }
static void api_coil(const char *n, int ms) { PC_IN(); int c = pc_need(i, 'c', "coil", n); if (c >= 0) PC_DO(PBW_COIL, c, ms); PC_OUT; }
static void api_multiball(int balls, int save) { PC_IN(); PC_DO(PBW_MB, balls, save); PC_OUT; }
static void api_ball_save(int s) { PC_IN(); PC_DO(PBW_SAVE, s); PC_OUT; }
static void api_hold_ball(int on) { PC_IN(); PC_DO(PBW_HOLD, on != 0); PC_OUT; }
static void api_flippers(int on) { PC_IN(); PC_DO(PBW_FLIP, on != 0); PC_OUT; }
static int api_balls(void) { PC_IN(0); int v = PM.live_balls ? *PM.live_balls : 1; PC_OUT; return v; }
static int api_player(void) { PC_IN(0); int v = pb_up(); PC_OUT; return v; }
static int api_played(const char *n) { PC_IN(0); int g = pc_need(i, 'm', "mode", n), v = g >= 0 && pc_cond(i, PBW_PL, g); PC_OUT; return v; }
static long long api_saved_get(const char *key, int player, long long none)
{
    PC_IN(none);
    long long v = ps_get(b->str + pc_str(b, key), player, none);
    PC_OUT;
    return v;
}
static void api_saved_put(const char *key, long long value, int player)
{
    PC_IN();
    ps_put(b->str + pc_str(b, key), player, value, (long)(now_s() * 1000.0));
    PC_OUT;
}
static void api_log(const char *t) { PC_IN(); PC_DO(PBW_LOG, pc_str(b, t)); PC_OUT; }

static const pad_mode pc_api = {
    .score = api_score, .total = api_total, .hits = api_hits, .seconds_left = api_seconds_left, .set_seconds = api_set_seconds,
    .add_seconds = api_add_seconds, .ms = api_ms, .now = api_now, .div = api_div, .mod = api_mod, .start = api_start,
    .end = api_end, .running = api_running, .can_start = api_can_start, .start_mode = api_start_mode, .end_mode = api_end_mode,
    .place_pass = api_place_pass, .setting = api_setting, .title = api_title, .words = api_words, .hud = api_hud,
    .award = api_award, .progress = api_progress, .text = api_text, .sound = api_sound, .file_sound = api_file_sound,
    .music = api_music, .game_sounds = api_game_sounds, .music_duck = api_music_duck, .lamp = api_lamp,
    .lamp_fade = api_lamp_fade, .lamp_off = api_lamp_off, .lights = api_lights, .game_show = api_game_show, .coil = api_coil,
    .multiball = api_multiball, .ball_save = api_ball_save, .hold_ball = api_hold_ball, .flippers = api_flippers,
    .balls = api_balls, .player = api_player, .played = api_played, .saved_get = api_saved_get, .saved_put = api_saved_put,
    .log = api_log};

/* ------------------------------------------------------------------------------------------ the guard */
static const int pc_sigs[] = {SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT};
#define PC_NSIGS (int)(sizeof pc_sigs / sizeof *pc_sigs)
static struct sigaction pc_old[PC_NSIGS];
static volatile int pc_chaining;

static void pc_on_crash(int sig, siginfo_t *si, void *uc)
{
    pc_frame *fr = pc_top;
    if (fr && pthread_equal(fr->th, pthread_self())) siglongjmp(fr->jb, sig);
    for (int k = 0; k < PC_NSIGS && !pc_chaining; k++)              /* another thread's: the crash report's, or the game's */
        if (pc_sigs[k] == sig && (pc_old[k].sa_flags & SA_SIGINFO) && pc_old[k].sa_sigaction) {
            pc_chaining = 1;
            pc_old[k].sa_sigaction(sig, si, uc);
            pc_chaining = 0;
            return;
        }
    signal(sig, SIG_DFL);
    raise(sig);
}

static int pc_wake;                                                /* the signal that takes a stalled call out */
static void pc_on_stall(int sig)
{
    (void)sig;
    pc_frame *fr = pc_top;
    if (!fr || !pthread_equal(fr->th, pthread_self()) || now_s() - fr->t0 < PC_STALL_S) return;
    if (fr->in_api) { pc_late = 1; return; }
    siglongjmp(fr->jb, SIGALRM);
}

static void *pc_watch(void *u)
{
    (void)u;
    for (;;) {
        struct timespec ts = {0, 200000000};
        nanosleep(&ts, NULL);
        pc_frame *fr = pc_top;
        if (!fr) continue;
        pthread_t th = fr->th;                                     /* on the game's stack: checked again in the handler */
        double t0 = fr->t0;
        if (pc_top == fr && now_s() - t0 >= PC_STALL_S) pthread_kill(th, pc_wake);
    }
    return NULL;
}

static void pc_enter(pc_frame *fr, int i)
{
    static __thread char *alt;                                     /* a runaway recursion leaves no stack to handle it on */
    stack_t st;
    if (!alt && sigaltstack(NULL, &st) == 0 && (st.ss_flags & SS_DISABLE) && (alt = malloc(65536))) {
        st = (stack_t){.ss_sp = alt, .ss_size = 65536};
        sigaltstack(&st, NULL);
    }
    fr->prev = pc_top;
    fr->i = i;
    fr->in_api = 0;
    fr->th = pthread_self();
    fr->t0 = now_s();
    if (fr->prev) return;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = pc_on_crash;
    sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
    for (int k = 0; k < PC_NSIGS; k++) sigaction(pc_sigs[k], &sa, &pc_old[k]);
    pc_late = 0;
}

static void pc_leave(pc_frame *fr)
{
    pc_top = fr->prev;
    if (!fr->prev) for (int k = 0; k < PC_NSIGS; k++) sigaction(pc_sigs[k], &pc_old[k], NULL);
}

static void pc_bad(int i, const char *fn, int sig)
{
    pm_mode_t *m = &PM.m[i];
    pc_t *c = m->b->pc;
    if (sig != SIGALRM) {
        c->faults++;
        say("modes: %s: %s.c: %s() failed: %s", m->title, c->file, fn,
            sig == SIGFPE ? "it divided by 0" : sig == SIGSEGV || sig == SIGBUS ? "it used memory that is not its own"
            : sig == SIGABRT ? "it stopped itself" : "it ran something that is not code");
        if (c->faults < PC_MAX_FAULTS) return;
    }
    c->off = 1;
    if (sig == SIGALRM)
        say("modes: %s: its code %s.c is switched off until the next power-up: %s() did not return after 2 s. The mode goes on "
            "by its form", m->title, c->file, fn);
    else
        say("modes: %s: its code %s.c is switched off until the next power-up: it failed %d times. The mode goes on by its form",
            m->title, c->file, c->faults);
}

/* run CALL, a call into mode i's code, guarded */
#define PC_CALL(i_, fn_, CALL) do { \
    int pi_ = (i_); \
    pb_t *pb_ = PM.m[pi_].b; \
    int code_ = pb_->ncode, str_ = pb_->nstr; \
    pc_frame fr_; \
    pc_enter(&fr_, pi_); \
    int sig_ = sigsetjmp(fr_.jb, 1); \
    if (!sig_) { pc_top = &fr_; CALL; } \
    pc_leave(&fr_); \
    if (sig_) { pb_->ncode = code_; pb_->nstr = str_; pc_bad(pi_, fn_, sig_); } \
} while (0)

static pc_t *pc_of(int i)
{
    pc_t *c = PM.m[i].b ? PM.m[i].b->pc : NULL;
    return c && c->so && !c->off ? c : NULL;
}

/* ------------------------------------------------------------------------------------------ the game's moments */
static void pc_ball(int i, const char *what)
{
    pc_t *c = pc_of(i);
    if (c && c->ball) PC_CALL(i, "ball", c->ball(&pc_api, what));
}

/* where the blocks run their When scripts (pb_hat) */
static void pc_hat(int i, int hat)
{
    pc_t *c = pc_of(i);
    if (!c) return;
    if (hat == PBW_START && c->start) { c->next = 0; PC_CALL(i, "start", c->start(&pc_api)); }
    else if (hat == PBW_END && c->end) PC_CALL(i, "end", c->end(&pc_api, PB.end_why ? PB.end_why : ""));
    else if (hat == PBW_ANYSHOT && c->scored) PC_CALL(i, "scored", c->scored(&pc_api, pc_name('s', PB.sw)));
    else if (hat == PBW_BALLEND) pc_ball(i, "end");
    else if (hat == PBW_DRAIN) pc_ball(i, "drain");
}

/* a switch while the mode runs, before its form scores it: 1 its code took it */
static int pc_shot(int i, int sw)
{
    pc_t *c = PM.m[i].b ? PM.m[i].b->pc : NULL;
    volatile int took = 0;
    if (c && sw >= 0 && sw < 256) PM.m[i].b->hits[sw]++;
    if (pc_of(i) && c->shot) PC_CALL(i, "shot", took = c->shot(&pc_api, pc_name('s', sw)));
    return took != 0;
}

static void pc_idle(int i, int sw)
{
    pc_t *c = pc_of(i);
    if (c && c->idle) PC_CALL(i, "idle", c->idle(&pc_api, pc_name('s', sw)));
}

static void pc_tick(int i, double now, int live)
{
    pc_t *c = pc_of(i);
    if (!c || now < c->next) return;
    c->next = c->next + PC_TICK_S > now ? c->next + PC_TICK_S : now + PC_TICK_S;
    if (live && c->always) PC_CALL(i, "always", c->always(&pc_api));
    if (!c->off && c->tick && PM.m[i].on && !PM.m[i].carried) PC_CALL(i, "tick", c->tick(&pc_api));
}

static void pc_game_mode(int i, int g, int on)
{
    pc_t *c = pc_of(i);
    const char *n = c && c->game_mode ? pc_name('m', g) : "";
    if (*n) PC_CALL(i, "game_mode", c->game_mode(&pc_api, n, on));
}

/* the game starts its own mode g: 1 this mode is in its place */
static int pc_place(int i, int g)
{
    pc_t *c = pc_of(i);
    for (int k = 0; c && k < c->nplace; k++)
        if (c->place[k] == g) {
            if (c->on_place) PC_CALL(i, "place", c->on_place(&pc_api, pc_name('m', g)));
            else PC_CALL(i, "place", api_start());
            return 1;
        }
    return 0;
}

/* the cfg's "bcode <name>" */
static void pc_open(pm_mode_t *m, pb_t *b, const char *name)
{
    if (b->pc || !(b->pc = calloc(1, sizeof(pc_t)))) return;
    pc_t *c = b->pc;
    char p[PM_PATH + 700];
    snprintf(c->file, sizeof c->file, "%s", name);
    pc_names();
    snprintf(p, sizeof p, "%s/%s.so", PM.dir, c->file);
    c->so = dlopen(p, RTLD_NOW | RTLD_LOCAL);
    if (!c->so) { say("modes: %s: its code cannot be loaded: %s", m->slug, dlerror()); return; }
#define PC_SYM(field, sym) *(void **)&c->field = dlsym(c->so, sym)
    PC_SYM(start, "start"); PC_SYM(shot, "shot"); PC_SYM(scored, "scored"); PC_SYM(tick, "tick"); PC_SYM(end, "end");
    PC_SYM(idle, "idle"); PC_SYM(always, "always"); PC_SYM(ball, "ball"); PC_SYM(game_mode, "game_mode");
    PC_SYM(on_place, "place");
    const char *const *of = dlsym(c->so, "place_of");
    for (; of && *of && c->nplace < PM_GM; of++) {
        int g = pc_id('m', *of);
        if (g < 0) { say("modes: %s: %s.c: place_of: no mode %s on this game", m->slug, c->file, *of); continue; }
        PM.gm[g].claimed = 1;
        c->place[c->nplace++] = g;
    }
    say("modes: %s: its code %s.c is loaded", m->slug, c->file);
    if (pc_any) return;
    pc_any = 1;
    pc_t0 = now_s();
    pc_wake = SIGRTMIN + 11;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = pc_on_stall;
    sa.sa_flags = SA_ONSTACK | SA_RESTART;
    sigaction(pc_wake, &sa, NULL);
    pthread_t th;
    if (pthread_create(&th, NULL, pc_watch, NULL) == 0) pthread_detach(th);
}
