/* ---- light shows (PAD-2139) -------------------------------------------------
 * The Expression Lights tab's shows on a JJP game's cabinet lights: lights.show in the mode folder
 * (pinball_decryptor/plugins/maker_lights.py writes it; lightshow.h reads it and holds the patterns, Stern's own
 * arithmetic). A show plays whenever the game plays its song: a show's song is a se_ of the game's (se_BG_Main,
 * the file sound/music/BG_Main.ogg), and every voice the game starts passes sg_start, which queues it here. The
 * frame hook then names it: a sample voice by its sample (the se_'s own, at se_sample_off), a stream voice by the
 * se_ object that holds the stream (the game keeps the pointer in the SoundEffect; where is learned the first time
 * one is found, and only the se_ of the shows' songs are looked through). Each frame of a show its lights are put
 * on our LampBuffer (above the game's own shows); a light whose lane has no steps, or whose steps ran out, is given
 * back to the game, and every light is when the song stops or the show is over.
 * Included from jjpmodes.c (it uses the lamp and game-sound code above it). */
#include "lightshow.h"

static ls_t *lsh;                          /* the shows, NULL: none on this card */
static void *lsh_o[LS_LIGHTS];             /* each light's lamp, NULL: not on this machine */
static unsigned char lsh_ours[LS_LIGHTS];  /* we put it (and give it back when the show lets it go) */
static int lsh_resolved, lsh_cur = -1, lsh_painted;
static long lsh_t0;
static void *volatile lsh_voice;
static int lsh_vstream;
static int lsh_strm_off = -1;              /* where a SoundEffect keeps its stream (learned) */
typedef struct { int se; } lsh_watch_t;
static lsh_watch_t lsh_w[64]; static int lsh_nw = -1;
#define LSH_Q 32
static struct { void *v; long t0; unsigned char stream, live; } lsh_q[LSH_Q];
static void *volatile lsh_ended;           /* a voice that stopped (the frame hook ends its show) */
static pthread_mutex_t lsh_mu = PTHREAD_MUTEX_INITIALIZER;
static void *lsh_ptr(void) { return lsh; }

static void lsh_load(void)
{
    char path[700];
    const char *gn = getenv("GAMENAME");
    if (*game_name && gn && *gn && strcmp(gn, game_name)) return;            /* load_modes said why */
    snprintf(path, sizeof path, "%s/lights.show", moddir);
    ls_t *l = calloc(1, sizeof *l);
    if (!l) return;
    int n = ls_load(l, path);
    if (n <= 0) { free(l); if (!n) lg("light shows: %s has no shows", path); return; }
    lsh = l;
    lg("light shows: %d from %s, %d lights", n, path, l->nl);
    for (int i = 0; i < n; i++)
        lg("light show %d \"%s\": song %s, %s, %d blade steps, %d speaker steps", i, l->S[i].name,
           l->S[i].song[0] ? l->S[i].song : "(none)", l->S[i].loop ? "loops" : "once", l->S[i].n[0], l->S[i].n[1]);
    for (int i = 0; i < l->nr; i++)
        if (l->R[i].px) lg("light pattern %d \"%s\": %u frames of %u lights", i, l->R[i].file, l->R[i].frames, l->R[i].lights);
        else lg("light pattern %d \"%s\": not loaded, its steps are dark", i, l->R[i].file);
}

/* the frame hook, under mu, our LampBuffer built: each light's lamp object, by its name */
static void lsh_resolve(void)             /* again at each show's start: the game fits its boards' lamps after boot */
{
    static int had = -1;
    int got = 0, off = lsh_resolved ? 8 : 0;
    lsh_resolved = 1;
    for (int k = 0; k < lsh->nl; k++) {
        void *o = sym(lsh->L[k].name);
        if (o && lamp_like(o) && (ls_vt || !v_is(o, "_ZTV10LampString")) && lamp_fitted(o)) { lsh_o[k] = o; got++; }
        else if (lsh_ours[k]) got++;                  /* ours now: kept till the show gives it back */
        else if (lsh_o[k] = NULL, off++ < 8)
            lg("light shows: no lamp %s on this machine (%s)", lsh->L[k].name, !o ? "no such name" : !lamp_like(o) ?
               "not a lamp" : lamp_fitted(o) ? "a lamp string the runtime cannot drive here" : "its board is not fitted");
    }
    if (got != had) lg("light shows: %d of %d lights on this machine", got, lsh->nl);
    had = got;
}

