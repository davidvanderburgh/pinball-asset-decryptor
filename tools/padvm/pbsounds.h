/* PAD-2134: music modes and the other sound options on Pinball Brothers, in the game program (pinprog, role 1).
 *
 * The game plays through its own SDL_mixer (1.2) and loads every sound by its path: Mix_LoadWAV is the header's
 * Mix_LoadWAV_RW(SDL_RWFromFile(path, "rb"), 1), its songs Mix_LoadMUS(path). sounds.cfg (plugins/mode_sounds.py,
 * MODES.md "Music modes and sounds") keys a game sound by the end of that path, case ignored, as clips.cfg is. So
 * the swap is at the mixer, with no sound numbers: SDL_RWFromFile + Mix_LoadWAV_RW tell which chunk is which key,
 * Mix_PlayChannelTimed plays ours on the game's own channel in its place (the game's channel volume with it), and
 * pb_lights.h's Mix_LoadMUS / Mix_PlayMusic wraps do the same for its songs (pbs_mus_loaded, pbs_mus_play).
 *
 * The operator's rows (pbmodes.h's settings page): MUSIC MODE (the cfg's names; 1 is the game's own) and a MODE n
 * LOUDNESS each (-12..+12 dB), saved in pad_settings.cfg as music_mode and mloud<n>. Shots come from pm_edge (the
 * build turns each shot's switch and game mode into numbers: padmodes.cfg "sndshot"), the attract flipper sounds
 * from the flipper buttons' presses in attract, at most one every agap seconds. */

#include <limits.h>
#include <math.h>
#include <strings.h>

#define PS_MODES 8
#define PS_KEYS 256
#define PS_FILES 512
#define PS_LIST 17                      /* a turn list: the game's own and 16 files */
#define PS_SHOTS 32
#define PS_ATT 16
#define PS_JUKE 64
#define PS_LOADED 1024
#define PS_SAID 400                     /* the most swap lines in padvm.log */

typedef struct {
    char key[160];
    int song;                                                     /* a jukebox song's place (jpool) */
    int set[PS_MODES + 1];                                        /* music mode m's file, -1 none */
    int turn[PS_LIST], nturn, rnd;                                /* turn[0] -1: the game's own first */
    int mturn[PS_MODES + 1][PS_LIST], nmturn[PS_MODES + 1], mrnd[PS_MODES + 1];
    int pos[PS_MODES + 1], last[PS_MODES + 1];                    /* where a turn list is, per mode (0: turn) */
} ps_key_t;

static struct {
    int loaded, on;
    char dir[600];
    int n;                                                        /* the music modes, 1 the game's own (0, 1: no row) */
    char name[PS_MODES + 1][32];
    int mode, loud[PS_MODES + 1];                                 /* the operator's: 1..n, dB -12..12 */
    ps_key_t k[PS_KEYS];
    int nk;
    char file[PS_FILES][24];
    void *chunk[PS_FILES], *mus[PS_FILES];
    int nf;
    struct { int sw, g, f; char name[40]; } shot[PS_SHOTS];
    int nshot;
    int att[PS_ATT], natt, apos, agap;
    double att_at;
    volatile unsigned att_press;
    unsigned att_seen;
    struct { int f, w; } js[PS_JUKE];
    int njs, recent[5], nrecent;
    struct { void *p; int k, music; } ld[PS_LOADED];
    int nld;
    volatile uint16_t q[64];                                      /* shot hits, from pm_edge, any thread */
    volatile unsigned qh, qt;
    int said;
    double boost[64];                                             /* a channel ours plays louder on: the gain */
    int saved[64];                                                /* ... and the game's own volume of it */
    double mboost;                                                /* the music, the same */
    int msaved;
} PS;

static __thread const char *ps_path;                             /* SDL_RWFromFile's last path, and its stream */
static __thread void *ps_rw;
static __thread int ps_self;                                      /* our own load or play: not keyed */
static int pm_gm_running(int g);

static int ps_rows(void) { return PS.n >= 2 ? 1 + PS.n : 0; }

static int ps_file_at(const char *name)
{
    for (int i = 0; i < PS.nf; i++) if (!strcmp(PS.file[i], name)) return i;
    if (PS.nf >= PS_FILES || !*name || strlen(name) >= sizeof PS.file[0] || strstr(name, "..")) return -1;
    snprintf(PS.file[PS.nf], sizeof PS.file[0], "%s", name);
    return PS.nf++;
}

