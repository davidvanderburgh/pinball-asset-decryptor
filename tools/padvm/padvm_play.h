/* padvm_play.h - what every PAD video mode runtime for a maker with no mode runtime of its own shares (PAD-1677):
 * the files the app writes (core/video_mode/host_files.py), the log, and a play of the engine as wall time passes.
 * Each maker's runtime (padvm_fast.c: Barrels of Fun; padvm_pbio.c: Pinball Brothers) includes it once and brings
 * its own buttons, ball hold and screen. The engine and its software drawing backend are linked in (vm_engine.c +
 * vm_host.c, the same code as libpadvm).
 *
 *   $PADVM_DIR/<slug>.vmcfg    format 1: title, seed, buttons L R A, pic N file w h [nearest], pay, and each maker's
 *                              own lines (hide, hold, ends, block, start, screen)
 *   $PADVM_DIR/<slug>.vmpack   the compiled pack; <slug>.a<N>.rgba each picture sheet, premultiplied
 *   $PADVM_DIR/<slug>.start    a token not started on yet starts a play (Try it, the proofs)
 *   $PADVM_DIR/<slug>.replay   `seed N level N offset N`, with <slug>.inputs (one byte a step) and <slug>.holds (steps
 *                              to hold at, each let go by <slug>.go naming it): a recording instead of the buttons
 *   $PADVM_DIR/padvm.log       the log (and stderr); a play's last line is vmrun's END line
 */
#ifndef PADVM_PLAY_H
#define PADVM_PLAY_H

/* libpadvm, linked in (vm_host.c) */
int pvm_load(const uint8_t *pack, uint32_t len);
void pvm_start(uint32_t seed, int32_t level);
int pvm_step(uint32_t input);
int pvm_events(int32_t *out, int cap);
int pvm_cues(int32_t *out, int cap);
uint32_t pvm_step_no(void);
uint64_t pvm_hash(void);
int32_t pvm_score(void);
int32_t pvm_outcome(void);
int pvm_cover(void);
int pvm_atlas_file(int n, const char *path, int w, int h, int nearest);
int pvm_submit(int W, int H, uint32_t flags);
uint8_t *pvm_take(uint32_t *step);
double pvm_draw_ms(void);
void pvm_free(void);
void pvm_total(int32_t on, long long points, int32_t a256);

#include "vm_total.h"

#define IN_LEFT 1u
#define IN_RIGHT 2u
#define IN_ACTION 4u
#define IN_CLIP_DONE 8u
#define EV_CLIP_START 1
#define EV_CLIP_STOP 2
#define EV_PHASE_START 3
#define EV_PHASE_WON 4
#define EV_PHASE_LOST 5
#define HOOK __attribute__((visibility("default")))

/* ------------------------------------------------------------------------------------------------ the log */
static FILE *logf_;
static pthread_mutex_t log_mx = PTHREAD_MUTEX_INITIALIZER;
static const char *log_who = "";      /* a runtime in two programs says which one wrote the line */

static void (*say_also)(const char *line);      /* PAD-2376: the input trace keeps the lines too (pbtrace.h) */

static void say(const char *fmt, ...)
{
    char line[600];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    pthread_mutex_lock(&log_mx);
    fprintf(stderr, "padvm%s: %s\n", log_who, line);
    if (logf_) { fprintf(logf_, "%s\n", line); fflush(logf_); }
    pthread_mutex_unlock(&log_mx);
    if (say_also) say_also(line);
}

/* PAD-2392: the ms the game has stood still while Try it watched a mode of it (the watch file's word 14), else 0: every
 * clock of a mode stands still with the game */
static volatile uint32_t *now_frozen;

static double now_s(void)
{
    static double last;
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    double s = t.tv_sec + t.tv_nsec / 1e9;
    if (!now_frozen) return s;
    __sync_synchronize();                                         /* the clock first, then the pauses */
    s -= *now_frozen / 1000.0;
    if (s < last) return last;
    return last = s;
}