/* the se_ objects of the shows' songs (once the game's se_ are listed) */
static void lsh_watch(void)
{
    char k[LS_NAME];
    lsh_nw = 0;
    for (int i = 0; i < nses && lsh_nw < 64; i++) {
        ls_key(k, ses[i].name);
        if (!ls_song(lsh, k)) continue;
        lsh_w[lsh_nw++].se = i;
        for (int s = 0; s < lsh->ns; s++)
            if (!strcmp(lsh->S[s].song, k))
                lg("light show \"%s\" plays with %s%s%s", lsh->S[s].name, ses[i].name, !lsh->S[s].added ? "" :
                   lsh->S[s].file[0] ? ", as " : ", its own file is not on this machine", lsh->S[s].file);
    }
    for (int s = 0; s < lsh->ns; s++) {
        int seen = 0;
        for (int w = 0; w < lsh_nw; w++) { ls_key(k, ses[lsh_w[w].se].name); seen |= !strcmp(lsh->S[s].song, k); }
        if (!seen && lsh->S[s].song[0]) lg("light show \"%s\": the game has no sound %s; it never plays", lsh->S[s].name, lsh->S[s].song);
    }
}

/* the se_ of a voice the game started, by its place in lsh_w, -1: none of the shows' songs (*retry: a stream not found in its se_ yet) */
static int lsh_match(void *v, int stream, int *retry)
{
    *retry = 0;
    if (!stream) {
        void *smp = sga.get_sample && se_sample_off > 0 ? sga.get_sample(v) : NULL;
        for (int w = 0; smp && w < lsh_nw; w++)
            if (*(void **)(ses[lsh_w[w].se].addr + (uintptr_t)se_sample_off) == smp) return w;
        return -1;
    }
    for (int w = 0; w < lsh_nw; w++) {
        const se_obj_t *e = &ses[lsh_w[w].se];
        if (lsh_strm_off >= 0) { if (*(void **)(e->addr + (uintptr_t)lsh_strm_off) == v) return w; continue; }
        for (size_t o = 0; o + 8 <= e->size; o += 8)
            if (*(void **)(e->addr + o) == v) {
                lsh_strm_off = (int)o;
                lg("light shows: a SoundEffect keeps its stream at +%#x", (unsigned)o);
                return w;
            }
    }
    *retry = 1;
    return -1;
}

static void lsh_hex(char *out, unsigned c) { snprintf(out, 8, "#%06x", c & 0xffffffu); }

static void lsh_stop(const char *why)
{
    int back = 0;
    for (int k = 0; k < lsh->nl; k++)
        if (lsh_ours[k]) { lamp_give_back(lsh_o[k]); lsh_ours[k] = 0; back++; }
    int modes = 0;
    for (int i = 0; i < npm; i++) modes |= running(&pms[i]);
    if (!modes) lb_activate(0);
    lg("light show \"%s\" over (%s) after %.1f s: %d lights back to the game", lsh->S[lsh_cur].name, why,
       (now_ms() - lsh_t0) / 1000.0, back);
    lsh_cur = -1; lsh_voice = NULL;
}