static int ps_key(const char *key)
{
    for (int i = 0; i < PS.nk; i++) if (!strcasecmp(PS.k[i].key, key)) return i;
    if (PS.nk >= PS_KEYS || !*key || strlen(key) >= sizeof PS.k[0].key) return -1;
    ps_key_t *k = &PS.k[PS.nk];
    snprintf(k->key, sizeof k->key, "%s", key);
    for (char *c = k->key; *c; c++) if (*c == '\\') *c = '/';
    for (int m = 0; m <= PS_MODES; m++) { k->set[m] = -1; k->pos[m] = -1; k->last[m] = -1; }
    return PS.nk++;
}

/* a turn list: the first (the game's own, or mode m's own file) then the files */
static int ps_list(int *out, int first, char **f, int n)
{
    int c = 0;
    out[c++] = first;
    for (int i = 0; i < n && c < PS_LIST; i++) { int x = ps_file_at(f[i]); if (x >= 0) out[c++] = x; }
    return c;
}

/* $PADVM_DIR/sounds.cfg, once, from the first use (the constructor's pm_init, or a mixer call before it) */
static void ps_load(void)
{
    if (PS.loaded) return;
    PS.loaded = 1;
    if (role != 1) return;                                        /* parity: the mixer is pinprog's, vidprog draws */
    const char *d = getenv("PADVM_DIR");
    if (!d || !*d) return;
    snprintf(PS.dir, sizeof PS.dir, "%s", d);
    char p[700];
    snprintf(p, sizeof p, "%s/sounds.cfg", d);
    FILE *fp = fopen(p, "r");
    if (!fp) return;
    PS.mode = 1;
    PS.apos = -1;
    srand((unsigned)time(NULL) ^ (unsigned)getpid());
    char *ln = NULL;
    size_t cap = 0;
    while (getline(&ln, &cap, fp) > 0) {
        char *nl = strpbrk(ln, "\r\n");
        if (nl) *nl = 0;
        if (!*ln || *ln == '#') continue;
        char *a[PS_LIST + 4];
        int n = 0;
        for (char *s = ln, *t; n < PS_LIST + 4; s = t + 1) {
            a[n++] = s;
            if (!(t = strchr(s, '\t'))) break;
            *t = 0;
        }
        const char *w = a[0];
        if (!strcmp(w, "modes") && n >= 3) {
            int c = atoi(a[1]);
            char *s = a[2];
            PS.n = 0;
            for (int i = 1; i <= PS_MODES && i <= c && s; i++) {
                char *bar = strchr(s, '|');
                if (bar) *bar = 0;
                snprintf(PS.name[i], sizeof PS.name[i], "%s", s);
                PS.n = i;
                s = bar ? bar + 1 : NULL;
            }
            for (int i = PS.n + 1; i <= c && i <= PS_MODES; i++) { snprintf(PS.name[i], sizeof PS.name[i], "Mode %d", i); PS.n = i; }
        } else if (!strcmp(w, "set") && n >= 4) {
            int m = atoi(a[1]), k = ps_key(a[2]);
            if (k >= 0 && m >= 2 && m <= PS_MODES) PS.k[k].set[m] = ps_file_at(a[3]);
        } else if (!strcmp(w, "turn") && n >= 3) {
            int k = ps_key(a[1]);
            if (k >= 0) PS.k[k].nturn = ps_list(PS.k[k].turn, -1, a + 2, n - 2);
        } else if (!strcmp(w, "random") && n >= 2) {
            int k = ps_key(a[1]);
            if (k >= 0) PS.k[k].rnd = 1;
        } else if (!strcmp(w, "mturn") && n >= 4) {
            int m = atoi(a[1]), k = ps_key(a[2]);
            if (k >= 0 && m >= 1 && m <= PS_MODES)                /* its first: mode m's own sound (set below, -2) */
                PS.k[k].nmturn[m] = ps_list(PS.k[k].mturn[m], -2, a + 3, n - 3);
        } else if (!strcmp(w, "mrandom") && n >= 3) {
            int m = atoi(a[1]), k = ps_key(a[2]);
            if (k >= 0 && m >= 1 && m <= PS_MODES) PS.k[k].mrnd[m] = 1;
        } else if (!strcmp(w, "attract") && n >= 2) {
            int f = ps_file_at(a[1]);
            if (f >= 0 && PS.natt < PS_ATT) PS.att[PS.natt++] = f;
        } else if (!strcmp(w, "agap") && n >= 2) PS.agap = atoi(a[1]) < 0 ? 0 : atoi(a[1]) > 60 ? 60 : atoi(a[1]);
        else if (!strcmp(w, "jpool") && n >= 3) {
            for (int i = 2; i < n; i++) { int k = ps_key(a[i]); if (k >= 0) PS.k[k].song = 1; }
        } else if (!strcmp(w, "jsong") && n >= 4 && PS.njs < PS_JUKE) {
            int f = ps_file_at(a[3]), wt = atoi(a[2]);
            if (f >= 0) { PS.js[PS.njs].f = f; PS.js[PS.njs].w = wt < 1 ? 1 : wt > 3 ? 3 : wt; PS.njs++; }
        }
        /* shot: the build's sndshot lines in padmodes.cfg carry it, with its switch's and game mode's numbers */
    }
    free(ln);
    fclose(fp);
    for (int m = 1; m <= PS_MODES; m++) PS.loud[m] = 0;
    PS.on = 1;
    if (PS.natt || PS.njs) PM.files = 1;                          /* our own channel, past the game's */
    say("sounds: %s: %d music mode%s, %d game sounds swapped, %d files, %d attract sounds every %d s or more, "
        "%d jukebox songs", p, PS.n < 1 ? 1 : PS.n, PS.n == 1 ? "" : "s", PS.nk, PS.nf, PS.natt, PS.agap, PS.njs);
}