/* ------------------------------------------------------------------------------------------------ the video mode */
typedef struct { int n, w, h, nearest; char file[200]; } pic_t;
static struct {
    int ok;
    char dir[600], slug[100], title[64];
    uint32_t seed;
    int sw_left, sw_right, sw_action, hold;
    int hide[8], nhide, ends[8], nends, block[8], nblock;
    int start_ms, pay_scale, pay_floor;
    /* scoreat <call> <in_game> <player_up> <scores> <bps> <size> <fnv64 hex>: where a STRIPPED game program keeps its
     * score (plugins/pb/score_sigs.py), for that program only (its size and hash) */
    unsigned long scoreat[4];
    int scoreat_bps;
    unsigned long scoreat_size;
    unsigned long long scoreat_hash;
    int fast;                         /* proto fast: the game's boards are a FAST Neuron (Predator: pbio_fast.h) */
    int scr[4], scr_of[2];            /* the screen the play is on: x y w h of the window's W H (0: all of it) */
    pic_t pics[64];
    int npics;
    uint8_t *pack;
    uint32_t pack_len;
} C;

static void path_of(char *out, size_t cap, const char *ext)
{
    snprintf(out, cap, "%s/%s.%s", C.dir, C.slug, ext);
}

static int ints(const char *s, int *out, int cap)
{
    int n = 0;
    while (*s && n < cap) {
        char *e;
        long v = strtol(s, &e, 10);
        if (e == s) { s++; continue; }
        out[n++] = (int)v;
        s = e;
    }
    return n;
}

