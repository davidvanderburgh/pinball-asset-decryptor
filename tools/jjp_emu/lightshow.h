/* PAD-2139: light shows of your own on a JJP, Spooky or Pinball Brothers game's cabinet lights.
 *
 * One header, beside jjpmodes.c so it ships wherever the JJP runtime is built, included by the runtimes that are
 * C (JJP's jjpmodes.c, the Pinball Brothers padvm's padvm_pbio.c), the arithmetic
 * of the patterns the Stern runtime's "CAB FX" slice (tools/spike2_emu/modes/sdk/pad_mode_runtime.c) and the app's
 * preview (webui/static/js/tabs/cabfx.js) paint, integer for integer: the slice below is a copy of Stern's, and
 * tests/test_pad2139_maker_lights.py checks it still is. The ports in C# (Unity), GDScript (Godot) and Python
 * (P-ROC, tools/spooky_emu/modes/proc/lightshow.py) are checked against it by the same test.
 *
 * lights.show (pinball_decryptor/plugins/maker_lights.py writes it, in the title's mode folder):
 *
 *   light <lane 0|1> <side -1|0|1> <u 0..999> <lamp name>     the lights, in the order the patterns number them (k)
 *   show <loop 0|1> <name>                                    a show ...
 *   song <song key>                                           ... played whenever the game plays this song
 *   added <ver> <the owner's file name>                       PAD-2639: ... only with this file, added to the song
 *   play <music mode> <file>                                  the file as the machine has it, in sounds/ (mode 0: any)
 *   split <blades|speakers>                                   PAD-2675: this lane's right lights have steps of their own
 *   <blades|speakers> <fx> <ms> <rrggbb> <rrggbb> <rate> <blend>   a step of lane 0 (blades) or 1 (speakers)
 *   <blades_r|speakers_r> <the same>                          a step of the right side of a split lane
 *   rec <i> <file>                                            PAD-2688: light by light pattern i, cab_rec/<file> beside this
 *   recmap <i> <first k> <src> <src> ...                      which of its lights the lights from k on play, -1 none (no
 *                                                             recmap: light k plays its light k)
 *   <lane> rec <ms> <i> <again> <from ms> <blend>             a step that plays it (i and again in hex, as the colours'
 *                                                             places are): from `from` ms in, again 1: over and over
 *
 * A song key is a file's stem, lower case, a JJP sound's "se_" taken off (ls_key): sound/music/BG_Main.ogg and
 * se_BG_Main are both "bg_main".
 *
 * The runtime: ls_load() the file; when the game starts a sound, ls_find() its name, and the file of ours that plays in
 * its place (NULL: the game's own recording) with the music mode it was picked in -> the show to start (or -1);
 * then each frame ls_colour() each light `el` ms into the show -> its colour, or LS_GAME when the game's own
 * lights are to show there (its lane has no steps, or its steps ran out and the show does not loop). */
#ifndef PAD_LIGHTSHOW_H
#define PAD_LIGHTSHOW_H
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---- CAB FX BEGIN: PAD-1040, the expression lights' patterns. A pure slice (no runtime state): the app's preview
 * (webui/static/js/cabfx.js) is its mirror, integer for integer, and tests/test_pad1040_cab_shows.py compiles this
 * slice and runs both over every pattern. A light is its place along its strip u (0..999: a blade bottom up, a
 * speaker ring from the top round), its side (-1 the left blade or speaker, 1 the right, 0 one ring alone) and its
 * number k. */
enum { CX_SOLID, CX_FADE_IN, CX_FADE_OUT, CX_CROSSFADE, CX_PULSE, CX_STROBE, CX_SWEEP_UP, CX_SWEEP_DOWN, CX_FILL_UP,
       CX_FILL_DOWN, CX_CHASE_UP, CX_CHASE_DOWN, CX_BOUNCE, CX_CENTER_OUT, CX_CENTER_IN, CX_ALTERNATE, CX_RAINBOW,
       CX_SPARKLE, CX_FIRE, CX_METER, CX_GAME, CX_REC, CX_N };
