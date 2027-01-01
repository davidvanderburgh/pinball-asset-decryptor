/* aaiw_captions.h - captions (PAD-2489) on Alice's Adventures in Wonderland: a callout's words are on the screen while
 * it plays.  Included by padrules_aaiw.c after its drawing calls.
 *
 * The game loads each sound by its file's name (Mix_LoadWAV) and starts it with Mix_PlayChannel: both pass through here,
 * so a chunk is known by its file.  Nothing here uses a place in the program.  The words are at the end of this library,
 * put there by mkaaiwmodes.py: "<the end of the game's path, lower case>\t<ms>[,<when each word is said>...]\t<words>" a line
 * (core/captions.py), sorted.  The times are left out of a build whose words come a line at a time (PAD-2578).  The game has no settings page of ours: words in the library are the switch. */
#include "../jjp_emu/cap_words.h"        /* from tools/padvm, where padrules.h is */
#define AC_QUIET 150                     /* ms its channel is quiet before the callout is over */
#define AC_LINES 48
#define AC_FOOT(h) ((h) * 460 / 768)        /* above the game's score bar */

struct ac_tail { uint64_t at, len; char mark[8]; };          /* right before struct aw_tail */
struct ac_line { const char *key, *words, *due; int ms; };
static struct { const void *chunk; int line; } *ac_loaded;   /* the loaded sounds: a hash by address */
static struct ac_line *ac_l;
static int ac_n, ac_room, ac_used;
static struct { int line, ch, serial; const void *chunk; uint32_t t0, seen; } ac = {.line = -1};
static pthread_mutex_t ac_lock = PTHREAD_MUTEX_INITIALIZER;
static int (*ac_playing)(int);
static void *(*ac_chunk)(int);

static void ac_read(int fd, uint64_t end)                    /* end: where the library's own tail starts */
{
    struct ac_tail t;
    char *m, *p, *nl, *ms, *w;
    int room = 0;
    if (end < sizeof t || pread(fd, &t, sizeof t, (off_t)(end - sizeof t)) != (ssize_t)sizeof t || memcmp(t.mark, "PADCAPTN", 8) ||
        !t.len || t.len > end || t.at > end - t.len || !(m = malloc((size_t)t.len + 1))) return;
    if (pread(fd, m, (size_t)t.len, (off_t)t.at) != (ssize_t)t.len) { free(m); return; }
    m[t.len] = 0;                                            /* kept: the lines are in it */
    for (p = m; p && *p; p = nl) {
        if ((nl = strchr(p, '\n'))) *nl++ = 0;
        if (*p == '#' || !(ms = strchr(p, '\t')) || !(w = strchr(ms + 1, '\t'))) continue;
        *ms++ = 0; *w++ = 0;
        if (!*p || !*w) continue;
        if (ac_n == room) {
            struct ac_line *more = realloc(ac_l, (size_t)(room = room ? room * 2 : 256) * sizeof *more);
            if (!more) break;
            ac_l = more;
        }
        ac_l[ac_n++] = (struct ac_line){p, w, ms, atoi(ms)};
    }
}

static int ac_find(const char *path)                         /* the line whose key is the end of the game's path */
{
    char low[600];
    size_t n = 0;
    const char *s;
    for (; path[n] && n < sizeof low - 1; n++) low[n] = (char)(path[n] >= 'A' && path[n] <= 'Z' ? path[n] + 32 : path[n]);
    low[n] = 0;
    for (s = low; s; s = strchr(s, '/')) {
        int a = 0, b = ac_n;
        if (*s == '/') s++;
        while (a < b) {
            int k = (a + b) / 2, d = strcmp(ac_l[k].key, s);
            if (!d) return k;
            if (d < 0) a = k + 1; else b = k;
        }
    }
    return -1;
}

static int ac_at(const void *chunk)
{
    unsigned h = (unsigned)(((uintptr_t)chunk >> 4) * 2654435761u) % (unsigned)ac_room;
    while (ac_loaded[h].chunk && ac_loaded[h].chunk != chunk) h = (h + 1) % (unsigned)ac_room;
    return (int)h;
}