static int read_file(const char *p, uint8_t **out, uint32_t *len)
{
    FILE *f = fopen(p, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = n > 0 ? malloc((size_t)n) : NULL;
    if (!b || fread(b, 1, (size_t)n, f) != (size_t)n) { fclose(f); free(b); return -1; }
    fclose(f);
    *out = b;
    *len = (uint32_t)n;
    return 0;
}

static int owned(int sw)
{
    if (sw < 0) return 0;
    if (sw == C.sw_left || sw == C.sw_right || sw == C.sw_action) return 1;
    for (int i = 0; i < C.nhide; i++) if (C.hide[i] == sw) return 1;
    return 0;
}

static int is_end(int sw)
{
    for (int i = 0; i < C.nends; i++) if (C.ends[i] == sw) return 1;
    return 0;
}

/* C.slug's .vmcfg (and its pack when `pack`): every field of the last one read cleared first. 0, or -1 when it is not
 * there or not whole (C.ok then 0) */
static int read_cfg(int pack)
{
    char p[700], line[400];
    free(C.pack);
    C.pack = NULL; C.pack_len = 0; C.ok = 0;
    C.title[0] = 0; C.nhide = C.nends = C.nblock = C.npics = 0; C.fast = 0;
    memset(C.scr, 0, sizeof C.scr); memset(C.scr_of, 0, sizeof C.scr_of);
    memset(C.scoreat, 0, sizeof C.scoreat); C.scoreat_bps = 0; C.scoreat_size = 0; C.scoreat_hash = 0;
    C.seed = 1; C.sw_left = C.sw_right = C.sw_action = C.hold = -1; C.start_ms = 1000; C.pay_scale = 1; C.pay_floor = 0;
    path_of(p, sizeof p, "vmcfg");
    FILE *f = fopen(p, "r");
    if (!f) { say("%s: no %s", C.slug, p); return -1; }
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        int v[8];
        if (!strncmp(line, "title ", 6)) snprintf(C.title, sizeof C.title, "%.63s", line + 6);
        else if (!strncmp(line, "seed ", 5)) C.seed = (uint32_t)strtoul(line + 5, NULL, 10);
        else if (!strncmp(line, "buttons ", 8) && ints(line + 8, v, 3) == 3) {
            C.sw_left = v[0]; C.sw_right = v[1]; C.sw_action = v[2];
        } else if (!strncmp(line, "buttons ", 8)) {
            /* a Python game's switch names (American Pinball): its rules write the three buttons into the shared
             * play's slots 0, 1 and 2 (padvm_proc.SharedNative), which a native screen (apiav) reads */
            C.sw_left = 0; C.sw_right = 1; C.sw_action = 2;
        } else if (!strncmp(line, "hide ", 5)) C.nhide = ints(line + 5, C.hide, 8);
        else if (!strncmp(line, "ends ", 5)) C.nends = ints(line + 5, C.ends, 8);
        else if (!strncmp(line, "block ", 6)) C.nblock = ints(line + 6, C.block, 8);
        else if (!strncmp(line, "hold ", 5)) C.hold = atoi(line + 5);
        else if (!strncmp(line, "start ", 6)) C.start_ms = atoi(line + 6);
        else if (!strncmp(line, "screen ", 7) && ints(line + 7, v, 6) == 6) {
            memcpy(C.scr, v, sizeof C.scr);
            C.scr_of[0] = v[4]; C.scr_of[1] = v[5];
        }
        else if (!strncmp(line, "pay ", 4) && ints(line + 4, v, 2) == 2) { C.pay_scale = v[0]; C.pay_floor = v[1]; }
        else if (!strcmp(line, "proto fast")) C.fast = 1;
        else if (!strncmp(line, "scoreat ", 8))
            sscanf(line + 8, "%lu %lu %lu %lu %d %lu %llx", &C.scoreat[0], &C.scoreat[1], &C.scoreat[2],
                   &C.scoreat[3], &C.scoreat_bps, &C.scoreat_size, &C.scoreat_hash);
        else if (!strncmp(line, "pic ", 4) && C.npics < 64) {
            pic_t *q = &C.pics[C.npics];
            char fn[200] = "", nr[16] = "";
            if (sscanf(line + 4, "%d %199s %d %d %15s", &q->n, fn, &q->w, &q->h, nr) >= 4) {
                snprintf(q->file, sizeof q->file, "%s", fn);
                q->nearest = !strcmp(nr, "nearest");
                C.npics++;
            }
        }
    }
    fclose(f);
    if (pack) {
        path_of(p, sizeof p, "vmpack");
        if (read_file(p, &C.pack, &C.pack_len)) { C.pack = NULL; C.pack_len = 0; say("%s: no pack (%s)", C.slug, p); return -1; }
    }
    if (C.sw_left < 0 || C.sw_right < 0 || C.sw_action < 0) { say("%s: no buttons in its .vmcfg", C.slug); return -1; }
    C.ok = 1;
    return 0;
}

/* a .vmcfg a rule mode starts (PAD-2037: `by mode`): never one a game starts on its own */
static int by_mode(const char *dir, const char *name)
{
    char p[900], line[200];
    snprintf(p, sizeof p, "%s/%s", dir, name);
    FILE *f = fopen(p, "r");
    if (!f) return 0;
    int r = 0;
    while (!r && fgets(line, sizeof line, f)) r = !strncmp(line, "by mode", 7);
    fclose(f);
    return r;
}

static char C_default[100];             /* the video mode loaded at the start: the one a play goes back to */

/* the video mode in $PADVM_DIR a game starts on its own: its .vmcfg not `by mode` (the first by name), else the first
 * of those its rule modes start (PAD-2037: several a game, each loaded by name as its mode starts it). `pack` 0: a
 * program that only holds the ball */