/* CX_GAME (PAD-1063): the game's own show of a song, read from the game's memory - no arithmetic of this slice's
 * (cx_colour gives 0); SONG SHOWS' cab_colour paints it. CX_REC (PAD-1516): a recording of a game's own cabinet
 * lights (`rec` / `recmap`), likewise painted by cab_colour */
static const char *const CX_NAMES[CX_N] = { "solid", "fade_in", "fade_out", "crossfade", "pulse", "strobe",
    "sweep_up", "sweep_down", "fill_up", "fill_down", "chase_up", "chase_down", "bounce", "center_out", "center_in",
    "alternate", "rainbow", "sparkle", "fire", "meter", "game", "rec" };
struct cx_step { int fx; unsigned ms, a, b, rate, blend; };

static unsigned cx_mix(unsigned a, unsigned b, int f256)        /* a..b by f/256 */
{
    int k, out = 0;
    if (f256 < 0) f256 = 0;
    if (f256 > 256) f256 = 256;
    for (k = 0; k < 3; k++) {
        int ca = (int)((a >> (16 - 8 * k)) & 255u), cb = (int)((b >> (16 - 8 * k)) & 255u);
        out |= ((ca + (cb - ca) * f256 / 256) & 255) << (16 - 8 * k);
    }
    return (unsigned)out;
}

static unsigned cx_scale(unsigned c, int f256) { return cx_mix(0, c, f256); }

static unsigned cx_hue(int h)              /* 0..1535 round the colour wheel, full brightness */
{
    int s = ((h % 1536) + 1536) % 1536, i = s / 256, f = s % 256;
    switch (i) {
    case 0: return (255u << 16) | ((unsigned)f << 8);
    case 1: return ((unsigned)(255 - f) << 16) | (255u << 8);
    case 2: return (255u << 8) | (unsigned)f;
    case 3: return ((unsigned)(255 - f) << 8) | 255u;
    case 4: return ((unsigned)f << 16) | 255u;
    default: return (255u << 16) | (unsigned)(255 - f);
    }
}

static unsigned cx_hash(unsigned v)        /* the same light at the same moment: the same sparkle, so a scrub repeats */
{
    v ^= v >> 16;
    v *= 0x7feb352du;
    v ^= v >> 15;
    v *= 0x846ca68bu;
    v ^= v >> 16;
    return v;
}

static unsigned cx_band(unsigned a, unsigned b, int w, int head, int trail)     /* a band's head, its trail into b */
{
    if (w < 0) return b;
    if (w < head) return a;
    if (w < head + trail) return cx_mix(a, b, (w - head) * 256 / trail);
    return b;
}

