/* ---- captions (PAD-2489) ---------------------------------------------------------
 * title.cfg `captions = off | on [whole | by_word] [size] [place] [color] [background]` (MODES.md "Captions"): a callout's words are on
 * the screen while it plays.  mkjjpmodes.py parse_captions reads the same line, CAPTIONS_ROW and CAPTION_PARTS are the
 * rows here word for word.  captions.cfg, beside title.cfg, has the words: "<the end of the game's path, lower
 * case>\t<ms>[,<when each word is said>...]\t<words>" a line (core/captions.py; cap_words.h).
 *
 * jjpmodes.c's Allegro calls say which sample or stream is which file as the game loads it, and when one starts
 * (sg_start, after its mute check).  Godfather makes some from memory: those are found by the SoundEffect (se_<name>)
 * holding that memory, at their first start.  The words are drawn last, just before the flip. */

#include "cap_words.h"                                        /* PAD-2578: word by word */
enum { CL_WORDS, CL_SIZE, CL_PLACE, CL_COLOR, CL_BACK, CL_N };
#define CAP_SAID ((void *)1)                                  /* a voice that is gone, its line said */
#define CAP_QUIET 150                       /* ms: the callout is over once its voice is quiet this long */
#define CAP_LINES 64
typedef struct { char *key, *words, *due; int ms; } cap_line_t;
typedef struct { void *p, *mem; int line; } cap_snd_t;       /* a loaded sample or stream; line -2: ask its memory */
static int cap_on, cap_look[CL_N] = { 1, 1, 0, 0, 1 };       /* title.cfg: words, size, place, color, background */
static cap_line_t *cap_l;
static int cap_n, *cap_slot, cap_nslot, cap_seen_n;          /* slot: a hash of the lines, line + 1 */
static cap_snd_t *cap_snd;
static int cap_nsnd, cap_room;                               /* a hash by address */
static pthread_mutex_t cap_mu = PTHREAD_MUTEX_INITIALIZER;   /* under mu and sg's; nothing else is taken inside it */
static void *cap_v;                                          /* the voice whose words are up */
static int cap_stream, cap_now = -1;
static unsigned cap_serial;
static long cap_t0, cap_heard;
static volatile int cap_row_on;
static const char *const cap_words[CL_N][4] = { { "whole", "by_word" }, { "small", "medium", "large", "extra_large" }, { "bottom", "top" },
    { "white", "yellow", "cyan", "green" }, { "outline", "see_through", "solid" } };
static const char *const cap_names[CL_N][4] = { { "Off", "On" }, { "Small", "Medium", "Large", "Extra Large" }, { "Bottom", "Top" },
    { "White", "Yellow", "Cyan", "Green" }, { "None", "See-through", "Solid" } };
static const char *const cap_rowkey[CL_N] = { "capwords", "capsize", "capplace", "capcolor", "capback" };

static void cap_cfg(const char *v)
{
    char b[160]; snprintf(b, sizeof b, "%s", v);
    for (char *p = b; *p; p++) *p = *p == '-' ? '_' : (char)tolower((unsigned char)*p);
    int look[CL_N] = { 1, 1, 0, 0, 1 }, got[CL_N] = { 0 }, k = 0, on = 0;
    char *sv = NULL;
    for (char *w = strtok_r(b, " \t", &sv); w; w = strtok_r(NULL, " \t", &sv), k++) {
        if (!k) { on = !strcmp(w, "on") || !strcmp(w, "yes"); if (!on && strcmp(w, "off") && strcmp(w, "no")) goto bad; continue; }
        int f = 0;
        for (int p = 0; p < CL_N && !f; p++)
            for (int i = 0; i < 4 && cap_words[p][i]; i++)
                if (!strcmp(w, cap_words[p][i])) { if (got[p]++) goto bad; look[p] = i; f = 1; break; }
        if (!on || !f) goto bad;
    }
    cap_on = on; memcpy(cap_look, look, sizeof look);
    return;
bad:
    cap_on = 0;
    lg("title.cfg captions = %s: want on, then whole or by_word, a size, place, color or background; no captions", v);
}