static void load_cfg(int pack)
{
    const char *d = getenv("PADVM_DIR");
    if (!d || !*d) return;
    snprintf(C.dir, sizeof C.dir, "%s", d);
    char lp[700];
    snprintf(lp, sizeof lp, "%s/padvm.log", C.dir);
    logf_ = fopen(lp, "a");
    DIR *dd = opendir(C.dir);
    if (!dd) { say("no folder %s: no video mode", C.dir); return; }
    struct dirent *e;
    char own[100] = "", ruled[100] = "";
    int n_ruled = 0;
    while ((e = readdir(dd))) {
        size_t l = strlen(e->d_name);
        if (l > 6 && l - 6 < sizeof C.slug && !strcmp(e->d_name + l - 6, ".vmcfg")) {
            char s[100];
            memcpy(s, e->d_name, l - 6);
            s[l - 6] = 0;
            int bm = by_mode(C.dir, e->d_name);
            char *pick = bm ? ruled : own;
            n_ruled += bm;
            if (!pick[0] || strcmp(s, pick) < 0) snprintf(pick, 100, "%s", s);
        }
    }
    closedir(dd);
    snprintf(C.slug, sizeof C.slug, "%s", own[0] ? own : ruled);
    if (!C.slug[0]) { say("no .vmcfg in %s: no video mode", C.dir); return; }
    snprintf(C_default, sizeof C_default, "%s", C.slug);
    if (read_cfg(pack)) return;
    if (own[0])
        say("%s: %s ready (%u bytes of pack, %d picture sheets); buttons %d %d %d, ball held on switch %d, starts on "
            "both flippers held %d ms", C.slug, C.title, C.pack_len, C.npics, C.sw_left, C.sw_right, C.sw_action,
            C.hold, C.start_ms);
    if (n_ruled)
        say("%d video mode%s started by the custom modes; buttons %d %d %d", n_ruled, n_ruled == 1 ? "" : "s",
            C.sw_left, C.sw_right, C.sw_action);
    if (!own[0]) C.start_ms = 0;                         /* none of its own: only a rule mode starts one */
}

/* PAD-2037: the video mode `slug` in place of the one loaded (0), or the loaded one kept as it was (-1) */
static int load_slug(const char *slug, int pack)
{
    if (!slug || !*slug || (!strcmp(slug, C.slug) && C.ok && (!pack || C.pack))) return 0;
    if (strchr(slug, '/') || strlen(slug) >= sizeof C.slug) return -1;
    char was[100];
    snprintf(was, sizeof was, "%s", C.slug);
    snprintf(C.slug, sizeof C.slug, "%s", slug);
    if (!read_cfg(pack)) return 0;
    say("%s: not loaded: back to %s", slug, was);
    snprintf(C.slug, sizeof C.slug, "%s", was);
    read_cfg(pack);
    return -1;
}

/* <slug>.start naming a token not started on yet (checked at most twice a second) */
static int start_token(void)
{
    static double last;
    static char last_token[64];
    double now = now_s();
    char p[700], tok[64] = "";
    if (now - last < 0.5) return 0;
    last = now;
    path_of(p, sizeof p, "start");
    FILE *f = fopen(p, "r");
    if (!f) return 0;
    if (!fgets(tok, sizeof tok, f)) tok[0] = 0;
    fclose(f);
    tok[strcspn(tok, "\r\n")] = 0;
    if (!tok[0] || !strcmp(tok, last_token)) return 0;
    snprintf(last_token, sizeof last_token, "%s", tok);
    return 1;
}

/* ------------------------------------------------------------------------------------------------ a play */
static struct {
    int on;                            /* the engine is playing */
    double t0;
    uint32_t steps, last_sub, last_in, clip_step;
    int clip, held, nchg, frames;
    long held_at;
    uint8_t *rec;
    uint32_t rec_len;
    long holds[64];
    int nholds;
    double draw_ms_sum;
    double tot_at;                     /* PAD-1849: the play is over and its total is up since (now_s), else 0 */
    long tot_pts;
    int tot_a;                         /* the fade the last frame was drawn with */
} P;

static void read_replay(void)
{
    char p[700], w[256];
    P.rec = NULL; P.rec_len = 0; P.nholds = 0;
    path_of(p, sizeof p, "replay");
    FILE *f = fopen(p, "r");
    if (!f) return;
    unsigned seed = C.seed;
    int level = 0, off = 0;
    if (!fgets(w, sizeof w, f) || sscanf(w, "seed %u level %d offset %d", &seed, &level, &off) < 1) { fclose(f); return; }
    fclose(f);
    path_of(p, sizeof p, "inputs");
    if (read_file(p, &P.rec, &P.rec_len)) { P.rec = NULL; return; }
    path_of(p, sizeof p, "holds");
    if ((f = fopen(p, "r"))) {
        long v;
        while (P.nholds < 64 && fscanf(f, " %ld", &v) == 1) P.holds[P.nholds++] = v;
        fclose(f);
    }
    C.seed = seed;
    say("%s: replay of %u steps, %d hold(s)", C.slug, P.rec_len, P.nholds);
}