/* the colour of a light for step st at `t` ms into it */
static unsigned cx_colour(const struct cx_step *st, int side, unsigned u, unsigned k, unsigned t)
{
    unsigned rate = st->rate ? st->rate : 100;
    int f = st->ms ? (int)(t >= st->ms ? 256u : t * 256u / st->ms) : 256;   /* 0..256 through the step */
    int p, d, v, up = (int)u, down = 999 - (int)u;
    switch (st->fx) {
    case CX_SOLID: return st->a;
    case CX_FADE_IN: return cx_scale(st->a, f);
    case CX_FADE_OUT: return cx_scale(st->a, 256 - f);
    case CX_CROSSFADE: return cx_mix(st->a, st->b, f);
    case CX_PULSE:
        v = (int)((t % (rate * 2u)) * 512u / (rate * 2u));
        return cx_mix(st->b, st->a, v < 256 ? v : 512 - v);
    case CX_STROBE: return (t / rate) % 2u ? st->b : st->a;
    case CX_SWEEP_UP:
    case CX_SWEEP_DOWN:                    /* a band from one end to past the other over the step, its trail behind */
        p = f * 1500 / 256 - 100;
        return cx_band(st->a, st->b, p - (st->fx == CX_SWEEP_UP ? up : down), 120, 300);
    case CX_FILL_UP:
    case CX_FILL_DOWN:
        return (st->fx == CX_FILL_UP ? up : down) < f * 1000 / 256 ? st->a : st->b;
    case CX_CHASE_UP:
    case CX_CHASE_DOWN:                    /* a dot every 125, each moving one gap every `rate` ms */
        v = (int)((t * 125u / rate) % 125u);
        d = st->fx == CX_CHASE_UP ? (up - v + 125) % 125 : (up + v) % 125;
        return d < 40 ? st->a : st->b;
    case CX_BOUNCE:                        /* a band up and back down over the step */
        p = (f < 128 ? f * 2 : (256 - f) * 2) * 1000 / 256;
        d = up - p;
        if (d < 0) d = -d;
        if (d < 100) return st->a;
        if (d < 300) return cx_mix(st->a, st->b, (d - 100) * 256 / 200);
        return st->b;
    case CX_CENTER_OUT:
    case CX_CENTER_IN:                     /* from the strip's middle to its ends, or back */
        d = up - 500;
        if (d < 0) d = -d;
        if (st->fx == CX_CENTER_OUT) return cx_band(st->a, st->b, f * 800 / 256 - 60 - d, 60, 200);
        return cx_band(st->a, st->b, d - ((256 - f) * 800 / 256 - 60), 60, 200);
    case CX_ALTERNATE:                     /* the blades swap colours every `rate` ms; a ring's lights every other */
        v = (int)((t / rate) % 2u);
        d = side ? side < 0 : (int)(k % 2u);
        return d == v ? st->a : st->b;
    case CX_RAINBOW:
        return cx_hue((int)(u * 1536u / 1000u) + (int)(t * 1536u / (rate * 10u)));
    case CX_SPARKLE:
        return cx_hash(k * 7919u + (t / 60u) * 104729u) % 100u < 18u ? st->a : st->b;
    case CX_FIRE:                          /* flicker, hottest at the bottom */
        v = (int)(cx_hash(k * 7919u + (t / 50u) * 104729u) % 90u);
        return cx_scale(cx_mix(st->b, st->a, down * 256 / 1000 + v - 45), 150 + v);
    case CX_METER:                         /* a level that jumps every `rate` ms, its top in b */
        p = 250 + (int)(cx_hash((t / rate) * 2654435761u + (unsigned)(side + 1)) % 750u);
        if (up >= p) return 0;
        return up > p - 90 ? st->b : st->a;
    case CX_GAME: break;                   /* PAD-1063: not this slice's arithmetic (cab_colour) */
    case CX_REC: break;                    /* PAD-1516: likewise */
    }
    return 0;
}

/* the colour for the step on, blending in from the step before (`prev`, 0 = from dark) over its first `blend` ms */
static unsigned cx_blend(const struct cx_step *st, const struct cx_step *prev, int side, unsigned u, unsigned k,
                         unsigned t)
{
    unsigned c = cx_colour(st, side, u, k, t);
    if (st->blend && t < st->blend)
        c = cx_mix(prev ? cx_colour(prev, side, u, k, prev->ms) : 0u, c, (int)(t * 256u / st->blend));
    return c;
}
/* ---- CAB FX END */

#define LS_LIGHTS 1024
#define LS_SHOWS 128
#define LS_STEPS 128
#define LS_NAME 96
#define LS_GAME 0xffffffffu            /* ls_colour: the game's own lights here */
#define LS_RECS 64
#define LS_REC_MAX (16u << 20)         /* one pattern file's bytes, plugins/stern/cab_rec.py BYTES_MAX */