static int pbs_wanted(const char *dir)
{
    char p[700];
    snprintf(p, sizeof p, "%s/sounds.cfg", dir);
    return access(p, R_OK) == 0;
}

/* padmodes.cfg "sndshot <switch> <t|m|-> <addr> <file> <switch name>": a shot, its game mode's place the game's */
static void pbs_cfg(const char *v)
{
    int sw = -1, off = 0;
    char kind[4] = "", addr[24] = "", file[32] = "";
    if (sscanf(v, "%d %3s %23s %31s %n", &sw, kind, addr, file, &off) < 4 || sw < 0 || sw > 255 || PS.nshot >= PS_SHOTS) return;
    ps_load();
    int f = ps_file_at(file);
    if (f < 0) return;
    PS.shot[PS.nshot].sw = sw;
    PS.shot[PS.nshot].f = f;
    PS.shot[PS.nshot].g = kind[0] == 't' || kind[0] == 'm' ? pm_gm_add(kind[0], strtoul(addr, NULL, 16)) : -1;
    snprintf(PS.shot[PS.nshot].name, sizeof PS.shot[0].name, "%s", off ? v + off : "");
    PS.nshot++;
    PM.files = 1;
}

/* is the game's path the key's: the key is its end, at a '/' */
static int ps_match(const char *path)
{
    if (!path || !PS.nk) return -1;
    char rp[PATH_MAX];
    const char *p = realpath(path, rp) ? rp : path;
    size_t n = strlen(p);
    for (int i = 0; i < PS.nk; i++) {
        size_t kl = strlen(PS.k[i].key);
        if (kl <= n && !strcasecmp(p + n - kl, PS.k[i].key) && (kl == n || p[n - kl - 1] == '/')) return i;
    }
    return -1;
}

static void ps_note(void *ptr, const char *path, int music)
{
    if (!ptr || PS.nld >= PS_LOADED) return;
    int k = ps_match(path);
    if (k < 0) return;
    for (int i = 0; i < PS.nld; i++) if (PS.ld[i].p == ptr) { PS.ld[i].k = k; PS.ld[i].music = music; return; }
    PS.ld[PS.nld].p = ptr; PS.ld[PS.nld].k = k; PS.ld[PS.nld].music = music; PS.nld++;
}

static int ps_of(void *ptr, int music)
{
    for (int i = 0; i < PS.nld; i++) if (PS.ld[i].p == ptr && PS.ld[i].music == music) return PS.ld[i].k;
    return -1;
}

/* one of a turn list: in turn, or at random (never the same twice in a row) */
static int ps_pick(const int *list, int n, int rnd, int *pos, int *last)
{
    if (n <= 0) return -1;
    int i;
    if (rnd) {
        i = rand() % n;
        if (n > 1 && i == *last) i = (i + 1 + rand() % (n - 1)) % n;
    } else i = (*pos + 1) % n;
    *pos = *last = i;
    return list[i];
}