/* the frame hook, under mu */
static void lsh_frame(void)
{
    if (!lsh || !our_lb) return;
    if (!lsh_resolved) lsh_resolve();
    if (lsh_nw < 0 && lsh_ses_ready) lsh_watch();
    long t = now_ms();
    if (lsh_nw > 0) {
        pthread_mutex_lock(&lsh_mu);
        for (int i = 0; i < LSH_Q; i++) {
            if (!lsh_q[i].live) continue;
            int retry, m = 1, w = lsh_match(lsh_q[i].v, lsh_q[i].stream, &retry);
            const char *file = w >= 0 ? ps_playing(lsh_q[i].v, &m) : NULL;      /* PAD-2639: an added song in its place */
            int s = w >= 0 ? ls_find(lsh, ses[lsh_w[w].se].name, m, file) : -1;
            if (s >= 0) {
                if (lsh_cur >= 0) lsh_stop("another song");
                lsh_cur = s; lsh_voice = lsh_q[i].v; lsh_vstream = lsh_q[i].stream; lsh_t0 = lsh_q[i].t0; lsh_painted = 0;
                lg("light show \"%s\" on: its song started (%s%s%s)", lsh->S[s].name, lsh_q[i].stream ? "a stream" : sg_name(lsh_voice, 0),
                   file ? " as " : "", file ? file : "");
                lsh_resolve();
            } else if (w >= 0 && lsh_cur >= 0 && lsh_q[i].v == lsh_voice) lsh_stop("its song plays again as a file no show has");
            if (s >= 0 || !retry || t - lsh_q[i].t0 > 3000) lsh_q[i].live = 0;
        }
        pthread_mutex_unlock(&lsh_mu);
    }
    if (lsh_cur < 0) return;
    if (lsh_ended && lsh_ended == lsh_voice) { lsh_ended = NULL; lsh_stop("its song stopped"); return; }
    if (t - lsh_t0 > 500) {                 /* a voice that ended by itself passes no stop call */
        bool (*on)(void *) = lsh_vstream ? sga.stream_playing : sga.inst_playing;
        if (on && !on(lsh_voice)) { lsh_stop("its song ended"); return; }
    }
    unsigned long el = (unsigned long)(t - lsh_t0);
    if (ls_done(lsh, lsh_cur, el)) { lsh_stop("its steps ran out"); return; }
    lb_activate(1);
    for (int k = 0; k < lsh->nl; k++) {
        if (!lsh_o[k]) continue;
        unsigned c = ls_colour(lsh, lsh_cur, k, el);
        if (c == LS_GAME) { if (lsh_ours[k]) { lamp_give_back(lsh_o[k]); lsh_ours[k] = 0; } continue; }
        lamp_put(lsh_o[k], (c >> 16) & 255u, (c >> 8) & 255u, c & 255u);
        lsh_ours[k] = 1;
    }
    if (lsh_painted < 3 && el >= 1000u * (unsigned)(lsh_painted + 1)) {     /* the proof: what it put, each second */
        char a[8], b[8], c[8];
        int n = lsh->nl, k0 = 0, k1 = n / 2, k2 = n - 1;
        lsh_hex(a, ls_colour(lsh, lsh_cur, k0, el)); lsh_hex(b, ls_colour(lsh, lsh_cur, k1, el)); lsh_hex(c, ls_colour(lsh, lsh_cur, k2, el));
        lg("light show \"%s\" %lu ms in: %s %s, %s %s, %s %s", lsh->S[lsh_cur].name, el, lsh->L[k0].name, a,
           lsh->L[k1].name, b, lsh->L[k2].name, c);
        lsh_painted++;
    }
}

/* sg_start: the game is starting a voice (any thread) */
static void lsh_sound(void *v, int stream)
{
    if (!lsh || !v) return;
    long t = now_ms();
    pthread_mutex_lock(&lsh_mu);
    int free_i = -1;
    for (int i = 0; i < LSH_Q; i++) {
        if (lsh_q[i].live && lsh_q[i].v == v) { free_i = i; break; }
        if (!lsh_q[i].live && free_i < 0) free_i = i;
    }
    if (free_i < 0)                         /* full: the oldest goes */
        for (int i = free_i = 0; i < LSH_Q; i++) if (lsh_q[i].t0 < lsh_q[free_i].t0) free_i = i;
    lsh_q[free_i].v = v; lsh_q[free_i].t0 = t; lsh_q[free_i].stream = (unsigned char)(stream != 0); lsh_q[free_i].live = 1;
    pthread_mutex_unlock(&lsh_mu);
}

/* a voice stopped or went away (any thread) */
static void lsh_voice_end(void *v)
{
    if (!lsh || !v) return;
    pthread_mutex_lock(&lsh_mu);
    for (int i = 0; i < LSH_Q; i++) if (lsh_q[i].v == v) lsh_q[i].live = 0;
    pthread_mutex_unlock(&lsh_mu);
    if (v == lsh_voice) lsh_ended = v;
}