/* the engine started on the pack and its pictures; 0, or -1 when it refused the pack */
static int play_begin(const char *why)
{
    char p[700];
    read_replay();
    int err = pvm_load(C.pack, C.pack_len);
    if (err) { say("%s: not started: the engine refused its pack (%d)", C.slug, err); return -1; }
    int okp = 0;
    for (int i = 0; i < C.npics; i++) {
        snprintf(p, sizeof p, "%s/%s", C.dir, C.pics[i].file);
        if (!pvm_atlas_file(C.pics[i].n, p, C.pics[i].w, C.pics[i].h, C.pics[i].nearest)) okp++;
        else say("%s: picture sheet %s did not read", C.slug, C.pics[i].file);
    }
    pvm_start(C.seed, 0);
    P.steps = 0; P.last_sub = 0xffffffffu; P.last_in = 0; P.clip = -1; P.held = 0; P.nchg = 0; P.frames = 0;
    P.draw_ms_sum = 0;
    P.tot_at = 0; P.tot_pts = 0; P.tot_a = -1;
    P.on = 1;
    P.t0 = now_s();
    say("%s: begins (%s) - %s, seed %u, %d of %d picture sheets, %s", C.slug, why, C.title, C.seed, okp, C.npics,
        P.rec ? "buttons from the replay" : "the cabinet's buttons");
    return 0;
}

/* the play's score as the game would be paid it (its scale, at least its floor) */
static long play_pay(void)
{
    long pts = (long)pvm_score() * C.pay_scale;
    return pts < C.pay_floor ? C.pay_floor : pts;
}

static void play_end(const char *why, const char *note)
{
    if (!P.on) return;
    P.on = 0;
    say("%s: ends - %s; %u steps, %d frames, %.2f ms a frame to draw%s", C.slug, why, P.steps, P.frames,
        P.frames ? P.draw_ms_sum / P.frames : 0.0, note ? note : "");
    say("%s: END steps=%u hash=%016llx outcome=%d score=%d", C.slug, P.steps, (unsigned long long)pvm_hash(),
        pvm_outcome(), pvm_score());
    P.tot_at = 0;
    pvm_free();
    free(P.rec);
    P.rec = NULL;
}

static int holding(void)
{
    char p[700], go[32] = "";
    if (P.held) {
        path_of(p, sizeof p, "go");
        FILE *f = fopen(p, "r");
        if (f) { if (!fgets(go, sizeof go, f)) go[0] = 0; fclose(f); }
        if (atol(go) != P.held_at) return 1;
        P.held = 0;
        P.t0 = now_s() - P.steps / 60.0;
        say("%s: goes on from step %u", C.slug, pvm_step_no());
        return 0;
    }
    long sn = (long)pvm_step_no();
    for (int i = 0; i < P.nholds; i++)
        if (P.holds[i] == sn) {
            P.holds[i] = P.holds[--P.nholds];
            P.held = 1;
            P.held_at = sn;
            say("%s: held at step %ld", C.slug, sn);
            return 1;
        }
    return 0;
}