/* ---- the words */
static unsigned cap_hash(const char *s) { unsigned h = 2166136261u; for (; *s; s++) h = (h ^ (unsigned char)*s) * 16777619u; return h; }
static int cap_get(const char *key)
{
    if (!cap_nslot) return -1;
    for (unsigned h = cap_hash(key) % cap_nslot;; h = (h + 1) % cap_nslot) {
        int k = cap_slot[h];
        if (!k) return -1;
        if (!strcmp(cap_l[k - 1].key, key)) return k - 1;
    }
}
/* the constructor: before the game loads a sound */
/* the callout's length out of "<ms>[,<a time for each word>...]"; num() takes nothing after a number */
static int cap_ms(const char *s)
{
    int v = 0;
    for (; *s >= '0' && *s <= '9' && v < 100000000; s++) v = v * 10 + (*s - '0');
    return v;
}
static void cap_early(const char *dir)
{
    char path[600]; snprintf(path, sizeof path, "%.500s/captions.cfg", dir);
    FILE *f = fopen(path, "rb");
    if (!f) return;
    fseek(f, 0, SEEK_END); long sz = ftell(f); rewind(f);
    char *b = sz > 0 && sz < 16 << 20 ? malloc((size_t)sz + 1) : NULL;
    if (b) { sz = (long)fread(b, 1, (size_t)sz, f); b[sz] = 0; }
    fclose(f);
    if (!b) return;
    int most = 1; for (char *p = b; *p; p++) most += *p == '\n';
    cap_l = calloc((size_t)most, sizeof *cap_l); cap_slot = calloc((size_t)most * 2 + 1, sizeof *cap_slot);
    if (!cap_l || !cap_slot) return;
    cap_nslot = most * 2 + 1;
    char *sv = NULL;
    for (char *s = strtok_r(b, "\r\n", &sv); s; s = strtok_r(NULL, "\r\n", &sv)) {
        char *t1 = strchr(s, '\t'), *t2 = t1 ? strchr(t1 + 1, '\t') : NULL;
        if (*s == '#' || !t2 || !t2[1]) continue;
        *t1 = *t2 = 0;
        if (cap_get(s) >= 0) continue;
        cap_l[cap_n].key = s; cap_l[cap_n].words = t2 + 1; cap_l[cap_n].ms = cap_ms(t1 + 1); cap_l[cap_n].due = t1 + 1;
        unsigned h = cap_hash(s) % cap_nslot;
        while (cap_slot[h]) h = (h + 1) % cap_nslot;
        cap_slot[h] = ++cap_n;
    }
}
/* the line of a path the game played: the line's own key is the end of it, after a '/' */
static int cap_of_path(const char *path)
{
    char b[512]; size_t n = strlen(path);
    if (!cap_n) return -1;
    if (n >= sizeof b) path += n - sizeof b + 1;
    snprintf(b, sizeof b, "%s", path);
    for (char *p = b; *p; p++) *p = *p == '\\' ? '/' : (char)tolower((unsigned char)*p);
    for (char *s = b; s; ) {
        int k = cap_get(s);
        if (k >= 0) return k;
        if ((s = strchr(s, '/'))) s++;
    }
    return -1;
}
/* the line of the game's sound *i* (se_<the file's name>), found once */
static int cap_of_se(int i)
{
    static int *at, n;
    if (n != nses) {
        free(at); n = 0;
        if (!(at = malloc((size_t)nses * sizeof *at))) return -1;
        n = nses;
        for (int j = 0; j < n; j++) at[j] = -2;
    }
    if (at[i] == -2) {
        at[i] = -1;
        for (int k = 0; k < cap_n && at[i] < 0; k++) {
            const char *s = strrchr(cap_l[k].key, '/'), *e; s = s ? s + 1 : cap_l[k].key;
            if (!(e = strrchr(s, '.'))) e = s + strlen(s);
            if (!strncasecmp(s, ses[i].name + 3, (size_t)(e - s)) && !ses[i].name[3 + (e - s)]) at[i] = k;
        }
    }
    return at[i];
}
static int cap_of_memory(const void *mem)
{
    for (int i = 0; mem && i < nses; i++)
        for (size_t o = 0; o + 8 <= ses[i].size; o += 8)
            if (*(void **)(ses[i].addr + o) == mem) return cap_of_se(i);
    return -1;
}
/* a voice has its own copy of the sample in some builds (Guns N' Roses): the audio they share says which it is */
static int cap_of_audio(void *smp)
{
    void *pcm = se_sample_off > 0 && se_is_loaded ? ps_data(smp) : NULL;
    for (int i = 0; pcm && i < nses; i++)
        if (cap_of_se(i) >= 0 && se_is_loaded((void *)ses[i].addr)
            && ps_data(*(void **)(ses[i].addr + (uintptr_t)se_sample_off)) == pcm) return cap_of_se(i);
    return -1;
}