typedef struct { int lane, side; unsigned u; char name[LS_NAME]; } ls_light_t;
typedef struct {
    char name[32], song[LS_NAME];
    char file[64];                                 /* PAD-2639: the added file it is for, "" none on this machine */
    int added, mode;                               /* it is for an added file; the music mode that one is for, 0 any */
    int loop, split[2], n[4];                      /* lanes 2, 3: the right sides of split lanes 0, 1 (PAD-2675) */
    struct cx_step st[4][LS_STEPS];
} ls_show_t;
typedef struct {                                   /* PAD-2688: a light by light pattern's frames, px NULL: it did not load */
    char file[64];
    unsigned period, frames, lights;
    unsigned char *px;                             /* frames x lights x R, G, B */
    int mapped;
    short map[LS_LIGHTS];
} ls_rec_t;
typedef struct {
    ls_light_t L[LS_LIGHTS];
    int nl;
    ls_show_t S[LS_SHOWS];
    int ns;
    ls_rec_t R[LS_RECS];
    int nr;                                        /* one past the last pattern named */
} ls_t;

/* a sound's or file's name -> its song key (out: LS_NAME bytes) */
static void ls_key(char *out, const char *name)
{
    static const char *const ext[] = { ".ogg", ".wav", ".flac", ".opus", ".mp3", ".m4a", ".aif", ".aiff", NULL };
    const char *b = name ? name : "", *s;
    for (s = b; *s; s++) if (*s == '/' || *s == '\\') b = s + 1;
    size_t n = strlen(b), i;
    while (n && isspace((unsigned char)b[n - 1])) n--;
    while (*b && isspace((unsigned char)*b)) { b++; n--; }
    for (i = 0; ext[i]; i++) {
        size_t e = strlen(ext[i]), j;
        if (n > e) {
            for (j = 0; j < e && tolower((unsigned char)b[n - e + j]) == ext[i][j]; j++) ;
            if (j == e) { n -= e; break; }
        }
    }
    if (n > 3 && tolower((unsigned char)b[0]) == 's' && tolower((unsigned char)b[1]) == 'e' && b[2] == '_') { b += 3; n -= 3; }
    if (n >= LS_NAME) n = LS_NAME - 1;
    for (i = 0; i < n; i++) out[i] = (char)tolower((unsigned char)b[i]);
    out[n] = 0;
}

static int ls_fx(const char *w)
{
    int i;
    for (i = 0; i < CX_N; i++) if (i != CX_GAME && !strcmp(CX_NAMES[i], w)) return i;
    return -1;
}

static int ls_lane(const char *w)                               /* a step line's lane, -1 when it is not one */
{
    static const char *const names[] = { "blades", "speakers", "blades_r", "speakers_r" };
    int i;
    for (i = 0; i < 4; i++) if (!strcmp(names[i], w)) return i;
    return -1;
}

/* Own readers, no sscanf / strtol: glibc 2.38+ headers send those to __isoc23_* under _GNU_SOURCE, which a JJP
 * image's older glibc does not have (the game then dies at load: "undefined symbol: __isoc23_sscanf"). */
static const char *ls_skip(const char *p) { while (*p == ' ' || *p == '\t') p++; return p; }

static int ls_word(const char **pp, char *out, size_t cap)      /* the next word -> out; 0 when none */
{
    const char *p = ls_skip(*pp);
    size_t n = 0;
    if (!*p) return 0;
    while (*p && *p != ' ' && *p != '\t') { if (n + 1 < cap) out[n++] = *p; p++; }
    out[n] = 0;
    *pp = p;
    return 1;
}

static int ls_num(const char **pp, int base, long *v)           /* the next word as a number; 0 when it is not one */
{
    const char *p = ls_skip(*pp);
    int neg = 0, any = 0;
    long r = 0;
    if (*p == '-' || *p == '+') neg = *p++ == '-';
    for (;; p++) {
        int d = *p >= '0' && *p <= '9' ? *p - '0' : base == 16 && *p >= 'a' && *p <= 'f' ? *p - 'a' + 10
              : base == 16 && *p >= 'A' && *p <= 'F' ? *p - 'A' + 10 : -1;
        if (d < 0) break;
        if (r < 0x7fffffffL) r = r * base + d;
        any = 1;
    }
    if (!any || (*p && *p != ' ' && *p != '\t')) return 0;
    *v = neg ? -r : r;
    *pp = p;
    return 1;
}