static void events(void)
{
    int32_t ev[64 * 4];
    int n = pvm_events(ev, 64);
    for (int k = 0; k < n; k++) {
        int t = ev[k * 4], a = ev[k * 4 + 1], b = ev[k * 4 + 2], c = ev[k * 4 + 3];
        uint32_t sn = pvm_step_no();
        if (t == EV_CLIP_START) {
            P.clip = a; P.clip_step = sn;
            say("%s: step %u clip %d (no file: it stands 120 steps)", C.slug, sn, a);
        } else if (t == EV_CLIP_STOP) P.clip = -1;
        else if (t == EV_PHASE_START) say("%s: step %u phase %d starts (try %d)", C.slug, sn, a, b + 1);
        else if (t == EV_PHASE_WON) say("%s: step %u phase %d WON, health %d", C.slug, sn, a, c);
        else if (t == EV_PHASE_LOST) say("%s: step %u phase %d LOST, %d tries left", C.slug, sn, a, b);
    }
}

/* PAD-2492: where the step's sound cues go (sound, op: 0 play, 1 music, 2 quiet), or NULL: nobody plays them */
static void (*play_cue)(int snd, int op);

static void cues(void)
{
    int32_t c[16 * 4];
    int n = play_cue ? pvm_cues(c, 16) : 0;
    for (int k = 0; k < n; k++) play_cue(c[k * 4], c[k * 4 + 1]);
}

/* the engine stepped as wall time passed (60 a second, at most 4 a call), the buttons from `buttons` (the cabinet's,
 * held or tapped since the last step). 1 while it plays; 0 when the engine ended; -1 out of replayed buttons. */
static int play_step(uint32_t (*buttons)(void))
{
    double now = now_s();
    long due = (long)((now - P.t0) * 60.0);
    int more = 1;
    for (int k = 0; k < 4 && (long)P.steps < due && more; k++) {
        if (P.rec && holding()) break;
        uint32_t in;
        if (P.rec) {
            if (P.steps >= P.rec_len) return -1;
            in = P.rec[P.steps];
        } else {
            in = buttons();
            if (P.clip >= 0 && pvm_step_no() - P.clip_step >= 120) in |= IN_CLIP_DONE;
            if ((in & 7u) != P.last_in && P.nchg++ < 64)
                say("%s: step %u buttons %c%c%c", C.slug, pvm_step_no(), in & IN_LEFT ? 'L' : '-',
                    in & IN_RIGHT ? 'R' : '-', in & IN_ACTION ? 'A' : '-');
            P.last_in = in & 7u;
        }
        more = pvm_step(in);
        P.steps++;
        cues();
        events();
    }
    if (!P.held && (long)P.steps + 4 < due) P.t0 = now - P.steps / 60.0;     /* a stall: not owed */
    return more ? 1 : 0;
}

/* PAD-1849: the play is over: its last frame stays up for VMT_MS with "TOTAL" and the points it pays over it */
static void play_total(long pts)
{
    P.tot_at = now_s(); P.tot_pts = pts; P.tot_a = -1;
    pvm_total(1, pts, 0);
    say("%s: the play is over: its total, %ld points, stays on its last frame for %u ms", C.slug, pts, VMT_MS);
}

/* 1 once the total has been up its VMT_MS */
static int play_total_over(void)
{
    return P.tot_at > 0 && (now_s() - P.tot_at) * 1000.0 >= VMT_MS;
}

/* the newest list to the drawing thread, the newest finished frame back (W x H, `flags` as vm_host's), or NULL */
static uint8_t *play_frame(int W, int H, uint32_t flags, uint32_t *st)
{
    if (P.tot_at > 0) {                                 /* the total fading in: the same list again, a frame a fade */
        int a = vmt_alpha256((unsigned long)((now_s() - P.tot_at) * 1000.0));
        if (a != P.tot_a) { pvm_total(1, P.tot_pts, a); if (pvm_submit(W, H, flags)) P.tot_a = a; }
    } else if (pvm_step_no() != P.last_sub && pvm_submit(W, H, flags)) P.last_sub = pvm_step_no();
    uint8_t *px = pvm_take(st);
    if (px) {
        P.frames++;
        P.draw_ms_sum += pvm_draw_ms();
        if (P.frames == 1) say("%s: first frame at step %u, drawn in %.2f ms (%dx%d)", C.slug, *st, pvm_draw_ms(), W, H);
    }
    return px;
}

#endif