/* ---- the game's sounds as it loads them */
static cap_snd_t *cap_find(void *p, int add)                  /* cap_mu held */
{
    if (add && cap_nsnd * 2 >= cap_room) {
        int room = cap_room ? cap_room * 2 : 4096, was = cap_room;
        cap_snd_t *old = cap_snd, *t = calloc((size_t)room, sizeof *t);
        if (!t) return NULL;
        cap_snd = t; cap_room = room; cap_nsnd = 0;
        for (int i = 0; i < was; i++) if (old[i].p && old[i].line != -1) { cap_snd_t *e = cap_find(old[i].p, 1); if (e) *e = old[i]; }
        free(old);
    }
    if (!cap_room) return NULL;
    for (size_t h = ((uintptr_t)p >> 4) * 2654435761u % (size_t)cap_room;; h = (h + 1) % (size_t)cap_room) {
        if (cap_snd[h].p == p) return &cap_snd[h];
        if (!cap_snd[h].p) { if (!add) return NULL; cap_snd[h].p = p; cap_snd[h].line = -1; cap_nsnd++; return &cap_snd[h]; }
    }
}
static void cap_loaded(void *p, const char *path, void *mem)
{
    if (!p || !cap_n) return;
    int k = path && *path ? cap_of_path(path) : -1;
    if (k < 0 && mem) k = -2;
    pthread_mutex_lock(&cap_mu);
    cap_snd_t *e = cap_find(p, k != -1);                      /* an address used again for another sound forgets the old one */
    if (e) { e->line = k; e->mem = mem; }
    pthread_mutex_unlock(&cap_mu);
}
/* whether the list of the game's sounds is needed */
static int cap_wants_sounds(void) { return cap_on && cap_n; }
static void cap_gone(void *p) { if (cap_n) cap_loaded(p, NULL, NULL); }

/* a voice of the game's starts, and nothing mutes it */
static void cap_start(void *v, int stream)
{
    if (!cap_row_on || !cap_n) return;
    void *p = stream ? v : sga.get_sample ? sga.get_sample(v) : NULL;
    if (!p) return;
    pthread_mutex_lock(&cap_mu);
    cap_snd_t *e = cap_find(p, 0);
    int k = e ? e->line : -1;
    if (k == -2 && lsh_ses_ready) k = e->line = cap_of_memory(e->mem);
    if (k == -1 && !stream && lsh_ses_ready) k = cap_of_audio(p);
    long t = now_ms();
    if (k >= 0 && !(cap_v == v && cap_now == k && t - cap_t0 < 400)) {    /* a stream starts as it is attached and again as it is set playing */
        cap_v = v; cap_stream = stream; cap_now = k; cap_t0 = cap_heard = t; cap_serial++;
        if (cap_seen_n < 400) { cap_seen_n++; lg("captions: %s: %s", cap_l[k].key, cap_l[k].words); }
    }
    pthread_mutex_unlock(&cap_mu);
}
/* The game stops a voice. Only this ends the words early: a voice that falls silent by itself has said its line, and on
 * an emulator with its sound off that is long before the line's own length is over. */
static void cap_stop(void *v)
{
    if (!cap_n || cap_v != v) return;
    pthread_mutex_lock(&cap_mu);
    if (cap_v == v && (cap_stream ? sga.stream_playing && sga.stream_playing(v) : sga.inst_playing && sga.inst_playing(v))) cap_v = NULL;
    pthread_mutex_unlock(&cap_mu);
}
/* before Allegro frees a voice: one still speaking is stopped with it. Its address may come back as another's, so it is
 * not looked at again: the words stay for the line's length. */