static void ac_wav(const void *chunk, const char *path)
{
    int k, line = ac_find(path);
    if (ac_used * 2 >= ac_room) {
        __typeof__(ac_loaded) was = ac_loaded, more = calloc((size_t)(ac_room ? ac_room * 2 : 1024), sizeof *more);
        int had = ac_room;
        if (!more) return;
        ac_loaded = more;
        ac_room = had ? had * 2 : 1024;
        for (k = 0; k < had; k++) if (was[k].chunk) ac_loaded[ac_at(was[k].chunk)] = was[k];
        free(was);
    }
    k = ac_at(chunk);
    if (!ac_loaded[k].chunk) {
        if (line < 0) return;
        ac_loaded[k].chunk = chunk;
        ac_used++;
    }
    ac_loaded[k].line = line;                                /* an address used again is the new sound's */
}

__attribute__((visibility("default"))) void *Mix_LoadWAV(const char *path)
{
    static void *(*next)(const char *);
    void *chunk;
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "Mix_LoadWAV");
    chunk = next ? next(path) : 0;
    if (chunk && path) af_loaded(chunk, path);               /* PAD-2755 */
    if (ac_n && chunk && path) {
        pthread_mutex_lock(&ac_lock);
        ac_wav(chunk, path);
        pthread_mutex_unlock(&ac_lock);
    }
    return chunk;
}

__attribute__((visibility("default"))) int Mix_PlayChannel(int channel, void *chunk, int loops)
{
    static int (*next)(int, void *, int);
    char say[240];
    int ch, line = -1;
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "Mix_PlayChannel");
    ch = next ? next(channel, chunk, loops) : -1;
    if (ch >= 0) af_played(chunk);
    if (!ac_n || ch < 0 || !chunk) return ch;
    pthread_mutex_lock(&ac_lock);
    if (ac_room) {
        int k = ac_at(chunk);
        line = ac_loaded[k].chunk ? ac_loaded[k].line : -1;
    }
    if (line >= 0) {                                         /* its words take the last one's place */
        ac.line = line; ac.ch = ch; ac.chunk = chunk;
        ac.t0 = ac.seen = aw_mono();
        ac.serial++;
    }
    pthread_mutex_unlock(&ac_lock);
    if (line >= 0) {
        snprintf(say, sizeof say, "AAIW: captions: %s: %.120s", ac_l[line].key, ac_l[line].words);
        aw_log(say);
    }
    return ch;
}

/* the words, two lines a page at the bottom of the game's picture; a longer callout's pages turn as their
 * first word is said, or are shared out by their letters */