/* the jukebox: weight 3 Common, 2 Normal, 1 Rare; none of the last five (fewer when there are not enough songs) */
static int ps_juke(void)
{
    if (!PS.njs) return -1;
    int keep = PS.njs - 1 < PS.nrecent ? PS.njs - 1 : PS.nrecent, total = 0;
    int ok[PS_JUKE];
    for (int i = 0; i < PS.njs; i++) {
        ok[i] = 1;
        for (int r = 0; r < keep; r++) if (PS.recent[r] == i) ok[i] = 0;
        if (ok[i]) total += PS.js[i].w;
    }
    if (total <= 0) return -1;
    int x = rand() % total, i = 0;
    for (; i < PS.njs; i++) if (ok[i] && (x -= PS.js[i].w) < 0) break;
    if (i >= PS.njs) return -1;
    memmove(PS.recent + 1, PS.recent, sizeof PS.recent - sizeof PS.recent[0]);
    PS.recent[0] = i;
    if (PS.nrecent < 5) PS.nrecent++;
    return PS.js[i].f;
}

/* what the key plays now, in the operator's music mode: a file of ours, or -1 the game's own */
static int ps_choose(int k)
{
    ps_key_t *x = &PS.k[k];
    int m = PS.n >= 2 ? PS.mode : 1;
    if (x->nmturn[m]) {
        int f = ps_pick(x->mturn[m], x->nmturn[m], x->mrnd[m], &x->pos[m], &x->last[m]);
        return f == -2 ? (m >= 2 ? x->set[m] : -1) : f;
    }
    if (m >= 2 && x->set[m] >= 0) return x->set[m];
    if (x->song && PS.njs) return ps_juke();
    if (x->nturn) return ps_pick(x->turn, x->nturn, x->rnd, &x->pos[0], &x->last[0]);
    return -1;
}

static double ps_gain(void)
{
    int m = PS.n >= 2 ? PS.mode : 1, db = PS.loud[m < 1 ? 1 : m];
    return db ? pow(10.0, db / 20.0) : 1.0;
}

static void ps_full(char *out, size_t n, int f) { snprintf(out, n, "%s/sounds/%s", PS.dir, PS.file[f]); }

static void *ps_chunk(int f)
{
    if (PS.chunk[f] || !pm_mix()) return PS.chunk[f];
    char p[700];
    ps_full(p, sizeof p, f);
    ps_self = 1;
    void *rw = mx.RWFromFile(p, "rb");
    PS.chunk[f] = rw ? mx.LoadWAV_RW(rw, 1) : NULL;
    ps_self = 0;
    if (!PS.chunk[f]) say("sounds: cannot load %s (%s)", p, mx.GetError());
    return PS.chunk[f];
}

static void ps_said(const char *key, int f)
{
    if (PS.said++ < PS_SAID)
        say("sounds: %s -> %s (music mode %d)", key, f >= 0 ? PS.file[f] : "the game's own", PS.n >= 2 ? PS.mode : 1);
}

/* the game's own volume, as the game set it (ours over it when louder) */
static int ps_clamp_vol(double v) { return v < 0 ? 0 : v > 128 ? 128 : (int)(v + 0.5); }

/* PAD-2367: a channel whose level is ours to work out (a louder sound of ours, or one game_sounds takes away): the
 * game's own level is kept from here on.  1 = it already was */
static int ps_owned(int ch)
{
    if (PS.boost[ch] > 0 || PX.cut[ch] > 0) return 1;
    if (!ps_real_vol) *(void **)&ps_real_vol = dlsym(RTLD_NEXT, "Mix_Volume");
    if (ps_real_vol) PS.saved[ch] = pq_vol(ch, -1);
    return 0;
}

static void ps_level(int ch)
{
    if (ps_real_vol) pq_vol(ch, ps_clamp_vol(PS.saved[ch] * (PS.boost[ch] > 0 ? PS.boost[ch] : 1) * (1 - PX.cut[ch])));
}