static void cap_forget(void *v)
{
    if (!cap_n) return;
    cap_stop(v);
    pthread_mutex_lock(&cap_mu);
    if (cap_v == v) cap_v = CAP_SAID;
    pthread_mutex_unlock(&cap_mu);
    cap_gone(v);
}

/* ---- the rows */
static void cap_rows(void)
{
    static const char *const label[CL_N] = { "Caption Word by Word", "Caption Size", "Caption Place", "Caption Color", "Caption Background" };
    static const char *const help[CL_N] = { "Off: the whole line at once.", "How big the words are.", "Where the words show.", "The color of the words.", "What is behind the words." };
    if (!cap_on) return;
    if (!cap_n) { lg("captions: no words in captions.cfg; no captions"); cap_on = 0; return; }
    cc_declare("", "captions | Captions | Off, On | Off | Shows the words of each callout. Off by default.");
    for (int p = 0; p < CL_N; p++) {
        char line[260], vals[80] = "";
        for (int i = 0; i < 4 && cap_names[p][i]; i++)
            snprintf(vals + strlen(vals), sizeof vals - strlen(vals), "%s%s", i ? ", " : "", cap_names[p][i]);
        const char *d = cap_names[p][cap_look[p]];
        snprintf(line, sizeof line, "%s | %s | %s | %s | %s %s by default.", cap_rowkey[p], label[p], vals, d, help[p], d);
        cc_declare("", line);
    }
}