static void ac_draw(void *r)
{
    static const struct colour white = {255, 255, 255, 255};
    static void *font, *ours;
    static struct { void *pic; int w, h, letters, cut, cut_w; } row[AC_LINES];   /* cut_w: how wide its first `cut` words are */
    static int serial, n, letters, told, timed;
    static unsigned due[CW_MAX];
    static char words[1200], *text[AC_LINES];
    struct rect box, at;
    uint8_t c[4];
    uint32_t t, gone = 0;
    int w = 0, h = 0, line, now_serial, blend = 0, k, i, first = 0, said = 0, step, pad, wide = 0;
    if (!ac_n || (ours && ours != r) || sdl.size(r, &w, &h) || w < 1000 || sdl.get_target(r) || !sdl.started()) return;
    if (!font) {
        if (ours) return;
        ours = r;
        font = sdl.open_font(AAIW_FONT, h * 52 / 768);
        *(void **)&ac_playing = dlsym(RTLD_DEFAULT, "Mix_Playing");
        *(void **)&ac_chunk = dlsym(RTLD_DEFAULT, "Mix_GetChunk");
        if (!font) { aw_log("AAIW: captions: the game's font could not be opened: they stay off"); return; }
    }
    if (!told) {
        told = 1;
        snprintf(words, sizeof words, "AAIW: captions: on, %d callouts have words", ac_n);
        aw_log(words);
    }
    pthread_mutex_lock(&ac_lock);
    t = aw_mono();
    if (ac.line >= 0) {
        if (!ac_playing || (ac_playing(ac.ch) && (!ac_chunk || ac_chunk(ac.ch) == ac.chunk))) ac.seen = t;
        if (t - ac.seen > AC_QUIET || t - ac.t0 > (uint32_t)ac_l[ac.line].ms + AC_QUIET) ac.line = -1;
    }
    line = ac.line; now_serial = ac.serial; t -= ac.t0;
    pthread_mutex_unlock(&ac_lock);
    if (line < 0) return;
    if (serial != now_serial) {                              /* new words: one picture a line, as wide as fits */
        char *p = words, *start = words, *sp = 0;
        for (i = 0; i < n; i++) if (row[i].pic) sdl.drop_texture(row[i].pic);
        serial = now_serial;
        n = letters = 0;
        snprintf(words, sizeof words, "%s", ac_l[line].words);
        timed = cw_times(ac_l[line].due, ac_l[line].words, due);
        for (; n < AC_LINES; p++) {
            char end = *p;
            int tw = 0, th = 0;
            void *flat, *pic;
            if (end && end != ' ') continue;
            *p = 0;
            text[n] = start;
            if (*start && (flat = sdl.render(font, start, white))) {
                pic = sdl.texture(r, flat);
                sdl.drop_surface(flat);
                if (pic) sdl.query(pic, 0, 0, &tw, &th);
                if (tw > w * 88 / 100 && sp) {               /* this word goes on the next line */
                    if (pic) sdl.drop_texture(pic);
                    *sp = 0;
                    start = sp + 1;
                    n++;
                    *p = end;
                    sp = 0;
                    p--;                                     /* the word again, as the new line's first */
                    if (n < AC_LINES) memset(&row[n], 0, sizeof row[n]);
                    continue;
                }
                if (sp && row[n].pic) sdl.drop_texture(row[n].pic);
                row[n].pic = pic; row[n].w = tw; row[n].h = th; row[n].letters = (int)strlen(start);
                row[n].cut = row[n].cut_w = 0;
            }
            if (!end) { n++; break; }
            *p = ' ';
            sp = p;
        }
        for (i = 0; i < n; i++) letters += row[i].letters;
    }
    if (!n || !letters) return;
    if (timed) first = cw_page(text, n, due, timed, t, &said);
    else for (i = 0; i + 2 < n; i += 2) {
        gone += (uint32_t)((uint64_t)ac_l[line].ms * (unsigned)(row[i].letters + row[i + 1].letters) / (unsigned)letters);
        if (t < gone) break;
        first = i + 2;
    }
    if (!timed) said = 1 << 20;
    if (!said) return;                                       /* nothing said yet: no empty box */
    k = n - first < 2 ? n - first : 2;
    for (step = i = 0; i < k; i++) {
        if (row[first + i].w > wide) wide = row[first + i].w;
        if (row[first + i].h > step) step = row[first + i].h;
    }
    if (wide > w * 94 / 100) wide = w * 94 / 100;
    pad = step / 5;
    box = (struct rect){(w - wide) / 2 - 2 * pad, AC_FOOT(h) - k * step - 2 * pad, wide + 4 * pad, k * step + 2 * pad};
    sdl.get_colour(r, &c[0], &c[1], &c[2], &c[3]);
    sdl.get_blend(r, &blend);
    sdl.set_blend(r, 1);
    sdl.set_colour(r, 0, 0, 0, 184);
    sdl.fill(r, &box);
    for (i = 0; i < k && said > 0; i++) {
        int words_in = cw_words(text[first + i]), show = said;
        said -= words_in;
        if (!row[first + i].pic) continue;
        at.w = row[first + i].w < wide ? row[first + i].w : wide;
        at.h = row[first + i].h; at.x = (w - at.w) / 2; at.y = box.y + pad + i * step;
        if (show >= words_in) { sdl.copy(r, row[first + i].pic, 0, &at); continue; }
        if (row[first + i].cut != show) {                    /* the line's own picture, cut after the last word said */
            char *cut = text[first + i] + cw_cut(text[first + i], show), was = *cut;
            void *flat, *pic;
            int cw = 0;
            *cut = 0;
            if ((flat = sdl.render(font, text[first + i], white))) {
                pic = sdl.texture(r, flat);
                sdl.drop_surface(flat);
                if (pic) { sdl.query(pic, 0, 0, &cw, 0); sdl.drop_texture(pic); }
            }
            *cut = was;
            row[first + i].cut = show; row[first + i].cut_w = cw < row[first + i].w ? cw : row[first + i].w;
        }
        {
            struct rect from = {0, 0, row[first + i].cut_w, row[first + i].h};
            at.w = (int)((int64_t)at.w * from.w / (row[first + i].w ? row[first + i].w : 1));
            sdl.copy(r, row[first + i].pic, &from, &at);
        }
    }
    sdl.set_blend(r, blend);
    sdl.set_colour(r, c[0], c[1], c[2], c[3]);
}