/* pattern r's file, cab_rec/<its name> beside the lights.show at `path`: "PADCREC1", then period ms, frames and lights
 * (32 bits each, low byte first), then the frames. One that is not whole is left out, and its steps are dark */
static void ls_rec_load(ls_rec_t *r, const char *path)
{
    char p[800];
    unsigned char h[20];
    unsigned long n;
    const char *s = strrchr(path, '/');
    FILE *f;
    if (!r->file[0] || strchr(r->file, '/')) return;
    snprintf(p, sizeof p, "%.*scab_rec/%s", s ? (int)(s - path) + 1 : 0, path, r->file);
    if (!(f = fopen(p, "rb"))) return;
    if (fread(h, 1, sizeof h, f) == sizeof h && !memcmp(h, "PADCREC1", 8)) {
#define LS_U32(at) (h[at] | (unsigned)h[(at) + 1] << 8 | (unsigned)h[(at) + 2] << 16 | (unsigned)h[(at) + 3] << 24)
        r->period = LS_U32(8); r->frames = LS_U32(12); r->lights = LS_U32(16);
#undef LS_U32
        if (r->period && r->frames && r->lights && r->lights <= LS_LIGHTS && r->frames <= LS_REC_MAX / 3 / r->lights) {
            n = (unsigned long)r->frames * r->lights * 3;
            r->px = malloc(n);
            if (r->px && (fread(r->px, 1, n, f) != n || fgetc(f) != EOF)) { free(r->px); r->px = NULL; }
        }
    }
    fclose(f);
}