static void ps_put_music(void)
{
    static int was = -1;
    if (PX.share < 0 && (PX.heard & PX_SPEECH) && was < 0) return;             /* no mode has a say: the game's own */
    if (!ps_real_vmus) *(void **)&ps_real_vmus = dlsym(RTLD_NEXT, "Mix_VolumeMusic");
    if (!ps_real_vmus) return;
    int v = ps_clamp_vol(px_music(now_s()) * (PS.mboost > 0 ? PS.mboost : 1));
    if (v != was) pq_vmus(v);
    was = PX.share < 0 && (PX.heard & PX_SPEECH) ? -1 : v;
}

HOOK void *SDL_RWFromFile(const char *file, const char *mode)
{
    static void *(*real)(const char *, const char *);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "SDL_RWFromFile");
    void *rw = real ? real(file, mode) : NULL;
    if (role == 1 && !ps_self) { ps_path = file; ps_rw = rw; }
    return rw;
}

HOOK void *Mix_LoadWAV_RW(void *src, int freesrc)
{
    static void *(*real)(void *, int);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "Mix_LoadWAV_RW");
    void *c = real ? real(src, freesrc) : NULL;
    if (role == 1 && !ps_self && c && src && src == ps_rw) {
        ps_load();
        if (PS.on) ps_note(c, ps_path, 0);
        pbf_wav(c, ps_path);                                      /* PAD-2529 */
        cap_wav(c, ps_path);                                       /* PAD-2489 */
    }
    if (src == ps_rw) ps_rw = NULL, ps_path = NULL;
    return c;
}

HOOK int Mix_Volume(int ch, int vol)
{
    if (!ps_real_vol) *(void **)&ps_real_vol = dlsym(RTLD_NEXT, "Mix_Volume");
    if (!ps_real_vol) return 0;
    if (role != 1 || ch < 0 || ch >= 64 || (PS.boost[ch] <= 0 && PX.cut[ch] <= 0)) {
        if (ch < 0 && vol >= 0) memset(PS.boost, 0, sizeof PS.boost);   /* every channel: the game's level again */
        int r = pq_vol(ch, vol);
        if (role == 1 && ch < 0 && vol >= 0)
            for (int c = 1; c <= 2; c++) if (PX.cut[c] > 0) { PS.saved[c] = vol; ps_level(c); }       /* PAD-2367 */
        return r;
    }
    int was = PS.saved[ch];
    if (vol >= 0) { PS.saved[ch] = vol; ps_level(ch); }
    return was;
}

HOOK int Mix_VolumeMusic(int vol)
{
    if (!ps_real_vmus) *(void **)&ps_real_vmus = dlsym(RTLD_NEXT, "Mix_VolumeMusic");
    if (!ps_real_vmus) return 0;
    if (role == 1 && vol >= 0) px_music_set(vol);                 /* PAD-2367 */
    int mine = PX.share >= 0 || !(PX.heard & PX_SPEECH);
    if (role != 1 || (PS.mboost <= 0 && !mine)) return pq_vmus(vol);
    int was = mine ? PX.vmus : PS.msaved;
    if (vol >= 0) {
        PS.msaved = vol;
        pq_vmus(ps_clamp_vol((mine ? px_music(now_s()) : vol) * (PS.mboost > 0 ? PS.mboost : 1)));
    }
    return was;
}

HOOK int Mix_PlayChannelTimed(int ch, void *chunk, int loops, int ticks)
{
    static int (*real)(int, void *, int, int);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "Mix_PlayChannelTimed");
    if (!real) return -1;
    if (role != 1 || ps_self) return real(ch, chunk, loops, ticks);
    int k = PS.on && chunk ? ps_of(chunk, 0) : -1, f = k >= 0 ? ps_choose(k) : -1;
    void *ours = f >= 0 ? ps_chunk(f) : NULL;
    int got = real(ch, ours ? ours : chunk, loops, ticks);
    if (got >= 0) pbf_play(chunk);                                /* PAD-2529 */
    if (got >= 0) cap_play(chunk, got);                            /* PAD-2489 */
    if (got >= 0 && got < 64) {
        if (!ps_real_vol) *(void **)&ps_real_vol = dlsym(RTLD_NEXT, "Mix_Volume");
        if (PS.boost[got] > 0 && ps_real_vol) { PS.boost[got] = 0; ps_level(got); }
        double g = ours ? ps_gain() : 1.0;
        if (g != 1.0 && ps_real_vol) { ps_owned(got); PS.boost[got] = g; ps_level(got); }
        px_started(got);                                          /* PAD-2367 */
    }
    if (k >= 0) ps_said(PS.k[k].key, ours ? f : -1);              /* a key sounds.cfg names: what played for it */
    return got;
}