/* ---- the words on the screen, two lines at a time: a longer text a page after another, as its first word is said, or each for its share of the letters */
static void *cap_font(void)
{
    static const char *const names[] = { "font_custom_message", "font_am_custom_message", "font_player_menu_item", "font_tilt_bonus_lost" };
    static void *f; static int looked;
    if (looked || !jfont || !plot_os) return f;     /* the game's fonts are solid blocks unless its own routine draws them */
    looked = 1;
    for (size_t i = 0; i < sizeof names / sizeof *names && !f; i++) {
        void *a = sym(names[i]);
        if (a && (f = jfont(a))) lg("captions: in the game's %s", names[i]);
    }
    if (!f) f = co_font(0);
    return f;
}
static void cap_frame(void)                                   /* al_flip_display, mu held */
{
    static const float step[4] = { 43, 52, 71, 90 };          /* a line's height on a 768 px high screen */
    static const unsigned rgb[4] = { 0xffffff, 0xffe62e, 0x4de8ff, 0x66f266 };
    static int (*line_h)(const void *), (*text_w)(const void *, const char *);
    static int said = -1, look[CL_N], n, letters, drawn, timed;
    static unsigned due[CW_MAX];
    static unsigned serial;
    static float was_w, was_h;
    static char words[2048], *ln[CAP_LINES];
    if (!cap_on) return;
    int found, on = cc_value("", "captions", &found) == 1 && found;
    if (on != said) { said = on; lg("captions: the row is %s, %d callouts have words", on ? "On" : "Off", cap_n); }
    cap_row_on = on;
    long t = now_ms();
    pthread_mutex_lock(&cap_mu);
    int k = cap_now;
    if (k >= 0) {
        if (cap_v) cap_heard = t;
        if (!on || t - cap_heard > CAP_QUIET || t - cap_t0 > cap_l[k].ms + CAP_QUIET) {
            if (cap_seen_n < 400) lg("captions: down after %ld ms (%s), %d frames", t - cap_t0, !on ? "the row" : cap_v ? "its length" : "stopped", drawn);
            k = cap_now = -1; cap_v = NULL; drawn = 0;
        }
    }
    long at = t - cap_t0;
    unsigned s = cap_serial;
    pthread_mutex_unlock(&cap_mu);
    if (k < 0 || !gx_begin()) return;
    float W = gx.W, H = gx.H;
    void *gf = cap_font();
    if (!gf && !gx.bfont && gx.builtin_font) gx.bfont = gx.builtin_font();
    void *font = gf ? gf : gx.bfont;
    if (!line_h) { line_h = sym("al_get_font_line_height"); text_w = sym("al_get_text_width"); }
    if (!font || !line_h || !text_w || !gx.scale_xf || !gx.trans_xf || line_h(font) <= 0) { gx_end(); return; }
    if (s != serial || was_w != W || was_h != H) {
        serial = s; was_w = W; was_h = H; n = letters = 0;
        for (int p = 0; p < CL_N; p++) {
            long long v = cc_value("", cap_rowkey[p], &found);
            look[p] = found && v >= 0 && v < 4 && cap_names[p][v] ? (int)v : cap_look[p];
        }
        float room = W * 0.88f * line_h(font) / (step[look[CL_SIZE]] * H / 768);
        timed = cw_times(cap_l[k].due, cap_l[k].words, due);
        snprintf(words, sizeof words, "%s", cap_l[k].words);
        for (char *w = words, *start = words, *sp = NULL; n < CAP_LINES; w++) {
            if (*w && *w != ' ') continue;
            char end = *w;
            *w = 0;
            if (sp && text_w(font, start) > room) { *sp = 0; ln[n++] = start; start = sp + 1; }   /* this word goes on the next line */
            if (!end) { if (n < CAP_LINES) ln[n++] = start; break; }
            *w = ' '; sp = w;
        }
        for (int i = 0; i < n; i++) letters += (int)strlen(ln[i]);
    }
    if (n && letters) {
        drawn++;
        double gone = 0; int first = 0, words_said = 0;
        if (timed) first = cw_page(ln, n, due, timed, at, &words_said);
        else for (int i = 0; i + 2 < n; i += 2) {
            gone += (double)cap_l[k].ms * (strlen(ln[i]) + strlen(ln[i + 1])) / letters;
            if (at < gone) break;
            first = i + 2;
        }
        if (!timed || !look[CL_WORDS]) words_said = 1 << 20;
        int m = n - first < 2 ? n - first : 2;
        float st = step[look[CL_SIZE]] * H / 768, sc = st / line_h(font), pad = st / 4, wide = 0;
        for (int i = 0; i < m; i++) { float w = text_w(font, ln[first + i]) * sc; if (w > wide) wide = w; }
        float bh = m * st + 2 * pad, y = look[CL_PLACE] ? H * 0.04f : H - H * 0.04f - bh;
        if (look[CL_BACK] && words_said) {                    /* nothing said yet: no empty box */
            ALLEGRO_COLOR b = { 0, 0, 0, look[CL_BACK] == 1 ? 0.72f : 1 };
            gx.fill_rect((W - wide) / 2 - 2 * pad, y, (W + wide) / 2 + 2 * pad, y + bh, b);
        }
        unsigned c = rgb[look[CL_COLOR]];
        ALLEGRO_COLOR ink = { (c >> 16) / 255.0f, (c >> 8 & 255) / 255.0f, (c & 255) / 255.0f, 1 }, black = { 0, 0, 0, 1 };
        for (int i = 0; i < m && words_said > 0; i++) {
            char *l = ln[first + i], *cut = l + cw_cut(l, words_said), was = *cut;
            float left = (W - text_w(font, l) * sc) / 2;      /* the whole line's place, so no word moves as others come */
            words_said -= cw_words(l);
            *cut = 0;
            ALLEGRO_TRANSFORM x; gx.ident_xf(&x); gx.scale_xf(&x, sc, sc); gx.trans_xf(&x, left, y + pad + i * st); gx_use(&x);
            if (gf) plot_os(gf, ink, black, 2, black, 0, 0, 0, 0, l);
            if (!gf && !look[CL_BACK])
                for (int e = 0; e < 8; e++) {
                    static const signed char o[8][2] = { {-1,-1},{0,-1},{1,-1},{-1,0},{1,0},{-1,1},{0,1},{1,1} };
                    float d = H / 300 / sc;
                    gx.draw_text(font, black, o[e][0] * d, o[e][1] * d, 0, l);
                }
            if (!gf) gx.draw_text(font, ink, 0, 0, 0, l);
            *cut = was;
            gx.ident_xf(&x); gx_use(&x);
        }
    }
    gx_end();
}
