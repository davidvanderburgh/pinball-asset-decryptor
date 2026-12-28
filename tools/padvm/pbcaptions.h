/* PAD-2489: captions on Pinball Brothers: a callout's words are on the screen while it plays.  Included by pbmodes.h
 * after the screen's text code.
 *
 * pinprog plays the callouts: Mix_LoadWAV_RW (pbsounds.h) tells which chunk is which file, Mix_PlayChannelTimed says it
 * starts, Mix_Playing when it is over.  The words go to vidprog through the shared memory, which draws them last.
 * captions.cfg, beside padmodes.cfg: "<the end of the game's path, lower case>\t<ms>[,<when each word is said>...]\t<words>" a line (core/captions.py).
 * The rows are the settings page's own kind (setrow, PAD-2367) with these ids; the look's are the shared grammar's. */
#include "../jjp_emu/cap_words.h"           /* PAD-2578: word by word */
#define CAP_QUIET 0.15                      /* the callout is over once its channel is quiet this long */
#define CAP_LINES 64
typedef struct { char *key, *words, *due; int ms; } cap_line_t;
typedef struct { void *chunk; int line; } cap_loaded_t;
static struct {
    int loaded, n, nslot;                  /* the lines; slot: a hash of them, line + 1 */
    cap_line_t *l;
    int *slot;
    cap_loaded_t *ld;                       /* the game's loaded sounds that have words: a hash by address */
    int nld, room;
    int now, ch;                           /* the line on the screen, -1 none, and its channel */
    double t0, seen;
} CAPS = {.now = -1};

static int cap_row(const char *id)          /* a row's value, -1 no such row */
{
    for (int i = 0; i < MS.n; i++) if (!strcmp(MS.r[i].id, id)) return MS.r[i].i;
    return -1;
}

static unsigned cap_hash(const char *s)
{
    unsigned h = 2166136261u;
    for (; *s; s++) h = (h ^ (uint8_t)*s) * 16777619u;
    return h;
}

static int cap_get(const char *key)
{
    if (!CAPS.nslot) return -1;
    for (unsigned h = cap_hash(key) % CAPS.nslot;; h = (h + 1) % CAPS.nslot) {
        int k = CAPS.slot[h];
        if (!k) return -1;
        if (!strcmp(CAPS.l[k - 1].key, key)) return k - 1;
    }
}

static void cap_read(void)
{
    char p[700], *ln = NULL;
    size_t cap = 0;
    ssize_t got;
    const char *d = getenv("PADVM_DIR");
    CAPS.loaded = 1;
    if (!d || !*d) return;
    snprintf(p, sizeof p, "%s/captions.cfg", d);
    FILE *f = fopen(p, "r");
    if (!f) return;
    int room = 0;
    while ((got = getline(&ln, &cap, f)) > 0) {
        while (got && (ln[got - 1] == '\n' || ln[got - 1] == '\r')) ln[--got] = 0;
        char *ms = strchr(ln, '\t'), *w = ms ? strchr(ms + 1, '\t') : NULL;
        if (!w || ln[0] == '#') continue;
        *ms++ = 0; *w++ = 0;
        if (!ln[0] || !*w) continue;
        if (CAPS.n == room) {
            cap_line_t *more = realloc(CAPS.l, (room = room ? room * 2 : 512) * sizeof *more);
            if (!more) break;
            CAPS.l = more;
        }
        cap_line_t *l = &CAPS.l[CAPS.n];
        l->key = strdup(ln); l->words = strdup(w); l->ms = atoi(ms); l->due = strdup(ms);
        if (!l->key || !l->words || !l->due) break;
        CAPS.n++;
    }
    free(ln);
    fclose(f);
    int slots = CAPS.n * 2 + 1;
    if (!CAPS.n || !(CAPS.slot = calloc(slots, sizeof *CAPS.slot))) { CAPS.n = 0; return; }
    CAPS.nslot = slots;
    for (int i = 0; i < CAPS.n; i++) {
        unsigned h = cap_hash(CAPS.l[i].key) % slots;
        while (CAPS.slot[h]) h = (h + 1) % slots;
        CAPS.slot[h] = i + 1;
    }
}

/* the line whose key is the end of the game's path */
static int cap_find(const char *path)
{
    char low[700];
    size_t n = 0;
    for (; path[n] && n < sizeof low - 1; n++)
        low[n] = path[n] == '\\' ? '/' : path[n] >= 'A' && path[n] <= 'Z' ? path[n] + 32 : path[n];
    low[n] = 0;
    for (const char *s = low; s; s = strchr(s, '/')) {
        if (*s == '/') s++;
        int k = cap_get(s);
        if (k >= 0) return k;
    }
    return -1;
}