/* pb_lights.h's Mix_LoadMUS wrap: which song this music is */
static void pbs_mus_loaded(void *m, const char *file)
{
    if (role != 1 || ps_self || !m) return;
    ps_load();
    if (PS.on) ps_note(m, file, 1);
}

/* pb_lights.h's Mix_PlayMusic wrap, before the play: the music to play in its place (or m itself) */
static int pbs_now = -1, pbs_now_m = 1;           /* PAD-2639: the file of ours the music plays (-1: none), its music mode */
static void *pbs_mus_play(void *m)
{
    pbs_now = -1;
    if (role != 1 || !PS.on || !m) return m;
    if (!ps_real_vmus) *(void **)&ps_real_vmus = dlsym(RTLD_NEXT, "Mix_VolumeMusic");
    if (PS.mboost > 0 && ps_real_vmus) { pq_vmus(PS.msaved); PS.mboost = 0; }   /* the game's level again */
    int k = ps_of(m, 1), f = k >= 0 ? ps_choose(k) : -1;
    if (f < 0) { if (k >= 0 && (PS.k[k].nturn || PS.k[k].song)) ps_said(PS.k[k].key, -1); return m; }
    if (!PS.mus[f]) {
        static void *(*load)(const char *);
        if (!load) *(void **)&load = dlsym(RTLD_NEXT, "Mix_LoadMUS");
        char p[700];
        ps_full(p, sizeof p, f);
        PS.mus[f] = load ? load(p) : NULL;
        if (!PS.mus[f]) { say("sounds: cannot load the music %s", p); return m; }
    }
    double g = ps_gain();
    if (g != 1.0 && ps_real_vmus) { PS.msaved = pq_vmus(-1); PS.mboost = g; pq_vmus(ps_clamp_vol(PS.msaved * g)); }
    ps_said(PS.k[k].key, f);
    pbs_now = f; pbs_now_m = PS.n >= 2 ? PS.mode : 1;
    return PS.mus[f];
}
/* the light shows ask: the file (its name in sounds/) the music plays, NULL for the game's own; *m its music mode */
static const char *pbs_mus_file(int *m) { *m = pbs_now_m; return pbs_now >= 0 ? PS.file[pbs_now] : NULL; }

/* a file of ours on our own channel (shots, attract), at the game's effects' volume */
static void ps_play_own(int f, const char *what)
{
    if (!pm_mix()) return;
    int ch = pm_channel();
    void *c = ch >= 0 ? ps_chunk(f) : NULL;
    if (!c) { say("sounds: %s: no mixer channel or file for %s", what, PS.file[f]); return; }
    mx.Volume(ch, ps_clamp_vol(mx.Volume(2, -1) * ps_gain()));
    ps_self = 1;
    mx.PlayChannelTimed(ch, c, 0, -1);
    ps_self = 0;
    ps_said(what, f);
}

/* from pm_edge, any thread: a shot hit, a flipper press for the attract sounds */
static void pbs_edge(int sw, int on)
{
    if (!on || !PS.on) return;
    if (PS.natt && (sw == PL.btn[0] || sw == PL.btn[1])) PS.att_press++;
    for (int i = 0; i < PS.nshot; i++)
        if (PS.shot[i].sw == sw && PS.qt - PS.qh < 64) { PS.q[PS.qt % 64] = (uint16_t)i; PS.qt++; }
}

/* each tick, the game program: shots and attract sounds play, from here */
static void pbs_tick(int in_game)
{
    if (!PS.on) return;
    while (PS.qh != PS.qt) {
        int i = PS.q[PS.qh % 64];
        PS.qh++;
        if (!in_game || (PS.shot[i].g >= 0 && !pm_gm_running(PS.shot[i].g))) continue;
        char w[64];
        snprintf(w, sizeof w, "shot %s", PS.shot[i].name);
        ps_play_own(PS.shot[i].f, w);
    }
    if (PS.att_press != PS.att_seen) {
        PS.att_seen = PS.att_press;
        double now = now_s();
        if (!in_game && !PL.open && PB.menu_i < 0 && now >= PA.away_until && now - PS.att_at >= PS.agap) {
            PS.att_at = now;
            PS.apos = (PS.apos + 1) % PS.natt;
            ps_play_own(PS.att[PS.apos], "attract flipper");
        }
    }
}