/* read lights.show at path into ls (zeroed first) -> its number of shows, -1 when there is no file */
static int ls_load(ls_t *ls, const char *path)
{
    char line[512], w[32], fx[32];
    FILE *f = fopen(path, "r");
    ls_show_t *cur = NULL;
    memset(ls, 0, sizeof *ls);
    if (!f) return -1;
    while (fgets(line, sizeof line, f)) {
        char *p = line + strlen(line);
        const char *q = line;
        long a, b, c;
        while (p > line && (p[-1] == '\n' || p[-1] == '\r' || p[-1] == ' ' || p[-1] == '\t')) *--p = 0;
        if (!*line || *line == '#') continue;
        if (!ls_word(&q, w, sizeof w)) continue;
        if (!strcmp(w, "light") && ls->nl < LS_LIGHTS) {
            if (ls_num(&q, 10, &a) && ls_num(&q, 10, &b) && ls_num(&q, 10, &c) && *(q = ls_skip(q))) {
                ls_light_t *l = &ls->L[ls->nl++];
                l->lane = a ? 1 : 0; l->side = b < 0 ? -1 : b > 0; l->u = c < 0 ? 0u : c > 999 ? 999u : (unsigned)c;
                snprintf(l->name, sizeof l->name, "%s", q);
            }
        } else if (!strcmp(w, "rec")) {
            if (ls_num(&q, 10, &a) && a >= 0 && a < LS_RECS) {
                snprintf(ls->R[a].file, sizeof ls->R[a].file, "%s", ls_skip(q));
                if (a >= ls->nr) ls->nr = (int)a + 1;
            }
        } else if (!strcmp(w, "recmap")) {
            if (ls_num(&q, 10, &a) && a >= 0 && a < LS_RECS && ls_num(&q, 10, &b) && b >= 0) {
                int k;
                if (!ls->R[a].mapped) for (k = 0; k < LS_LIGHTS; k++) ls->R[a].map[k] = -1;
                ls->R[a].mapped = 1;
                while (b < LS_LIGHTS && ls_num(&q, 10, &c)) ls->R[a].map[b++] = (short)(c < 0 || c >= LS_LIGHTS ? -1 : c);
            }
        } else if (!strcmp(w, "show")) {
            cur = NULL;
            if (ls->ns < LS_SHOWS && ls_num(&q, 10, &a)) {
                q = ls_skip(q);
                cur = &ls->S[ls->ns++];
                cur->loop = a == 1;
                snprintf(cur->name, sizeof cur->name, "%s", *q ? q : "Show");
            }
        } else if (!strcmp(w, "song") && cur) {
            ls_key(cur->song, q);
        } else if (!strcmp(w, "added") && cur) {
            cur->added = 1;
        } else if (!strcmp(w, "play") && cur) {
            if (ls_num(&q, 10, &a) && *(q = ls_skip(q))) { cur->mode = (int)a; snprintf(cur->file, sizeof cur->file, "%s", q); }
        } else if (!strcmp(w, "split") && cur) {
            int lane = ls_word(&q, w, sizeof w) ? ls_lane(w) : -1;
            if (lane == 0 || lane == 1) cur->split[lane] = 1;
        } else if (ls_lane(w) >= 0 && cur) {
            int lane = ls_lane(w);
            long l_ms, l_ca, l_cb, l_rate, l_blend;
            unsigned ms = 0, ca = 0, cb = 0, rate = 0, blend = 0;
            int ok = ls_word(&q, fx, sizeof fx) && ls_num(&q, 10, &l_ms) && ls_num(&q, 16, &l_ca)
                     && ls_num(&q, 16, &l_cb) && ls_num(&q, 10, &l_rate) && ls_num(&q, 10, &l_blend)
                     && l_ms >= 0 && l_rate >= 0 && l_blend >= 0;
            if (ok) { ms = (unsigned)l_ms; ca = (unsigned)l_ca; cb = (unsigned)l_cb; rate = (unsigned)l_rate; blend = (unsigned)l_blend; }
            if (ok && ls_fx(fx) >= 0 && cur->n[lane] < LS_STEPS) {
                struct cx_step *s = &cur->st[lane][cur->n[lane]++];
                s->fx = ls_fx(fx); s->ms = ms ? ms : 1; s->a = ca & 0xffffffu; s->b = cb & 0xffffffu;
                s->rate = rate; s->blend = blend < s->ms ? blend : s->ms;
            }
        }
    }
    fclose(f);
    for (int i = 0; i < ls->nr; i++) ls_rec_load(&ls->R[i], path);
    return ls->ns;
}

/* the show that plays with the sound or file `name` (any form ls_key reads), or -1. `file`: the added file that plays
 * in its place (its name in sounds/), picked in music mode `mode`; NULL or "": the game's own recording. The file's own
 * show, else the song's (PAD-2639) */
static int ls_find(const ls_t *ls, const char *name, int mode, const char *file)
{
    char k[LS_NAME];
    int i, any = -1, song = -1;
    ls_key(k, name);
    if (!*k) return -1;
    for (i = 0; i < ls->ns; i++) {
        const ls_show_t *s = &ls->S[i];
        if (!s->song[0] || strcmp(s->song, k)) continue;
        if (!s->added) { if (song < 0) song = i; continue; }
        if (!file || !*file || strcmp(s->file, file)) continue;
        if (s->mode == mode) return i;
        if (!s->mode && any < 0) any = i;
    }
    return any >= 0 ? any : song;
}

/* a show of any kind has the song `name` (any form ls_key reads) */
static int ls_song(const ls_t *ls, const char *name)
{
    char k[LS_NAME];
    int i;
    ls_key(k, name);
    for (i = 0; *k && i < ls->ns; i++) if (!strcmp(ls->S[i].song, k)) return 1;
    return 0;
}