static int cap_at(void *chunk)              /* its place in the hash of loaded sounds, or the free one it would have */
{
    unsigned h = (unsigned)(((uintptr_t)chunk >> 4) * 2654435761u) % CAPS.room;
    while (CAPS.ld[h].chunk && CAPS.ld[h].chunk != chunk) h = (h + 1) % CAPS.room;
    return (int)h;
}

/* the game loaded *path* (Mix_LoadWAV_RW) */
static void cap_wav(void *chunk, const char *path)
{
    if (!CAPS.loaded) cap_read();
    if (!CAPS.n || !chunk || !path) return;
    int line = cap_find(path);
    if (line < 0 && !CAPS.room) return;
    if (CAPS.nld * 2 >= CAPS.room) {
        cap_loaded_t *was = CAPS.ld, *wider = calloc(CAPS.room ? CAPS.room * 2 : 2048, sizeof *wider);
        int had = CAPS.room;
        if (!wider) return;
        CAPS.ld = wider;
        CAPS.room = had ? had * 2 : 2048;
        for (int i = 0; i < had; i++) if (was[i].chunk) CAPS.ld[cap_at(was[i].chunk)] = was[i];
        free(was);
    }
    int k = cap_at(chunk);
    if (!CAPS.ld[k].chunk) {
        if (line < 0) return;
        CAPS.ld[k].chunk = chunk;
        CAPS.nld++;
    }
    CAPS.ld[k].line = line;                  /* an address used again is the new sound's */
}

static void cap_clear(void)
{
    if (CAPS.now < 0) return;
    CAPS.now = -1;
    PM.sh->cc_on = 0;
    PM.sh->seq++;
}

/* one of the game's sounds starts on channel *ch* (Mix_PlayChannelTimed): its words take the last one's place */
static void cap_play(void *chunk, int ch)
{
    if (!PM.on || !PM.sh || !CAPS.room || !chunk || cap_row("captions") != 1) return;
    int k = cap_at(chunk), line = CAPS.ld[k].chunk ? CAPS.ld[k].line : -1;
    if (line < 0) return;
    static const char *const id[4] = {"capsize", "capplace", "capcolor", "capback"};
    static const int dflt[4] = {1, 0, 0, 1};
    PM.sh->cc_on = 0;
    for (int i = 0; i < 4; i++) { int v = cap_row(id[i]); PM.sh->cc_look[i] = v < 0 ? dflt[i] : v; }
    PM.sh->cc_by_word = cap_row("capwords") != 0;
    PM.sh->cc_timed = cw_times(CAPS.l[line].due, CAPS.l[line].words, (unsigned *)PM.sh->cc_due);
    CAPS.now = line;
    CAPS.ch = ch;
    CAPS.t0 = CAPS.seen = now_s();
    snprintf(PM.sh->cc_words, sizeof PM.sh->cc_words, "%s", CAPS.l[line].words);
    PM.sh->cc_t0 = CAPS.t0;
    PM.sh->cc_ms = CAPS.l[line].ms;
    PM.sh->cc_serial++;
    __sync_synchronize();
    PM.sh->cc_on = 1;
    PM.sh->seq++;
    say("captions: %s: %.80s", CAPS.l[line].key, CAPS.l[line].words);
}

static void cap_tick(void)
{
    static int (*playing)(int);
    static int told;
    if (!told) {
        told = 1;
        int row = cap_row("captions");
        if (!CAPS.loaded) cap_read();
        if (row >= 0) say("captions: the row is %s, %d callouts have words", row ? "On" : "Off", CAPS.n);
    }
    if (CAPS.now < 0) return;
    if (!playing) *(void **)&playing = dlsym(RTLD_DEFAULT, "Mix_Playing");
    double now = now_s();
    if (!playing || playing(CAPS.ch)) CAPS.seen = now;
    if (now - CAPS.seen > CAP_QUIET || now - CAPS.t0 > CAPS.l[CAPS.now].ms / 1000.0 + CAP_QUIET || cap_row("captions") != 1) cap_clear();
}

/* ------------------------------------------------------------------------------------------ vidprog: the screen */
static int cap_width(void *font, const char *s)
{
    static int (*size)(void *, const char *, int *, int *);
    int w = 0, h = 0;
    if (!size) *(void **)&size = dlsym(RTLD_DEFAULT, "TTF_SizeUTF8");
    if (size && !size(font, s, &w, &h)) return w;
    pm_color_t c = {255, 255, 255, 255};
    pm_surface_t *su = *s ? pt.Render(font, s, c) : NULL;
    if (su) { w = su->w; pt.FreeSurface(su); }
    return w;
}

static void cap_text(SDL_Renderer *r, void *font, const char *s, pm_color_t c, int x, int y, int edge)
{
    pm_surface_t *su = *s ? pt.Render(font, s, c) : NULL;
    if (!su) return;
    SDL_Texture *t = pt.FromSurface(r, su);
    rect_t d = {x, y, su->w, su->h};
    pt.FreeSurface(su);
    if (!t) return;
    for (int i = 0; i < (edge ? 9 : 1); i++) {                    /* an edge: the text at each place about its own */
        rect_t e = d;
        if (edge) { if (i == 4) continue; e.x += (i % 3 - 1) * edge; e.y += (i / 3 - 1) * edge; }
        sdl.RenderCopy(r, t, NULL, &e);
    }
    sdl.DestroyTexture(t);
}

/* the callout's words, two lines a page: a longer one's turn as their first word is said, or are shared out by their letters */
static void cap_draw(SDL_Renderer *r, int W, int H)
{
    static const int px[4] = {36, 44, 60, 76}, step[4] = {43, 52, 71, 90};     /* on a 768 px high screen */
    static const pm_color_t col[4] = {{255, 255, 255, 255}, {255, 230, 46, 255}, {77, 232, 255, 255}, {102, 242, 102, 255}};
    static char words[sizeof ((pm_shared_t *)0)->cc_words], *line[CAP_LINES];
    static uint32_t serial;
    static int n, was_w, was_h, letters;
    static void *font;
    static int look[4];
    if (serial != PM.sh->cc_serial || was_w != W || was_h != H) {
        serial = PM.sh->cc_serial; was_w = W; was_h = H;
        n = letters = 0;
        for (int i = 0; i < 4; i++) look[i] = PM.sh->cc_look[i] & 3;
        snprintf(words, sizeof words, "%s", PM.sh->cc_words);
        if (!(font = pm_line_font(px[look[0]] * H / 768))) return;
        for (char *w = words, *start = words, *sp = NULL; n < CAP_LINES; w++) {
            if (*w && *w != ' ') continue;
            char end = *w;
            *w = 0;
            if (sp && cap_width(font, start) > W * 88 / 100) {     /* this word goes on the next line */
                *sp = 0;
                line[n++] = start;
                start = sp + 1;
            }
            if (!end) { if (n < CAP_LINES) line[n++] = start; break; }
            *w = ' ';
            sp = w;
        }
        for (int i = 0; i < n; i++) letters += (int)strlen(line[i]);
    }
    if (!n || !font || !letters) return;
    double at = (now_s() - PM.sh->cc_t0) * 1000, gone = 0;
    int first = 0, said = 0, timed = PM.sh->cc_timed;
    if (timed > 0 && timed <= CW_MAX) first = cw_page(line, n, (const unsigned *)PM.sh->cc_due, timed, at, &said);
    else for (int i = 0; i + 2 < n; i += 2) {
        gone += (double)PM.sh->cc_ms * (strlen(line[i]) + strlen(line[i + 1])) / letters;
        if (at < gone) break;
        first = i + 2;
    }
    if (timed <= 0 || !PM.sh->cc_by_word) said = 1 << 20;
    if (!said) return;                                            /* nothing said yet: no empty box */
    int k = n - first < 2 ? n - first : 2, st = step[look[0]] * H / 768, wide = 0, pad = st / 4;
    for (int i = 0; i < k; i++) { int w = cap_width(font, line[first + i]); if (w > wide) wide = w; }
    int bh = k * st + 2 * pad, y = look[1] ? H * 4 / 100 : H - H * 4 / 100 - bh;
    if (look[3]) {
        rect_t box = {(W - wide) / 2 - 2 * pad, y, wide + 4 * pad, bh};
        pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
        pt.SetDrawColor(r, 0, 0, 0, look[3] == 1 ? 184 : 255);
        pt.FillRect(r, &box);
    }
    pm_color_t black = {0, 0, 0, 255};
    int edge = H / 360 > 2 ? H / 360 : 2;
    for (int i = 0; i < k && said > 0; i++) {
        char *l = line[first + i], *cut = l + cw_cut(l, said), was = *cut;
        int x = (W - cap_width(font, l)) / 2;                     /* the whole line's place, so no word moves as others come */
        said -= cw_words(l);
        *cut = 0;
        if (!look[3]) cap_text(r, font, l, black, x, y + pad + i * st, edge);
        cap_text(r, font, l, col[look[2]], x, y + pad + i * st, 0);
        *cut = was;
    }
}