/* one lane `el` ms into its show: the step (-1: none) and the ms into it; *over: its steps ran out */
static int ls_lane_at(const ls_show_t *s, int lane, unsigned long el, unsigned *t, int *over)
{
    unsigned long total = 0, at = 0;
    int i, n = s->n[lane];
    *over = 0; *t = 0;
    if (!n) return -1;
    for (i = 0; i < n; i++) total += s->st[lane][i].ms ? s->st[lane][i].ms : 1;
    if (el >= total) {
        if (!s->loop) { *over = 1; return n; }
        el %= total;
    }
    for (i = 0; i < n; i++) {
        unsigned ms = s->st[lane][i].ms ? s->st[lane][i].ms : 1;
        if (el < at + ms) { *t = (unsigned)(el - at); return i; }
        at += ms;
    }
    *over = 1;
    return n;
}

/* PAD-2688: light k's colour in pattern st->a at st->rate + t ms: 0 (dark) past its end (or it starts over, st->b 1), for
 * a light it has nothing for, and for a pattern that did not load. The Stern runtime's cab_rec_colour */
static unsigned ls_rec_colour(const ls_t *ls, const struct cx_step *st, int k, unsigned t)
{
    const ls_rec_t *r;
    const unsigned char *px;
    unsigned f;
    int src;
    if (st->a >= LS_RECS || !(r = &ls->R[st->a])->px) return 0;
    src = r->mapped ? r->map[k] : k;
    if (src < 0 || (unsigned)src >= r->lights) return 0;
    f = (st->rate + t) / r->period;
    if (st->b) f %= r->frames;
    if (f >= r->frames) return 0;
    px = r->px + ((unsigned long)f * r->lights + (unsigned)src) * 3u;
    return (unsigned)px[0] << 16 | (unsigned)px[1] << 8 | px[2];
}

static unsigned ls_step_colour(const ls_t *ls, const struct cx_step *st, int k, unsigned t)
{
    return st->fx == CX_REC ? ls_rec_colour(ls, st, k, t) : cx_colour(st, ls->L[k].side, ls->L[k].u, (unsigned)k, t);
}

/* cx_blend with the patterns among the steps */
static unsigned ls_blend(const ls_t *ls, const struct cx_step *st, const struct cx_step *prev, int k, unsigned t)
{
    unsigned c;
    if (st->fx != CX_REC && (!prev || prev->fx != CX_REC))
        return cx_blend(st, prev, ls->L[k].side, ls->L[k].u, (unsigned)k, t);
    c = ls_step_colour(ls, st, k, t);
    if (st->blend && t < st->blend)
        c = cx_mix(prev ? ls_step_colour(ls, prev, k, prev->ms) : 0u, c, (int)(t * 256u / st->blend));
    return c;
}

/* light k's colour `el` ms into show `si` (0xRRGGBB), or LS_GAME: the game's own lights there */
static unsigned ls_colour(const ls_t *ls, int si, int k, unsigned long el)
{
    const ls_show_t *s;
    const ls_light_t *l;
    unsigned t;
    int over, i, lane;
    if (si < 0 || si >= ls->ns || k < 0 || k >= ls->nl) return LS_GAME;
    s = &ls->S[si]; l = &ls->L[k];
    lane = l->side > 0 && s->split[l->lane] ? l->lane + 2 : l->lane;
    i = ls_lane_at(s, lane, el, &t, &over);
    if (i < 0 || over) return LS_GAME;
    return ls_blend(ls, &s->st[lane][i], i ? &s->st[lane][i - 1] : NULL, k, t);
}

/* the show is over on every lane (not looping): the game has all its lights back */
static int ls_done(const ls_t *ls, int si, unsigned long el)
{
    unsigned t;
    int over, lane, live = 0;
    if (si < 0 || si >= ls->ns) return 1;
    for (lane = 0; lane < 4; lane++)
        if ((lane < 2 || ls->S[si].split[lane - 2]) && ls_lane_at(&ls->S[si], lane, el, &t, &over) >= 0 && !over) live = 1;
    return !live;
}
#endif
